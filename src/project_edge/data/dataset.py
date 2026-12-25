"""Build the processed dataset from raw files only; the version is a hash of the exact raw inputs (spec §3.6)."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import pandas as pd

from project_edge.config.loader import read_yaml
from project_edge.config.validation import ProjectConfig
from project_edge.data import corporate_actions as ca
from project_edge.data import normalization as norm
from project_edge.data.manifest import Manifest
from project_edge.data.membership import validate as validate_membership
from project_edge.data.sources import manual

PARSER_VERSION = "1"
PROCESSED_TABLES = ("bars", "rejected", "actions", "action_flags", "index_price", "tri", "membership",
                    "sectors", "mismatches")


@dataclass
class Dataset:
    bars: pd.DataFrame
    rejected: pd.DataFrame
    actions: pd.DataFrame
    action_flags: pd.DataFrame
    index_price: pd.DataFrame
    tri: pd.DataFrame | None
    membership: pd.DataFrame | None
    sectors: pd.DataFrame | None
    mismatches: pd.DataFrame
    holidays: set[date] | None = None
    meta: dict = field(default_factory=dict)

    @property
    def version(self) -> str:
        return self.meta.get("version", "unversioned")


def _filter_index(df: pd.DataFrame | None, name: str) -> pd.DataFrame | None:
    if df is None:
        return None
    if "index_name" in df.columns:
        df = df[df.index_name.str.lower() == name.lower()]
    return df.drop(columns=[c for c in ("index_name", "source_file") if c in df.columns])


def dataset_version(manifest: Manifest, overrides_path: Path) -> str:
    latest = {}
    for e in manifest.entries():
        if e["file_path"].startswith("data/raw/"):
            latest[e["file_path"]] = e["sha256"]
    h = hashlib.sha256()
    for p in sorted(latest):
        h.update(f"{p}:{latest[p]}\n".encode())
    h.update(f"parser:{PARSER_VERSION}\n".encode())
    if overrides_path.exists():
        h.update(overrides_path.read_bytes())
    return h.hexdigest()[:16]


def build(root: Path, cfg: ProjectConfig) -> Dataset:
    raw_mcp = root / "data" / "raw" / "nse_mcp"
    manifest = Manifest(root / "data" / "manifests" / "raw_files.jsonl", root)

    # Bars: MCP + manual bhavcopy (bhavcopy wins); equity series only.
    mcp_all = norm.mcp_stock_bars(norm.load_mcp_payloads(raw_mcp, "get_stock_history"))
    bhav_all = manual.load_source(root, "nse_bhavcopy")
    mcp_eq, mcp_rej = norm.split_equity(mcp_all)
    if bhav_all is not None:
        bhav_eq, bhav_rej = norm.split_equity(bhav_all.drop(columns=["source_file"]))
    else:
        bhav_eq, bhav_rej = None, mcp_rej.iloc[0:0]
    equity, mismatches = norm.combine_sources(mcp_eq, bhav_eq)
    rejected = pd.concat([mcp_rej, bhav_rej], ignore_index=True)[["symbol", "series", "trade_date", "source_id"]]

    # Identity.
    equity_list = manual.load_source(root, "nse_equity_list")
    changes = manual.load_source(root, "nse_symbol_changes")
    bhav_isins = bhav_eq[["symbol", "isin"]].dropna().drop_duplicates() if bhav_eq is not None else None
    mapping = norm.build_symbol_map(equity_list, changes, bhav_isins)
    bars = norm.assign_instrument_ids(equity, mapping)[norm.BAR_COLUMNS]
    bars = bars.sort_values(["instrument_id", "trade_date"]).reset_index(drop=True)

    # Corporate actions.
    actions, flags = ca.parse_mcp_actions(norm.load_mcp_payloads(raw_mcp, "get_corporate_actions"))
    actions = ca.reconcile_factors(actions, equity)
    overrides_path = root / "config" / "corporate_action_overrides.yaml"
    overrides = (read_yaml(overrides_path) or {}).get("overrides") or [] if overrides_path.exists() else []
    actions = ca.apply_overrides(actions, overrides)
    actions["instrument_id"] = [mapping.get(s, f"NSE:{s}") for s in actions.symbol]

    # Indices: manual price import wins over MCP on the same date.
    mcp_idx = norm.mcp_index_bars(norm.load_mcp_payloads(raw_mcp, "get_index_history"), cfg.regime_index)
    mcp_idx["source"] = "nse_mcp"
    man_idx = _filter_index(manual.load_source(root, "nse_indices_price"), cfg.regime_index)
    if man_idx is not None and not man_idx.empty:
        man_idx = man_idx.assign(source="nse_indices_manual")
        mcp_idx = mcp_idx[~mcp_idx.date.isin(set(man_idx.date))]
        index_price = pd.concat([man_idx, mcp_idx], ignore_index=True)
    else:
        index_price = mcp_idx
    index_price = index_price.sort_values("date").reset_index(drop=True)
    tri = _filter_index(manual.load_source(root, "nse_indices_tri"), cfg.benchmark_tri)
    if tri is not None:
        tri = tri.drop_duplicates("date").sort_values("date").reset_index(drop=True)

    membership = manual.load_source(root, "nse_indices_membership")
    if membership is not None:
        membership = validate_membership(membership.drop(columns=["source_file"]))
    sectors = manual.load_source(root, "sectors")
    hol = manual.load_source(root, "nse_holidays")
    holidays = set(hol.date) if hol is not None else None

    meta = {"version": dataset_version(manifest, overrides_path), "parser_version": PARSER_VERSION,
            "built_at": pd.Timestamp.now(tz="UTC").isoformat(), "symbol_map_size": len(mapping),
            "bars": len(bars), "instruments": int(bars.instrument_id.nunique()),
            "first_session": str(bars.trade_date.min()) if len(bars) else None,
            "last_session": str(bars.trade_date.max()) if len(bars) else None,
            "holidays": sorted(str(d) for d in holidays) if holidays else None}
    ds = Dataset(bars, rejected, actions, pd.DataFrame(flags, columns=["symbol", "flag", "detail"]),
                 index_price, tri, membership, sectors, mismatches, holidays, meta)
    save(root, ds)
    return ds


def _processed(root: Path) -> Path:
    return root / "data" / "processed"


def save(root: Path, ds: Dataset) -> None:
    out = _processed(root)
    out.mkdir(parents=True, exist_ok=True)
    for name in PROCESSED_TABLES:
        df = getattr(ds, name)
        path = out / f"{name}.parquet"
        if df is None:
            path.unlink(missing_ok=True)
        else:
            df.to_parquet(path, index=False)
    (out / "dataset.json").write_text(json.dumps(ds.meta, indent=2), encoding="utf-8")


def _to_dates(df: pd.DataFrame) -> pd.DataFrame:
    for c in ("trade_date", "date", "ex_date", "effective_date", "effective_from", "effective_to",
              "announcement_date", "as_of"):
        if c in df.columns:
            df[c] = [v.date() if isinstance(v, pd.Timestamp) else (None if pd.isna(v) else v) for v in df[c]]
    return df


def load(root: Path) -> Dataset:
    out = _processed(root)
    meta_path = out / "dataset.json"
    if not meta_path.exists():
        raise FileNotFoundError("no processed dataset; run `project-edge data build` first")
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    tables = {}
    for name in PROCESSED_TABLES:
        p = out / f"{name}.parquet"
        tables[name] = _to_dates(pd.read_parquet(p)) if p.exists() else None
    holidays = {date.fromisoformat(d) for d in meta["holidays"]} if meta.get("holidays") else None
    return Dataset(holidays=holidays, meta=meta, **tables)

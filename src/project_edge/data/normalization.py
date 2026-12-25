"""Normalize raw OHLCV into the canonical schema (spec §3.3, v1.1 §3.0.4)."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd

from project_edge.data.sources.nse_mcp import parse_body

# Equity series accepted for the canonical bar table. Bond/NCD series (N1..NZ, etc.) are rejected.
EQUITY_SERIES = frozenset({"EQ", "BE", "BZ"})
BAR_COLUMNS = ["instrument_id", "symbol", "trade_date", "open", "high", "low", "close", "volume",
               "traded_value", "series", "source_id"]


def load_mcp_payloads(raw_dir: Path, tool: str) -> list[dict]:
    d = raw_dir / tool
    if not d.exists():
        return []
    out = []
    for p in sorted(d.glob("*.json")):
        payload = parse_body(p.read_bytes())
        if isinstance(payload, dict):
            out.append(payload)
    return out


def mcp_stock_bars(payloads: list[dict]) -> pd.DataFrame:
    rows = []
    for p in payloads:
        for r in p.get("data") or []:
            rows.append({"symbol": r["symbol"], "series": r.get("series"),
                         "trade_date": date.fromisoformat(r["date"]), "open": r.get("open"),
                         "high": r.get("high"), "low": r.get("low"), "close": r.get("close"),
                         "volume": r.get("volume"), "traded_value": r.get("totalTradedValue"),
                         "isin": None, "source_id": "nse_mcp"})
    df = pd.DataFrame(rows, columns=["symbol", "series", "trade_date", "open", "high", "low", "close",
                                     "volume", "traded_value", "isin", "source_id"])
    return df.drop_duplicates(["symbol", "trade_date", "series", "source_id"])


def mcp_index_bars(payloads: list[dict], index_name: str) -> pd.DataFrame:
    rows = [{"date": date.fromisoformat(r["date"]), "open": r.get("open"), "high": r.get("high"),
             "low": r.get("low"), "close": r.get("close")}
            for p in payloads for r in (p.get("data") or []) if r.get("indexName", "").lower() == index_name.lower()]
    df = pd.DataFrame(rows, columns=["date", "open", "high", "low", "close"])
    return df.drop_duplicates("date").sort_values("date").reset_index(drop=True)


def split_equity(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    mask = df.series.isin(EQUITY_SERIES)
    return df[mask].copy(), df[~mask].copy()


def combine_sources(mcp: pd.DataFrame, bhav: pd.DataFrame | None) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Merge equity bars; the bhavcopy row wins on a duplicate session. Returns (bars, mismatches)."""
    if bhav is None or bhav.empty:
        return mcp.reset_index(drop=True), pd.DataFrame()
    both = mcp.merge(bhav, on=["symbol", "trade_date"], suffixes=("_mcp", "_bhav"))
    cols = ["open", "high", "low", "close", "volume"]
    diff = pd.concat([(both[f"{c}_mcp"] - both[f"{c}_bhav"]).abs() > 1e-6 for c in cols], axis=1).any(axis=1)
    mismatches = both.loc[diff, ["symbol", "trade_date"] + [f"{c}_{s}" for c in cols for s in ("mcp", "bhav")]]
    key = set(zip(bhav.symbol, bhav.trade_date, strict=True))
    keep_mcp = mcp[[k not in key for k in zip(mcp.symbol, mcp.trade_date, strict=True)]]
    return pd.concat([keep_mcp, bhav], ignore_index=True), mismatches


def build_symbol_map(equity_list: pd.DataFrame | None, symbol_changes: pd.DataFrame | None,
                     bhav_isins: pd.DataFrame | None = None) -> dict[str, str]:
    """symbol -> ISIN. Old symbols resolve through the symbol-change chain to the current ISIN."""
    mapping: dict[str, str] = {}
    if bhav_isins is not None:
        for sym, isin in zip(bhav_isins.symbol, bhav_isins["isin"], strict=True):
            if isinstance(isin, str) and isin:
                mapping[sym] = isin
    if equity_list is not None:
        mapping.update(dict(zip(equity_list.symbol, equity_list["isin"], strict=True)))
    if symbol_changes is not None:
        changes = symbol_changes.sort_values("change_date", ascending=False)
        for old, new in zip(changes.old_symbol, changes.new_symbol, strict=True):
            if new in mapping and old not in mapping:
                mapping[old] = mapping[new]
    return mapping


def assign_instrument_ids(bars: pd.DataFrame, mapping: dict[str, str]) -> pd.DataFrame:
    """instrument_id = ISIN when mapped, else 'NSE:<symbol>' (unverified identity, flagged by quality gates)."""
    out = bars.copy()
    out["instrument_id"] = [mapping.get(s, f"NSE:{s}") for s in out.symbol]
    return out


def ohlc_violations(bars: pd.DataFrame) -> pd.DataFrame:
    bad = ((bars[["open", "high", "low", "close"]] <= 0).any(axis=1)
           | (bars.high < bars[["open", "close", "low"]].max(axis=1) - 1e-9)
           | (bars.low > bars[["open", "close", "high"]].min(axis=1) + 1e-9)
           | bars[["open", "high", "low", "close"]].isna().any(axis=1)
           | (bars.volume < 0) | (bars.traded_value < 0))
    return bars[bad]

"""Manual official files: import unchanged with provenance, then parse (spec §3.1, §3.6).

Expected formats are documented in docs/DATA_ACQUISITION.md. Parsers fail loudly on unknown headers;
they never guess column meanings.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pandas as pd

from project_edge.data.manifest import Manifest, sha256_file

MANUAL_SOURCES = ("nse_bhavcopy", "nse_indices_membership", "nse_indices_tri", "nse_indices_price",
                  "nse_equity_list", "nse_symbol_changes", "nse_holidays", "sectors")

DATE_FORMATS = ("%d-%b-%Y", "%d %b %Y", "%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d-%B-%Y", "%d %B %Y", "%Y%m%d")


class ManualImportError(Exception):
    pass


def import_file(root: Path, source_id: str, src: Path, manifest: Manifest, note: str = "") -> Path:
    """Copy `src` unchanged into data/raw/manual/<source_id>/ and record it. Never overwrites."""
    if source_id not in MANUAL_SOURCES:
        raise ManualImportError(f"unknown source {source_id}; expected one of {MANUAL_SOURCES}")
    if not src.is_file():
        raise ManualImportError(f"not a file: {src}")
    dest = root / "data" / "raw" / "manual" / source_id / src.name
    digest = sha256_file(src)
    if dest.exists():
        if sha256_file(dest) == digest:
            return dest
        raise ManualImportError(f"{dest} already exists with different content; rename the new file")
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dest)
    parse(source_id, dest)  # fail now, not at build time, if the format is wrong
    manifest.record(dest, sha256=digest, source_id=source_id, source_description=f"manual import of {src.name}",
                    original_path=str(src), note=note, verification_status="unverified")
    return dest


def _norm_headers(df: pd.DataFrame) -> pd.DataFrame:
    df.columns = [str(c).strip().lower().replace(" ", "_") for c in df.columns]
    return df


def parse_dates(s: pd.Series) -> pd.Series:
    s = s.astype(str).str.strip()
    for fmt in DATE_FORMATS:
        parsed = pd.to_datetime(s, format=fmt, errors="coerce")
        if parsed.notna().all():
            return parsed.dt.date
    raise ManualImportError(f"unrecognised date format, e.g. {s.iloc[0]!r}")


def _require(df: pd.DataFrame, cols: list[str], what: str) -> None:
    missing = [c for c in cols if c not in df.columns]
    if missing:
        raise ManualImportError(f"{what}: missing columns {missing}; found {list(df.columns)}")


def parse_bhavcopy(path: Path) -> pd.DataFrame:
    """sec_bhavdata_full_*.csv or UDiFF BhavCopy_NSE_CM_*.csv -> canonical raw bars (all series)."""
    df = _norm_headers(pd.read_csv(path, dtype=str, skipinitialspace=True))
    if "tckrsymb" in df.columns:  # UDiFF
        _require(df, ["traddt", "tckrsymb", "sctysrs", "opnpric", "hghpric", "lwpric", "clspric",
                      "ttltradgvol", "ttltrfval", "isin"], "UDiFF bhavcopy")
        out = pd.DataFrame({"symbol": df.tckrsymb.str.strip(), "series": df.sctysrs.str.strip(),
                            "trade_date": parse_dates(df.traddt), "open": df.opnpric, "high": df.hghpric,
                            "low": df.lwpric, "close": df.clspric, "volume": df.ttltradgvol,
                            "traded_value": df.ttltrfval, "isin": df["isin"].str.strip()})
    else:
        _require(df, ["symbol", "series", "date1", "open_price", "high_price", "low_price", "close_price",
                      "ttl_trd_qnty", "turnover_lacs"], "sec_bhavdata_full bhavcopy")
        out = pd.DataFrame({"symbol": df.symbol.str.strip(), "series": df.series.str.strip(),
                            "trade_date": parse_dates(df.date1), "open": df.open_price, "high": df.high_price,
                            "low": df.low_price, "close": df.close_price, "volume": df.ttl_trd_qnty,
                            "traded_value": pd.to_numeric(df.turnover_lacs, errors="coerce") * 1e5,
                            "isin": None})
    for c in ("open", "high", "low", "close", "volume", "traded_value"):
        out[c] = pd.to_numeric(out[c], errors="coerce")
    out["source_id"] = "nse_bhavcopy_manual"
    return out


def parse_index_history(path: Path, kind: str) -> pd.DataFrame:
    """NSE Indices historical CSV. kind='price' -> date/open/high/low/close; kind='tri' -> date/tri."""
    df = _norm_headers(pd.read_csv(path, dtype=str, skipinitialspace=True))
    date_col = next((c for c in df.columns if c in ("date", "historicaldate", "index_date")), None)
    if date_col is None:
        raise ManualImportError(f"index history: no date column in {list(df.columns)}")
    out = pd.DataFrame({"date": parse_dates(df[date_col])})
    if kind == "price":
        _require(df, ["close"], "price index history")
        for c in ("open", "high", "low", "close"):
            out[c] = pd.to_numeric(df[c].str.replace(",", ""), errors="coerce") if c in df.columns else None
    elif kind == "tri":
        tri_col = next((c for c in df.columns if "total_return" in c or c in ("tri", "total_returns_index")), None)
        if tri_col is None:
            raise ManualImportError(f"TRI history: no total-return column in {list(df.columns)}")
        out["tri"] = pd.to_numeric(df[tri_col].str.replace(",", ""), errors="coerce")
    else:
        raise ValueError(kind)
    if "index_name" in df.columns:
        out["index_name"] = df.index_name.str.strip()
    return out.sort_values("date").reset_index(drop=True)


def parse_equity_list(path: Path) -> pd.DataFrame:
    df = _norm_headers(pd.read_csv(path, dtype=str, skipinitialspace=True))
    _require(df, ["symbol", "isin_number"], "EQUITY_L")
    return pd.DataFrame({"symbol": df.symbol.str.strip(), "isin": df.isin_number.str.strip(),
                         "series": df["series"].str.strip() if "series" in df.columns else None})


TEMPLATE_COLUMNS = {
    "nse_indices_membership": ["index_name", "isin", "symbol", "effective_from", "effective_to",
                               "announcement_date", "source", "verification_status"],
    "nse_symbol_changes": ["old_symbol", "new_symbol", "change_date", "source"],
    "nse_holidays": ["date", "description"],
    "sectors": ["isin", "symbol", "sector", "as_of", "source"],
}
DATE_COLUMNS = {"effective_from", "effective_to", "announcement_date", "change_date", "date", "as_of"}


def parse_template(path: Path, source_id: str) -> pd.DataFrame:
    df = _norm_headers(pd.read_csv(path, dtype=str, skipinitialspace=True, keep_default_na=False))
    _require(df, TEMPLATE_COLUMNS[source_id], source_id)
    for c in DATE_COLUMNS & set(df.columns):
        filled = df[c].str.strip() != ""
        parsed = pd.Series([None] * len(df), index=df.index, dtype=object)
        if filled.any():
            parsed[filled] = parse_dates(df.loc[filled, c])
        df[c] = parsed
    for c in df.columns:
        if c not in DATE_COLUMNS:
            df[c] = df[c].str.strip()
    return df


def parse(source_id: str, path: Path) -> pd.DataFrame:
    if source_id == "nse_bhavcopy":
        return parse_bhavcopy(path)
    if source_id == "nse_indices_tri":
        return parse_index_history(path, "tri")
    if source_id == "nse_indices_price":
        return parse_index_history(path, "price")
    if source_id == "nse_equity_list":
        return parse_equity_list(path)
    return parse_template(path, source_id)


def load_source(root: Path, source_id: str) -> pd.DataFrame | None:
    """Parse and concatenate every imported file for a source; None when nothing was imported."""
    d = root / "data" / "raw" / "manual" / source_id
    files = sorted(p for p in d.glob("*") if p.is_file()) if d.exists() else []
    if not files:
        return None
    frames = []
    for p in files:
        df = parse(source_id, p)
        df["source_file"] = p.name
        frames.append(df)
    return pd.concat(frames, ignore_index=True)

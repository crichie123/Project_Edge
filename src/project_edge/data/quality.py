"""Data-quality gates (spec §3.7). Strict mode refuses to backtest unless every required gate passes."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import pandas as pd

from project_edge.config.validation import ProjectConfig
from project_edge.data.calendar import classify_missing, missing_market_sessions, sessions_from_data
from project_edge.data.dataset import Dataset
from project_edge.data.manifest import Manifest
from project_edge.data.membership import coverage as membership_coverage
from project_edge.data.membership import members_on
from project_edge.data.normalization import ohlc_violations

COVERAGE_GATE = 0.99
EXPECTED_MEMBERS = 250


@dataclass
class Gate:
    number: int
    name: str
    status: str          # pass | fail | warn | not_available
    detail: str
    required: bool = True

    @property
    def blocks_strict(self) -> bool:
        return self.required and self.status != "pass"


def run_gates(ds: Dataset, cfg: ProjectConfig, manifest: Manifest, regime_needed: bool = False,
              sector_policy_decided: bool = False) -> tuple[list[Gate], dict[str, pd.DataFrame]]:
    g: list[Gate] = []
    detail: dict[str, pd.DataFrame] = {}
    start = cfg.periods.evaluation_start
    bars = ds.bars
    sessions = sessions_from_data(bars.trade_date, ds.index_price.date if len(ds.index_price) else [])
    eval_sessions = [d for d in sessions if d >= start]

    # 1 checksums & schema
    problems = manifest.verify()
    g.append(Gate(1, "checksums_and_schema", "pass" if not problems else "fail",
                  f"{len(manifest.entries())} manifest entries; {len(problems)} problems"))
    if problems:
        detail["manifest_problems"] = pd.DataFrame(problems)

    # 2 duplicate keys
    dups = bars[bars.duplicated(["instrument_id", "trade_date"], keep=False)]
    g.append(Gate(2, "duplicate_keys", "pass" if dups.empty else "fail", f"{len(dups)} duplicate instrument-session rows"))
    if not dups.empty:
        detail["duplicates"] = dups

    # 3 date coverage (warm-up before the evaluation start)
    first = bars.trade_date.min() if len(bars) else None
    warm = cfg.strategy.warmup_sessions
    pre = len([d for d in sessions if d < start])
    g.append(Gate(3, "date_coverage", "pass" if first and pre >= warm else "fail",
                  f"data {first} -> {bars.trade_date.max() if len(bars) else None}; "
                  f"{pre} sessions before {start} (warm-up needs {warm})"))

    # 4 missing expected sessions
    if ds.holidays:
        gaps = missing_market_sessions(sessions, ds.holidays)
        g.append(Gate(4, "missing_market_sessions", "pass" if not gaps else "fail",
                      f"{len(gaps)} weekdays without data that are not listed holidays"))
    else:
        g.append(Gate(4, "missing_market_sessions", "not_available", "official holiday list not imported"))

    # 5 OHLC consistency, 6 volumes/values
    bad = ohlc_violations(bars)
    g.append(Gate(5, "ohlc_consistency", "pass" if bad.empty else "fail", f"{len(bad)} rows violate OHLC rules"))
    if not bad.empty:
        detail["ohlc_violations"] = bad
    vol = bars[(bars.volume.isna()) | (bars.traded_value.isna()) | (bars.volume < 0) | (bars.traded_value < 0)]
    g.append(Gate(6, "volume_and_traded_value", "pass" if vol.empty else "fail", f"{len(vol)} invalid rows"))

    # 7 membership coverage (D-4) and instrument-session coverage (>= 99%)
    mc = membership_coverage(ds.membership, cfg.universe_index, eval_sessions, EXPECTED_MEMBERS)
    detail["membership_coverage"] = mc
    recon = float(mc.reconstructed.mean()) if len(mc) else 0.0
    g.append(Gate(7, "membership_coverage", "pass" if recon == 1.0 else ("not_available" if ds.membership is None else "fail"),
                  "membership not imported" if ds.membership is None
                  else f"{recon:.1%} of evaluation sessions fully reconstructed and verified"))
    eligible = None
    if ds.membership is not None:
        eligible = {}
        for d in eval_sessions:
            for isin in members_on(ds.membership, cfg.universe_index, d):
                eligible.setdefault(isin, set()).add(d)
    missing, expected = classify_missing(bars[bars.trade_date >= start], ds.rejected, eval_sessions, eligible)
    detail["missing_observations"] = missing
    cov = 1 - len(missing) / expected if expected else 0.0
    by_cls = missing.classification.value_counts().to_dict() if len(missing) else {}
    g.append(Gate(7, "instrument_session_coverage",
                  "pass" if cov >= COVERAGE_GATE and eligible is not None else ("warn" if eligible is None else "fail"),
                  f"{cov:.2%} present of {expected} expected ({'members' if eligible else 'listed span, no membership'});"
                  f" missing by class {by_cls}"))

    # 8 corporate actions
    a = ds.actions
    review = a[a.status == "review"]
    flags = ds.action_flags
    detail["actions_review"] = review
    g.append(Gate(8, "corporate_actions", "pass" if review.empty and flags.empty else "fail",
                  f"{len(review)} actions need review ({review.reason.value_counts().to_dict() if len(review) else {}});"
                  f" {len(flags)} symbols with error/warning"))

    # 9 symbol -> ISIN
    unmapped = sorted(bars.loc[bars.instrument_id.str.startswith("NSE:"), "symbol"].unique())
    g.append(Gate(9, "symbol_to_isin", "pass" if not unmapped else "fail",
                  f"{len(unmapped)} symbols without ISIN" + (f", e.g. {unmapped[:5]}" if unmapped else "")))

    # 10 benchmark TRI and regime index
    g.append(_series_gate(10, "benchmark_tri", ds.tri, eval_sessions, "date", True))
    if regime_needed:
        need = [d for d in sessions if d >= start]
        ip = ds.index_price
        pre_idx = len(ip[ip.date < start]) if len(ip) else 0
        gate = _series_gate(10, "regime_index", ip if len(ip) else None, need, "date", True)
        if gate.status == "pass" and pre_idx < cfg.strategy.ema_period + cfg.strategy.ema_slope_lookback:
            gate = Gate(10, "regime_index", "fail", f"only {pre_idx} index sessions before {start}; warm-up needs "
                        f"{cfg.strategy.ema_period + cfg.strategy.ema_slope_lookback}")
        g.append(gate)

    # 11 warm-up per instrument at its first eligible evaluation session
    if eligible:
        counts = bars[bars.trade_date < start].groupby("instrument_id").size()
        short = [i for i in eligible if counts.get(i, 0) < warm]
        g.append(Gate(11, "indicator_warmup", "pass" if not short else "warn",
                      f"{len(short)} eligible instruments with < {warm} sessions before {start} (no signal until"
                      f" warm-up completes; recorded, not a defect)", required=False))
    else:
        g.append(Gate(11, "indicator_warmup", "not_available", "needs membership"))

    # sector policy (D-3)
    g.append(Gate(0, "sector_classification",
                  "pass" if ds.sectors is not None and sector_policy_decided else "not_available",
                  "D-3 open: no approved point-in-time sector source; strict mode blocked, exploratory skips the cap"))

    # 12 report: produced by the caller from `g` and `detail`.
    return g, detail


def _series_gate(n: int, name: str, df: pd.DataFrame | None, sessions: list[date], col: str, required: bool) -> Gate:
    if df is None or df.empty:
        return Gate(n, name, "not_available", "not imported", required)
    have = set(df[col])
    miss = [d for d in sessions if d not in have]
    cov = 1 - len(miss) / len(sessions) if sessions else 0.0
    return Gate(n, name, "pass" if cov >= COVERAGE_GATE else "fail",
                f"{cov:.2%} of evaluation sessions covered ({len(miss)} missing)", required)


def strict_ok(gates: list[Gate]) -> bool:
    return not any(x.blocks_strict for x in gates)

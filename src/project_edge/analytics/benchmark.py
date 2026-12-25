"""Benchmark alignment (spec §10): TRI only; no silent substitution."""

from __future__ import annotations

import math

import pandas as pd

from project_edge.analytics.metrics import cagr, daily_returns


def align(daily: pd.DataFrame, tri: pd.DataFrame | None) -> tuple[pd.DataFrame | None, str]:
    """Inner-join strategy NAV and TRI on dates. Returns (frame, status)."""
    if tri is None or tri.empty:
        return None, "Not available: benchmark TRI not imported"
    df = daily[["date", "nav"]].merge(tri[["date", "tri"]], on="date", how="left")
    missing = int(df.tri.isna().sum())
    df = df.dropna()
    if df.empty:
        return None, "Not available: no overlapping dates"
    status = "complete" if missing == 0 else f"incomplete: {missing} strategy sessions without a TRI value"
    return df.reset_index(drop=True), status


def compare(aligned: pd.DataFrame, ppy: int) -> dict:
    s = daily_returns(aligned.set_index("date").nav)
    b = daily_returns(aligned.set_index("date").tri)
    active = s - b
    te = float(active.std(ddof=1) * math.sqrt(ppy)) if len(active) > 1 else float("nan")
    bc = cagr(aligned.tri, ppy)
    sc = cagr(aligned.nav, ppy)
    return {"benchmark_cagr": bc, "strategy_cagr_aligned": sc, "excess_cagr": sc - bc, "tracking_error": te,
            "information_ratio": float(active.mean() * ppy / te) if te and te > 0 else float("nan"),
            "aligned_sessions": int(len(aligned))}

"""Trading sessions and missing-observation classification (spec §3.7 gates 3-4, v1.1 §3.0.4)."""

from __future__ import annotations

from datetime import date, timedelta

import pandas as pd

SERIES_COLLISION = "missing:source_series_collision"
UNCLASSIFIED = "missing:unclassified"


def sessions_from_data(*date_sets) -> list[date]:
    """The exchange calendar is the union of dates on which any official record exists."""
    out: set[date] = set()
    for s in date_sets:
        out.update(s)
    return sorted(out)


def missing_market_sessions(sessions: list[date], holidays: set[date] | None) -> list[date]:
    """Weekdays that are neither holidays nor sessions. Needs the official holiday list; [] without it."""
    if not holidays or not sessions:
        return []
    have = set(sessions)
    d, out = sessions[0], []
    while d <= sessions[-1]:
        if d.weekday() < 5 and d not in holidays and d not in have:
            out.append(d)
        d += timedelta(days=1)
    return out


def classify_missing(equity: pd.DataFrame, rejected: pd.DataFrame, sessions: list[date],
                     eligible: dict[str, set[date]] | None = None) -> tuple[pd.DataFrame, int]:
    """Find expected instrument-sessions without an equity bar and classify each.

    Expected sessions: those where the instrument is an index member (`eligible`: instrument_id -> dates),
    or, without membership, every session between its first and last equity bar.
    `rejected`: non-equity rows (symbol, trade_date) — their presence on a missing date marks a series
    collision. Returns (missing rows, expected count).
    """
    pos = {d: i for i, d in enumerate(sessions)}
    collision = set(zip(rejected.symbol, rejected.trade_date, strict=True)) if len(rejected) else set()
    rows, expected = [], 0
    for iid, g in equity.groupby("instrument_id"):
        have = set(g.trade_date)
        if eligible is not None:
            exp = eligible.get(iid, set())
        else:
            lo, hi = pos[min(have)], pos[max(have)]
            exp = set(sessions[lo:hi + 1])
        expected += len(exp)
        syms = set(g.symbol)
        for d in sorted(exp - have):
            cls = SERIES_COLLISION if any((s, d) in collision for s in syms) else UNCLASSIFIED
            rows.append({"instrument_id": iid, "symbol": sorted(syms)[0], "trade_date": d, "classification": cls})
    if eligible is not None:  # members with no bars at all
        for iid in set(eligible) - set(equity.instrument_id):
            expected += len(eligible[iid])
            rows += [{"instrument_id": iid, "symbol": "", "trade_date": d, "classification": UNCLASSIFIED}
                     for d in sorted(eligible[iid])]
    return pd.DataFrame(rows, columns=["instrument_id", "symbol", "trade_date", "classification"]), expected

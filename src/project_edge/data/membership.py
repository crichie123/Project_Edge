"""Point-in-time index membership (spec §3.2, decision D-4).

Canonical table (one row per membership interval):
  index_name, isin, symbol, effective_from, effective_to (exclusive; empty = still a member),
  announcement_date, source, verification_status ('verified' | 'unverified'), notes

A stock is a member on date d when effective_from <= d < effective_to. Nothing here infers membership from
prices or from today's constituent list.
"""

from __future__ import annotations

from datetime import date

import pandas as pd


class MembershipError(Exception):
    pass


def validate(m: pd.DataFrame) -> pd.DataFrame:
    m = m.copy()
    if m.empty:
        raise MembershipError("membership table is empty")
    for c in ("index_name", "isin", "symbol", "effective_from"):
        if (m[c].isna() | (m[c].astype(str) == "")).any():
            raise MembershipError(f"membership: blank {c}")
    m["effective_to"] = m["effective_to"].where(m["effective_to"].notna(), None)
    bad = [(r.symbol, r.effective_from) for r in m.itertuples()
           if r.effective_to is not None and r.effective_to <= r.effective_from]
    if bad:
        raise MembershipError(f"membership: effective_to <= effective_from for {bad[:5]}")
    # Overlapping intervals for the same ISIN in the same index are a data error.
    for (_, isin), g in m.groupby(["index_name", "isin"]):
        g = g.sort_values("effective_from")
        ends = list(g.effective_to)
        starts = list(g.effective_from)
        for i in range(1, len(g)):
            if ends[i - 1] is None or ends[i - 1] > starts[i]:
                raise MembershipError(f"membership: overlapping intervals for {isin}")
    return m


def members_on(m: pd.DataFrame, index_name: str, d: date) -> set[str]:
    g = m[m.index_name == index_name]
    active = (g.effective_from <= d) & g.effective_to.map(lambda e: e is None or d < e)
    return set(g.loc[active, "isin"])


def coverage(m: pd.DataFrame | None, index_name: str, sessions: list[date], expected_count: int,
             tolerance: int = 0) -> pd.DataFrame:
    """Per session: member count, all-verified flag, and whether the session counts as reconstructed.

    Reconstructed = member count within `tolerance` of `expected_count` and every active row verified.
    Strict mode accepts only reconstructed sessions (D-4).
    """
    rows = []
    for d in sessions:
        if m is None:
            rows.append({"date": d, "members": 0, "all_verified": False, "reconstructed": False})
            continue
        g = m[m.index_name == index_name]
        active = g[(g.effective_from <= d) & g.effective_to.map(lambda e, d=d: e is None or d < e)]
        verified = bool(len(active)) and bool((active.verification_status == "verified").all())
        n = len(active)
        rows.append({"date": d, "members": n, "all_verified": verified,
                     "reconstructed": verified and abs(n - expected_count) <= tolerance})
    return pd.DataFrame(rows, columns=["date", "members", "all_verified", "reconstructed"])

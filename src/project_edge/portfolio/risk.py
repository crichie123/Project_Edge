"""Portfolio limits checked before an entry (spec §7.3, §7.4).

Committed risk = (entry - original initial stop) * remaining qty, never released by a trailing stop.
"""

from __future__ import annotations


def cap_by_limits(qty: int, entry: float, stop: float, nav: float, committed_risk: float,
                  sector_value: float | None, max_aggregate_risk: float, max_stock_weight: float,
                  max_sector_weight: float) -> tuple[int, str | None]:
    """Reduce qty to fit the aggregate-risk, single-stock and sector caps. Returns (qty, limiting reason).

    sector_value=None means the sector is unknown and the sector cap is not enforced (exploratory only).
    """
    reason = None
    per_share_risk = entry - stop
    room_risk = max_aggregate_risk * nav - committed_risk
    q_risk = int(max(room_risk, 0) // per_share_risk) if per_share_risk > 0 else 0
    q_stock = int(max_stock_weight * nav // entry)
    limits = {"aggregate_risk": q_risk, "stock_weight": q_stock}
    if sector_value is not None:
        limits["sector_weight"] = int(max(max_sector_weight * nav - sector_value, 0) // entry)
    for name, cap in limits.items():
        if cap < qty:
            qty, reason = cap, name
    return max(qty, 0), reason

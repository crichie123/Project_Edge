"""Position sizing: the minimum of risk, allocation, cash and liquidity quantities (spec §7.2)."""

from __future__ import annotations

from dataclasses import dataclass

from project_edge.execution.costs import floor_shares


@dataclass(frozen=True)
class SizeResult:
    qty: int
    q_risk: int
    q_alloc: int
    q_cash: int
    q_liq: int
    binding: str


def size_position(nav: float, cash: float, entry: float, stop: float, median_tv: float,
                  buy_cost_per_share: float, risk_per_trade: float, max_positions: int,
                  max_participation: float) -> SizeResult:
    if entry <= 0 or stop >= entry:
        return SizeResult(0, 0, 0, 0, 0, "invalid_stop")
    q = {
        "risk": floor_shares(risk_per_trade * nav / (entry - stop)),
        "allocation": floor_shares((nav / max_positions) / entry),
        "cash": floor_shares(max(cash, 0.0) / (entry + buy_cost_per_share)),
        "liquidity": floor_shares(max_participation * median_tv / entry),
    }
    binding = min(q, key=lambda k: q[k])
    return SizeResult(q[binding], q["risk"], q["allocation"], q["cash"], q["liquidity"], binding)

"""Date-effective Indian equity delivery costs and slippage (spec §8.2, §9)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from project_edge.config.loader import read_yaml


class CostError(Exception):
    pass


def _as_date(v) -> date | None:
    if v is None or isinstance(v, date):
        return v
    return date.fromisoformat(str(v))


def _window(rows: list[dict], d: date, what: str) -> dict:
    hits = [r for r in rows if _as_date(r["from"]) <= d and (r.get("to") is None or d <= _as_date(r["to"]))]
    if len(hits) != 1:
        raise CostError(f"{what}: {len(hits)} rate windows cover {d}; expected exactly one")
    return hits[0]


@dataclass(frozen=True)
class CostBreakdown:
    brokerage: float = 0.0
    stt: float = 0.0
    exchange: float = 0.0
    sebi: float = 0.0
    stamp: float = 0.0
    dp: float = 0.0
    gst: float = 0.0

    @property
    def total(self) -> float:
        return self.brokerage + self.stt + self.exchange + self.sebi + self.stamp + self.dp + self.gst


class CostModel:
    def __init__(self, table: dict, profile: str, multiplier: float = 1.0, slippage_bps: float = 10.0):
        if profile not in table.get("profiles", {}):
            raise CostError(f"unknown cost profile {profile}")
        self.statutory = table["statutory"]
        self.profile_rows = table["profiles"][profile]
        self.profile = profile
        self.multiplier = multiplier
        self.slippage_bps = slippage_bps
        self.verified = all(r.get("verified") for rows in self.statutory.values() for r in rows) and all(
            r.get("verified") for r in self.profile_rows)

    @classmethod
    def from_file(cls, path: Path, profile: str, multiplier: float = 1.0, slippage_bps: float = 10.0) -> CostModel:
        return cls(read_yaml(path), profile, multiplier, slippage_bps)

    def slipped(self, price: float, side: str) -> float:
        s = self.slippage_bps / 1e4
        return price * (1 + s) if side == "buy" else price * (1 - s)

    def costs(self, d: date, side: str, value: float) -> CostBreakdown:
        """Explicit charges for one order of `value` INR (slippage is in the fill price, not here)."""
        if side not in ("buy", "sell"):
            raise ValueError(side)
        st = self.statutory
        stt = value * _window(st["stt"], d, "stt")[side]
        stamp = value * _window(st["stamp_duty"], d, "stamp_duty")[side]
        exch = value * _window(st["exchange_txn"], d, "exchange_txn")[side]
        sebi = value * _window(st["sebi_fee"], d, "sebi_fee")[side]
        gst_rate = _window(st["gst"], d, "gst")["rate"]
        prof = _window(self.profile_rows, d, f"profile {self.profile}")
        brokerage = value * prof["brokerage_rate"]
        if prof.get("brokerage_max_per_order"):
            brokerage = min(brokerage, prof["brokerage_max_per_order"])
        dp = prof["dp_charge_per_sell"] if side == "sell" else 0.0
        gst = gst_rate * (brokerage + exch + sebi + dp)
        m = self.multiplier
        return CostBreakdown(brokerage * m, stt * m, exch * m, sebi * m, stamp * m, dp * m, gst * m)

    def buy_cost_per_share_estimate(self, d: date, price: float) -> float:
        """Upper-bound estimate for the cash constraint: proportional costs plus slippage on one share."""
        c = self.costs(d, "buy", price)
        return self.slipped(price, "buy") - price + c.total


def floor_shares(x: float) -> int:
    return max(0, math.floor(x + 1e-9)) if math.isfinite(x) else 0

"""Portfolio state objects."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date


@dataclass
class Position:
    instrument_id: str
    symbol: str
    qty: int
    entry_date: date
    entry_ref: float          # session open (reference entry price)
    entry_fill: float         # open after slippage
    initial_stop: float
    active_stop: float
    highest_close: float
    last_close: float
    risk_per_share: float     # entry_fill - initial_stop; committed risk is never released by trailing
    entry_value: float        # qty * entry_fill at entry; gross P&L = proceeds + cash_in_lieu - entry_value
    entry_costs: float
    entry_slippage: float
    sector: str | None
    sessions_held: int = 0
    time_exit_pending: bool = False
    dividends: float = 0.0
    cash_in_lieu: float = 0.0
    adjust_factor: float = 1.0  # product of split/bonus/demerger factors applied while held

    @property
    def committed_risk(self) -> float:
        return self.risk_per_share * self.qty

    @property
    def market_value(self) -> float:
        return self.qty * self.last_close


@dataclass
class Order:
    instrument_id: str
    symbol: str
    signal_date: date
    signal_close: float
    signal_atr: float
    median_tv: float
    strength: float
    rank: int
    sessions_left: int


@dataclass
class Trade:
    instrument_id: str
    symbol: str
    entry_date: date
    entry_price: float
    exit_date: date
    exit_price: float
    qty: int
    exit_reason: str
    sessions_held: int
    gross_pnl: float
    costs: float
    slippage: float
    dividends: float
    net_pnl: float
    initial_stop: float
    adjust_factor: float = 1.0
    extra: dict = field(default_factory=dict)

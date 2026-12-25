"""Event-driven daily backtester for EDGE-001 (spec §8). Simulation runs on raw (unadjusted) prices.

Daily order (documented in docs/EXECUTION_MODEL.md):
  1. Corporate actions effective today (split/bonus/demerger adjust holdings and orders; dividends -> cash)
  2. Opening gaps through active stops -> exit at the open
  3. Scheduled time exits -> exit at the open
  4. Yesterday's entry orders -> fill at the open (gap filter, stop feasibility, sizing, limits)
  5. Intraday stop touches, including the same-bar stop of a new entry (conservative)
  6. Close: highest close, holding count, trailing stop for the NEXT session, time-exit scheduling
  7. Signals -> rank -> next-session orders for the free slots
  8. Mark to market and snapshot
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date

import pandas as pd

from project_edge.config.validation import ExperimentConfig
from project_edge.execution.costs import CostModel
from project_edge.execution.stops import is_locked, next_stop, stop_fill
from project_edge.portfolio.models import Order, Position, Trade
from project_edge.portfolio.risk import cap_by_limits
from project_edge.portfolio.sizing import size_position


@dataclass
class MarketData:
    """Per-session lookups: signals[d][instrument_id] -> row dict (raw prices + indicators)."""
    sessions: list[date]
    signals: dict[date, dict[str, dict]]
    actions: dict[date, list[dict]]           # effective_date -> accepted actions (incl. dividends)
    universe: Callable[[date], set[str]]      # point-in-time members on a date
    sector_of: Callable[[str], str | None]
    regime: dict[date, bool] | None = None    # EDGE-001B only


@dataclass
class BacktestResult:
    trades: list[Trade] = field(default_factory=list)
    daily: list[dict] = field(default_factory=list)
    candidates: list[dict] = field(default_factory=list)
    orders_log: list[dict] = field(default_factory=list)
    costs: list[dict] = field(default_factory=list)
    exceptions: list[dict] = field(default_factory=list)
    open_positions: list[Position] = field(default_factory=list)


class Backtester:
    def __init__(self, cfg: ExperimentConfig, md: MarketData, cost_model: CostModel,
                 start: date, end: date | None = None):
        self.cfg, self.md, self.cm = cfg, md, cost_model
        self.sessions = [d for d in md.sessions if d >= start and (end is None or d <= end)]
        if not self.sessions:
            raise ValueError("no sessions in the evaluation window")
        if cfg.strategy.regime_filter and md.regime is None:
            raise ValueError("regime_filter is on but no regime series was supplied")
        self.cash = cfg.portfolio.initial_capital
        self.positions: dict[str, Position] = {}
        self.orders: list[Order] = []
        self.res = BacktestResult()
        self.prev_nav = self.cash

    # ---- helpers -------------------------------------------------------------------------------------
    def _exc(self, d: date, kind: str, iid: str = "", detail: str = "") -> None:
        self.res.exceptions.append({"date": d, "kind": kind, "instrument_id": iid, "detail": detail})

    def _sell(self, d: date, p: Position, ref: float, reason: str) -> None:
        fill = self.cm.slipped(ref, "sell")
        value = p.qty * fill
        c = self.cm.costs(d, "sell", value)
        self.cash += value - c.total
        self.res.costs.append({"date": d, "instrument_id": p.instrument_id, "side": "sell", "value": value,
                               "slippage": p.qty * (ref - fill), **c.__dict__, "total": c.total})
        gross = value + p.cash_in_lieu - p.entry_value
        slip = p.entry_slippage + p.qty * (ref - fill)
        costs = p.entry_costs + c.total
        self.res.trades.append(Trade(
            p.instrument_id, p.symbol, p.entry_date, p.entry_fill, d, fill, p.qty, reason, p.sessions_held,
            gross, costs, slip, p.dividends, gross - costs + p.dividends, p.initial_stop, p.adjust_factor))
        del self.positions[p.instrument_id]

    def _nav(self) -> float:
        return self.cash + sum(p.market_value for p in self.positions.values())

    def _committed_risk(self) -> float:
        return sum(p.committed_risk for p in self.positions.values())

    def _sector_value(self, sector: str | None) -> float | None:
        if sector is None:
            return None
        return sum(p.market_value for p in self.positions.values() if p.sector == sector)

    # ---- daily steps ---------------------------------------------------------------------------------
    def _corporate_actions(self, d: date) -> None:
        for a in self.md.actions.get(d, []):
            iid, kind = a["instrument_id"], a["kind"]
            p = self.positions.get(iid)
            if kind == "dividend":
                if p is not None and a.get("dividend"):
                    amt = p.qty * float(a["dividend"])
                    self.cash += amt
                    p.dividends += amt
                continue
            f = float(a["factor"])
            if p is not None:
                if kind == "split_bonus":
                    exact = p.qty / f
                    new_qty = int(exact + 1e-9)
                    lieu = (exact - new_qty) * p.last_close * f
                    p.qty = new_qty
                else:  # demerger: shares unchanged, value of the spun-off part credited as cash
                    lieu = p.qty * p.last_close * (1 - f)
                self.cash += lieu
                p.cash_in_lieu += lieu
                for attr in ("entry_ref", "entry_fill", "initial_stop", "active_stop", "highest_close",
                             "last_close", "risk_per_share"):
                    setattr(p, attr, getattr(p, attr) * f)
                p.adjust_factor *= f
                self._exc(d, f"corporate_action_{kind}", iid, f"factor {f}; qty now {p.qty}; cash {lieu:.2f}")
            for o in self.orders:
                if o.instrument_id == iid:
                    o.signal_close *= f
                    o.signal_atr *= f

    def _open_exits(self, d: date, bars: dict) -> None:
        for p in list(self.positions.values()):
            b = bars.get(p.instrument_id)
            if b is None:
                self._exc(d, "held_position_missing_bar", p.instrument_id,
                          "stop and time exit cannot be evaluated today")
                continue
            gap = b["open"] <= p.active_stop
            if not (gap or p.time_exit_pending):
                continue
            if is_locked(b["open"], b["high"], b["low"], b["close"]):
                self._exc(d, "exit_blocked_locked_bar", p.instrument_id, "exit deferred")
                continue
            self._sell(d, p, b["open"], "stop_gap" if gap else "time_exit")

    def _entries(self, d: date, bars: dict, nav_prev: float) -> None:
        s, pf = self.cfg.strategy, self.cfg.portfolio
        keep: list[Order] = []
        for o in sorted(self.orders, key=lambda o: o.rank):
            log = {"date": d, "instrument_id": o.instrument_id, "symbol": o.symbol, "signal_date": o.signal_date}
            b = bars.get(o.instrument_id)
            if b is None:
                o.sessions_left -= 1
                if o.sessions_left > 0:
                    keep.append(o)
                else:
                    self.res.orders_log.append({**log, "status": "expired_no_bar"})
                continue
            if is_locked(b["open"], b["high"], b["low"], b["close"]):
                o.sessions_left -= 1
                (keep.append(o) if o.sessions_left > 0 else
                 self.res.orders_log.append({**log, "status": "expired_locked_bar"}))
                self._exc(d, "entry_blocked_locked_bar", o.instrument_id)
                continue
            opn = b["open"]
            stop = opn - s.initial_stop_atr * o.signal_atr
            if o.instrument_id in self.positions:
                status = "rejected_already_held"
            elif opn > o.signal_close + s.max_entry_gap_atr * o.signal_atr:
                status = "rejected_gap_up"
            elif opn <= o.signal_close - s.initial_stop_atr * o.signal_atr:
                status = "rejected_stop_infeasible"
            elif len(self.positions) >= pf.max_positions:
                status = "rejected_no_slot"
            else:
                status = None
            if status:
                self.res.orders_log.append({**log, "status": status, "open": opn})
                continue
            fill = self.cm.slipped(opn, "buy")
            sz = size_position(nav_prev, self.cash, fill, stop, o.median_tv,
                               self.cm.buy_cost_per_share_estimate(d, opn), pf.risk_per_trade,
                               pf.max_positions, s.max_participation)
            sector = self.md.sector_of(o.instrument_id)
            if sector is None:
                self._exc(d, "sector_unknown_cap_not_enforced", o.instrument_id)
            qty, limit = cap_by_limits(sz.qty, fill, stop, nav_prev, self._committed_risk(),
                                       self._sector_value(sector), pf.max_aggregate_risk,
                                       pf.max_stock_weight, pf.max_sector_weight)
            # Cash constraint re-checked with exact costs (never negative cash).
            while qty > 0 and qty * fill + self.cm.costs(d, "buy", qty * fill).total > self.cash:
                qty -= 1
                limit = limit or "cash_exact"
            entry_log = {**log, "open": opn, "fill": fill, "stop": stop, "q_risk": sz.q_risk,
                         "q_alloc": sz.q_alloc, "q_cash": sz.q_cash, "q_liq": sz.q_liq,
                         "binding": limit or sz.binding, "qty": qty}
            if qty <= 0:
                self.res.orders_log.append({**entry_log, "status": "rejected_zero_qty"})
                continue
            value = qty * fill
            c = self.cm.costs(d, "buy", value)
            self.cash -= value + c.total
            self.res.costs.append({"date": d, "instrument_id": o.instrument_id, "side": "buy", "value": value,
                                   "slippage": qty * (fill - opn), **c.__dict__, "total": c.total})
            self.positions[o.instrument_id] = Position(
                o.instrument_id, o.symbol, qty, d, opn, fill, stop, stop, highest_close=0.0,
                last_close=fill, risk_per_share=fill - stop, entry_value=value, entry_costs=c.total,
                entry_slippage=qty * (fill - opn), sector=sector)  # closes are set in step 6
            self.res.orders_log.append({**entry_log, "status": "filled"})
        self.orders = keep

    def _intraday_stops(self, d: date, bars: dict) -> None:
        for p in list(self.positions.values()):
            b = bars.get(p.instrument_id)
            if b is None or is_locked(b["open"], b["high"], b["low"], b["close"]):
                continue
            hit = stop_fill(b["open"], b["low"], p.active_stop)
            if hit:
                ref, kind = hit
                same_bar = p.entry_date == d
                if same_bar:
                    self._exc(d, "ambiguous_same_bar_entry_stop", p.instrument_id,
                              "entry and stop on the same bar; stop assumed hit after the entry")
                self._sell(d, p, ref, "stop_same_bar" if same_bar else kind)

    def _close(self, d: date, bars: dict) -> None:
        s = self.cfg.strategy
        for p in self.positions.values():
            p.sessions_held += 1
            b = bars.get(p.instrument_id)
            if b is None:
                continue
            p.last_close = b["close"]
            p.highest_close = max(p.highest_close, b["close"])
            atr = b.get("atr")
            if atr is not None and atr == atr:  # not NaN
                p.active_stop = next_stop(p.active_stop, p.highest_close, atr, s.trailing_stop_atr, p.initial_stop)
            if p.sessions_held >= s.max_holding_sessions:
                p.time_exit_pending = True

    def _signals(self, d: date, bars: dict) -> None:
        s, pf = self.cfg.strategy, self.cfg.portfolio
        members = self.md.universe(d)
        regime_ok = True
        if s.regime_filter:
            regime_ok = bool(self.md.regime.get(d, False))
        cands = []
        for iid, b in bars.items():
            if not b.get("signal"):
                continue
            reason = None
            if iid not in members:
                reason = "not_in_universe"
            elif not regime_ok:
                reason = "regime_filter"
            elif iid in self.positions:
                reason = "already_held"
            cands.append((b, reason))
        eligible = sorted((b for b, r in cands if r is None),
                          key=lambda b: (-b["strength"], -b["median_tv"], b["symbol"]))
        pending_exits = sum(p.time_exit_pending for p in self.positions.values())
        free = max(pf.max_positions - (len(self.positions) - pending_exits), 0)
        for rank, b in enumerate(eligible, 1):
            accepted = rank <= free
            self.res.candidates.append({"date": d, "instrument_id": b["instrument_id"], "symbol": b["symbol"],
                                        "strength": b["strength"], "median_tv": b["median_tv"], "rank": rank,
                                        "decision": "order" if accepted else "rejected_no_slot"})
            if accepted:
                self.orders.append(Order(b["instrument_id"], b["symbol"], d, b["close"], b["atr"],
                                         b["median_tv"], b["strength"], rank, s.order_expiry_sessions))
        for b, r in cands:
            if r is not None:
                self.res.candidates.append({"date": d, "instrument_id": b["instrument_id"], "symbol": b["symbol"],
                                            "strength": b["strength"], "median_tv": b["median_tv"], "rank": None,
                                            "decision": f"rejected_{r}"})

    def run(self) -> BacktestResult:
        for d in self.sessions:
            bars = self.md.signals.get(d, {})
            nav_prev = self.prev_nav
            self._corporate_actions(d)
            self._open_exits(d, bars)
            self._entries(d, bars, nav_prev)
            self._intraday_stops(d, bars)
            self._close(d, bars)
            self._signals(d, bars)
            nav = self._nav()
            invested = nav - self.cash
            self.res.daily.append({"date": d, "cash": self.cash, "invested": invested, "nav": nav,
                                   "positions": len(self.positions), "committed_risk": self._committed_risk(),
                                   "exposure": invested / nav if nav else 0.0, "pending_orders": len(self.orders)})
            if self.cash < -1e-6:
                raise AssertionError(f"negative cash on {d}: {self.cash}")
            self.prev_nav = nav
        self.res.open_positions = list(self.positions.values())
        return self.res


def to_frames(res: BacktestResult) -> dict[str, pd.DataFrame]:
    trades = pd.DataFrame([t.__dict__ for t in res.trades]).drop(columns=["extra"], errors="ignore")
    open_pos = pd.DataFrame([{**p.__dict__, "unrealized_pnl": p.market_value + p.cash_in_lieu - p.entry_value}
                             for p in res.open_positions])
    return {"trade_ledger": trades, "daily_portfolio": pd.DataFrame(res.daily),
            "rejected_signals": pd.DataFrame(res.candidates), "orders": pd.DataFrame(res.orders_log),
            "cost_breakdown": pd.DataFrame(res.costs), "exceptions": pd.DataFrame(res.exceptions),
            "open_positions": open_pos}

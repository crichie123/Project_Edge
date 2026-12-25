"""Out-of-sample seal, chronological partitions and rolling walk-forward (spec §11.1, decision D-2).

The partition named "out_of_sample" is sealed: runs end the day before it starts unless the caller unlocks it.
Partitions are slices of one continuous run. Walk-forward test windows are independent backtests that start
flat with the initial capital (decision 2026-12-25); EDGE-001 has fixed parameters, so the training window
fits nothing and only fixes where the first test window starts.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

import pandas as pd

from project_edge.analytics.metrics import summary
from project_edge.config.validation import PeriodsConfig
from project_edge.engine.backtester import Backtester, to_frames

OOS_PARTITION = "out_of_sample"
WINDOW_METRICS = ["sessions", "net_return", "cagr", "ann_vol", "sharpe", "max_drawdown", "avg_exposure",
                  "total_trades", "win_rate", "profit_factor", "expectancy", "total_costs"]


def oos_start(periods: PeriodsConfig) -> date | None:
    return next((p.start for p in periods.partitions if p.name == OOS_PARTITION), None)


def run_end(periods: PeriodsConfig, last_session: date, unlock_oos: bool) -> date:
    """Last session a run may use: evaluation_end (or the latest session), cut before the OOS partition unless unlocked."""
    end = min(periods.evaluation_end or last_session, last_session)
    seal = oos_start(periods)
    if seal is not None and not unlock_oos:
        end = min(end, seal - timedelta(days=1))
    return end


def _add_months(d: date, n: int) -> date:
    return (pd.Timestamp(d) + pd.DateOffset(months=n)).date()


@dataclass(frozen=True)
class Window:
    number: int
    train_start: date
    train_end: date
    test_start: date
    test_end: date
    partial: bool          # test window cut short by the run end


def windows(periods: PeriodsConfig, end: date) -> list[Window]:
    wf = periods.walk_forward
    out = []
    train_start = periods.evaluation_start
    while True:
        test_start = _add_months(train_start, wf.train_months)
        if test_start > end:
            return out
        full_end = _add_months(test_start, wf.test_months) - timedelta(days=1)
        out.append(Window(len(out) + 1, train_start, test_start - timedelta(days=1), test_start,
                          min(full_end, end), full_end > end))
        train_start = _add_months(train_start, wf.step_months)


def _metrics_row(daily: pd.DataFrame, trades: pd.DataFrame, costs: pd.DataFrame, rf: float, ppy: int) -> dict:
    s = summary(daily, trades, costs, rf, ppy)
    return {k: s.get(k) for k in WINDOW_METRICS}


def partition_table(frames: dict[str, pd.DataFrame], periods: PeriodsConfig, start: date, end: date,
                    rf: float, ppy: int) -> pd.DataFrame:
    """Metrics per partition, sliced from one continuous run. A partition's return is measured from the NAV at
    the close before its first session; trades and costs are attributed by date (trades by exit date)."""
    daily, trades, costs = frames["daily_portfolio"], frames["trade_ledger"], frames["cost_breakdown"]
    rows = []
    for p in periods.partitions:
        p_end = p.end or end
        if p.start > end or p_end < start:
            rows.append({"partition": p.name, "start": p.start, "end": p.end, "status": "sealed" if p.start > end
                         else "outside_run"})
            continue
        lo, hi = max(p.start, start), min(p_end, end)
        idx = daily.index[(daily.date >= lo) & (daily.date <= hi)]
        if len(idx) == 0:
            rows.append({"partition": p.name, "start": lo, "end": hi, "status": "no_sessions"})
            continue
        first = daily.index.get_loc(idx[0])
        d = daily.iloc[max(first - 1, 0): daily.index.get_loc(idx[-1]) + 1]
        t = trades[(trades.exit_date >= lo) & (trades.exit_date <= hi)] if len(trades) else trades
        c = costs[(costs.date >= lo) & (costs.date <= hi)] if len(costs) else costs
        status = "complete" if (lo == p.start and hi == p_end) else "partial"
        rows.append({"partition": p.name, "start": lo, "end": hi, "status": status,
                     **_metrics_row(d, t, c, rf, ppy), "sessions": len(idx)})  # prior-close row not counted
    return pd.DataFrame(rows)


def run_windows(cfg, md, cm, wins: list[Window], rf: float, ppy: int) -> tuple[pd.DataFrame, pd.DataFrame, list]:
    """One independent backtest per test window. Returns (window table, all trades with a window column,
    positions still open at each window end)."""
    rows, trades, still_open = [], [], []
    for w in wins:
        base = {"window": w.number, "train_start": w.train_start, "train_end": w.train_end,
                "test_start": w.test_start, "test_end": w.test_end, "partial": w.partial}
        try:
            res = Backtester(cfg, md, cm, w.test_start, w.test_end).run()
        except ValueError as e:
            if "no sessions" not in str(e):
                raise
            rows.append({**base, "status": "no_sessions"})
            continue
        f = to_frames(res)
        rows.append({**base, "status": "partial" if w.partial else "complete",
                     "open_at_end": len(res.open_positions),
                     **_metrics_row(f["daily_portfolio"], f["trade_ledger"], f["cost_breakdown"], rf, ppy)})
        if len(f["trade_ledger"]):
            trades.append(f["trade_ledger"].assign(window=w.number))
        still_open += [(w.number, p.instrument_id) for p in res.open_positions]
    return pd.DataFrame(rows), (pd.concat(trades, ignore_index=True) if trades else pd.DataFrame()), still_open


def consistency(table: pd.DataFrame) -> dict:
    """Spec §13 'repeatedly viable across windows': counts over complete windows only."""
    done = table[table.status == "complete"] if len(table) else table
    if done.empty:
        return {"complete_windows": 0}
    return {"complete_windows": int(len(done)), "positive_windows": int((done.net_return > 0).sum()),
            "median_window_return": float(done.net_return.median()),
            "worst_window_return": float(done.net_return.min()),
            "worst_window_drawdown": float(done.max_drawdown.min())}

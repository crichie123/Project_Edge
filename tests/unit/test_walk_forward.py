"""OOS seal, window construction, partition slicing and independent walk-forward windows (step 10b)."""

from datetime import date

import pandas as pd
import pytest

from project_edge.engine.backtester import Backtester, to_frames
from project_edge.validation.walk_forward import Window, consistency, partition_table, run_end, run_windows, windows
from tests.conftest import bar, business_days, market


def test_run_end_seals_out_of_sample(exp_cfg):
    p = exp_cfg.periods
    assert run_end(p, date(2026, 12, 24), unlock_oos=False) == date(2025, 6, 30)
    assert run_end(p, date(2026, 12, 24), unlock_oos=True) == date(2026, 12, 24)
    assert run_end(p, date(2024, 3, 1), unlock_oos=False) == date(2024, 3, 1)   # data ends before the seal


def test_run_end_respects_evaluation_end(exp_cfg):
    p = exp_cfg.periods.model_copy(update={"evaluation_end": date(2025, 3, 31)})
    assert run_end(p, date(2026, 12, 24), unlock_oos=True) == date(2025, 3, 31)


def test_windows_up_to_the_seal(exp_cfg):
    ws = windows(exp_cfg.periods, date(2025, 6, 30))
    assert [(w.train_start, w.train_end, w.test_start, w.test_end, w.partial) for w in ws] == [
        (date(2022, 11, 1), date(2024, 10, 31), date(2024, 11, 1), date(2025, 4, 30), False),
        (date(2023, 5, 1), date(2025, 4, 30), date(2025, 5, 1), date(2025, 6, 30), True),
    ]


def test_windows_with_oos_unlocked(exp_cfg):
    ws = windows(exp_cfg.periods, date(2026, 12, 24))
    assert [w.test_start for w in ws] == [date(2024, 11, 1), date(2025, 5, 1), date(2025, 11, 1),
                                          date(2026, 5, 1), date(2026, 11, 1)]
    assert [w.partial for w in ws] == [False, False, False, False, True]
    assert windows(exp_cfg.periods, date(2024, 10, 31)) == []


DAYS = business_days(date(2024, 3, 4), 30)


def test_run_windows_are_independent(exp_cfg, cost_model):
    md = market(DAYS, [{"X": bar("X", 100, 101, 99, 100, signal=(i == 0))} for i in range(len(DAYS))])
    wins = [Window(1, DAYS[0], DAYS[0], DAYS[0], DAYS[9], False),
            Window(2, DAYS[10], DAYS[10], DAYS[10], DAYS[19], False),
            Window(3, date(2025, 1, 1), date(2025, 1, 1), date(2025, 1, 1), date(2025, 1, 31), True)]
    table, trades, still_open = run_windows(exp_cfg, md, cost_model, wins, 0.065, 252)
    assert list(table.status) == ["complete", "complete", "no_sessions"]
    # window 1 enters and holds to its end; window 2 starts flat with the initial capital and has no signal
    assert table.open_at_end.iloc[0] == 1 and table.open_at_end.iloc[1] == 0
    assert still_open == [(1, "X")]
    assert table.total_trades.iloc[1] == 0 and table.net_return.iloc[1] == pytest.approx(0.0)
    w2 = to_frames(Backtester(exp_cfg, md, cost_model, DAYS[10], DAYS[19]).run())["daily_portfolio"]
    assert w2.nav.iloc[0] == pytest.approx(exp_cfg.portfolio.initial_capital)
    cons = consistency(table)
    assert cons["complete_windows"] == 2 and "worst_window_drawdown" in cons


def test_consistency_without_complete_windows():
    assert consistency(pd.DataFrame({"status": ["partial"], "net_return": [0.1], "max_drawdown": [-0.1]})) == {
        "complete_windows": 0}


def test_partition_table_slices_from_prior_close(exp_cfg):
    days = business_days(date(2024, 6, 24), 10)          # 2024-06-24 .. 2024-07-05
    nav = [100.0, 101, 102, 103, 104, 110, 111, 112, 113, 114]
    daily = pd.DataFrame({"date": days, "nav": nav, "cash": nav, "exposure": 0.0})
    trades = pd.DataFrame({"exit_date": [days[2], days[7]], "net_pnl": [5.0, -2.0],
                           "entry_date": [days[0], days[5]], "sessions_held": [3, 3]})
    frames = {"daily_portfolio": daily, "trade_ledger": trades, "cost_breakdown": pd.DataFrame()}
    t = partition_table(frames, exp_cfg.periods, days[0], days[-1], 0.065, 252).set_index("partition")
    assert t.loc["development", "status"] == "partial"           # run starts after the partition start
    assert t.loc["validation", "status"] == "partial"            # run ends before the partition end
    assert t.loc["out_of_sample", "status"] == "sealed"
    # validation starts 2024-07-01 (nav 110); its return is measured from the 2024-06-28 close (104)
    assert t.loc["validation", "net_return"] == pytest.approx(114 / 104 - 1)
    assert t.loc["development", "net_return"] == pytest.approx(104 / 100 - 1)
    assert t.loc["development", "total_trades"] == 1 and t.loc["validation", "total_trades"] == 1
    assert t.loc["development", "sessions"] == 5 and t.loc["validation", "sessions"] == 5

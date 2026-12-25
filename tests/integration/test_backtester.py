"""Synthetic end-to-end runs of the event loop. Dates are in 2024 so the cost table covers them."""

from datetime import date

import pytest

from project_edge.engine.backtester import Backtester, to_frames
from tests.conftest import bar, business_days, market, with_overrides

DAYS = business_days(date(2024, 3, 4), 10)


def flat(iid="X", px=100.0, **kw):
    return bar(iid, px, px + 1, px - 1, px, **kw)


def run(cfg, cm, bars_by_day, **mk):
    days = DAYS[:len(bars_by_day)]
    return Backtester(cfg, market(days, bars_by_day, **mk), cm, days[0]).run()


def statuses(res):
    return [o["status"] for o in res.orders_log]


def test_entry_then_gap_stop(exp_cfg, cost_model):
    # signal close 100, atr 2 -> entry at 101 open, stop 97; next day opens at 96 -> stop_gap at the open
    res = run(exp_cfg, cost_model, [
        {"X": flat(signal=True)},
        {"X": bar("X", 101, 103, 100, 102)},
        {"X": bar("X", 96, 98, 95, 97)},
    ])
    assert statuses(res) == ["filled"]
    t = res.trades[0]
    assert t.exit_reason == "stop_gap" and t.entry_date == DAYS[1] and t.exit_date == DAYS[2]
    assert t.exit_price == pytest.approx(96 * (1 - 0.001))
    assert t.net_pnl < 0
    assert t.initial_stop == pytest.approx(97)


def test_gap_up_entry_skipped(exp_cfg, cost_model):
    res = run(exp_cfg, cost_model, [{"X": flat(signal=True)}, {"X": bar("X", 103, 104, 102, 103)}])
    assert statuses(res) == ["rejected_gap_up"] and not res.trades


def test_stop_infeasible_open_rejected(exp_cfg, cost_model):
    res = run(exp_cfg, cost_model, [{"X": flat(signal=True)}, {"X": bar("X", 96, 97, 95, 96)}])
    assert statuses(res) == ["rejected_stop_infeasible"]


def test_locked_bar_expires_one_session_order(exp_cfg, cost_model):
    res = run(exp_cfg, cost_model, [{"X": flat(signal=True)}, {"X": bar("X", 101, 101, 101, 101)}])
    assert statuses(res) == ["expired_locked_bar"] and not res.open_positions


def test_locked_bar_defers_entry_when_order_lives_longer(exp_cfg, cost_model):
    cfg = with_overrides(exp_cfg, strategy={"order_expiry_sessions": 2})
    res = run(cfg, cost_model, [
        {"X": flat(signal=True)},
        {"X": bar("X", 101, 101, 101, 101)},
        {"X": bar("X", 101, 102, 100, 101.5)},
    ])
    assert any(e["kind"] == "entry_blocked_locked_bar" for e in res.exceptions)
    assert statuses(res) == ["filled"] and res.open_positions[0].entry_date == DAYS[2]


def test_same_bar_stop_is_conservative(exp_cfg, cost_model):
    res = run(exp_cfg, cost_model, [{"X": flat(signal=True)}, {"X": bar("X", 101, 102, 96, 99)}])
    assert res.trades[0].exit_reason == "stop_same_bar"
    assert any(e["kind"] == "ambiguous_same_bar_entry_stop" for e in res.exceptions)


def test_time_exit_counts_entry_day_as_session_one(exp_cfg, cost_model):
    cfg = with_overrides(exp_cfg, strategy={"max_holding_sessions": 3})
    res = run(cfg, cost_model, [{"X": flat(signal=True)}] + [{"X": flat(px=101 + i)} for i in range(4)])
    t = res.trades[0]
    assert t.exit_reason == "time_exit" and t.exit_date == DAYS[4] and t.sessions_held == 3


def test_trailing_stop_ratchets_and_exits(exp_cfg, cost_model):
    path = [flat(signal=True), flat(px=101), flat(px=110), flat(px=120), bar("X", 115, 116, 113, 114)]
    res = run(exp_cfg, cost_model, [{"X": b} for b in path])
    # after the close of 120 with atr 2 the stop is 120 - 6 = 114; the next bar's low 113 touches it
    t = res.trades[0]
    assert t.exit_reason == "stop_intraday" and t.exit_price == pytest.approx(114 * (1 - 0.001))


def test_ranking_and_slot_limit(exp_cfg, cost_model):
    cfg = with_overrides(exp_cfg, portfolio={"max_positions": 1})
    res = run(cfg, cost_model, [
        {"A": flat("A", signal=True, strength=1.0), "B": flat("B", signal=True, strength=2.0)},
        {"A": flat("A", px=100.5), "B": flat("B", px=100.5)},
    ])
    decisions = {c["instrument_id"]: c["decision"] for c in res.candidates if c["date"] == DAYS[0]}
    assert decisions == {"B": "order", "A": "rejected_no_slot"}
    assert [p.instrument_id for p in res.open_positions] == ["B"]


def test_non_member_signal_ignored(exp_cfg, cost_model):
    res = run(exp_cfg, cost_model, [{"X": flat(signal=True)}, {"X": flat(px=100.5)}], members=set())
    assert res.candidates[0]["decision"] == "rejected_not_in_universe" and not res.orders_log


def test_split_while_held_adjusts_quantity_and_stops(exp_cfg, cost_model):
    res = run(exp_cfg, cost_model, [
        {"X": flat(signal=True)},
        {"X": bar("X", 101, 102, 100, 101)},
        {"X": bar("X", 50.5, 51, 50, 50.5, atr=1.0)},
    ], actions={DAYS[2]: [{"instrument_id": "X", "kind": "split_bonus", "factor": 0.5}]})
    p = res.open_positions[0]
    qty_before = next(o["qty"] for o in res.orders_log if o["status"] == "filled")
    assert p.qty == qty_before * 2
    assert p.initial_stop == pytest.approx(97 * 0.5) and p.adjust_factor == 0.5


def test_dividend_credited_as_cash(exp_cfg, cost_model):
    res = run(exp_cfg, cost_model, [
        {"X": flat(signal=True)}, {"X": bar("X", 101, 102, 100, 101)}, {"X": flat(px=101)},
    ], actions={DAYS[2]: [{"instrument_id": "X", "kind": "dividend", "dividend": 5.0}]})
    p = res.open_positions[0]
    assert p.dividends == pytest.approx(5.0 * p.qty)


def test_cash_and_nav_consistency(exp_cfg, cost_model):
    res = run(exp_cfg, cost_model, [
        {"X": flat(signal=True)}, {"X": bar("X", 101, 103, 100, 102)}, {"X": bar("X", 96, 98, 95, 97)},
    ])
    frames = to_frames(res)
    daily = frames["daily_portfolio"]
    assert (daily.cash >= 0).all()
    start = exp_cfg.portfolio.initial_capital
    # after the round trip NAV = start + net P&L (no open positions left)
    assert daily.nav.iloc[-1] == pytest.approx(start + res.trades[0].net_pnl)
    assert frames["cost_breakdown"].total.sum() == pytest.approx(res.trades[0].costs)


def test_regime_filter_requires_series(exp_cfg, cost_model):
    cfg = with_overrides(exp_cfg, strategy={"regime_filter": True})
    with pytest.raises(ValueError):
        Backtester(cfg, market(DAYS[:1], [{}]), cost_model, DAYS[0])
    res = run(cfg, cost_model, [{"X": flat(signal=True)}], regime={DAYS[0]: False})
    assert res.candidates[0]["decision"] == "rejected_regime_filter"

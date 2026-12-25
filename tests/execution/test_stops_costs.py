from datetime import date

import pytest
from hypothesis import given
from hypothesis import strategies as st

from project_edge.execution.costs import CostError, CostModel, floor_shares
from project_edge.execution.stops import is_locked, next_stop, stop_fill


def test_gap_through_stop_fills_at_open():
    assert stop_fill(95, 94, 97) == (95, "stop_gap")


def test_intraday_touch_fills_at_stop():
    assert stop_fill(100, 96, 97) == (97, "stop_intraday")


def test_no_trigger():
    assert stop_fill(100, 98, 97) is None


def test_locked_bar():
    assert is_locked(10, 10, 10, 10)
    assert not is_locked(10, 11, 9, 10)


def test_trailing_never_below_initial():
    assert next_stop(90, 95, 5, 3, 90) == 90


@given(st.lists(st.tuples(st.floats(1, 1000), st.floats(0.01, 50)), min_size=1, max_size=60))
def test_trailing_stop_never_decreases(path):
    initial = 50.0
    stop, hi = initial, 0.0
    for close, atr in path:
        hi = max(hi, close)
        new = next_stop(stop, hi, atr, 3.0, initial)
        assert new >= stop and new >= initial
        stop = new


TABLE = {
    "statutory": {
        "stt": [{"from": "2020-01-01", "to": None, "buy": 0.001, "sell": 0.001}],
        "stamp_duty": [{"from": "2020-01-01", "to": None, "buy": 0.00015, "sell": 0.0}],
        "exchange_txn": [{"from": "2020-01-01", "to": "2024-09-30", "buy": 0.0000325, "sell": 0.0000325},
                         {"from": "2024-10-01", "to": None, "buy": 0.0000297, "sell": 0.0000297}],
        "sebi_fee": [{"from": "2020-01-01", "to": None, "buy": 0.000001, "sell": 0.000001}],
        "gst": [{"from": "2020-01-01", "to": None, "rate": 0.18}],
    },
    "profiles": {"p": [{"from": "2020-01-01", "to": None, "brokerage_rate": 0.0, "brokerage_max_per_order": 0.0,
                        "dp_charge_per_sell": 13.5}]},
}


def test_buy_costs_components():
    c = CostModel(TABLE, "p").costs(date(2025, 1, 2), "buy", 100_000)
    assert c.stt == pytest.approx(100)
    assert c.stamp == pytest.approx(15)
    assert c.exchange == pytest.approx(2.97)
    assert c.dp == 0
    assert c.gst == pytest.approx(0.18 * (2.97 + 0.1))


def test_sell_costs_date_effective_and_dp():
    c = CostModel(TABLE, "p").costs(date(2024, 6, 3), "sell", 100_000)
    assert c.exchange == pytest.approx(3.25)
    assert c.stamp == 0 and c.dp == 13.5


def test_multiplier_scales_all_components():
    base = CostModel(TABLE, "p").costs(date(2025, 1, 2), "sell", 50_000).total
    assert CostModel(TABLE, "p", multiplier=2).costs(date(2025, 1, 2), "sell", 50_000).total == pytest.approx(2 * base)


def test_uncovered_date_raises():
    with pytest.raises(CostError):
        CostModel(TABLE, "p").costs(date(2019, 1, 1), "buy", 1000)


def test_slippage_direction():
    cm = CostModel(TABLE, "p", slippage_bps=10)
    assert cm.slipped(100, "buy") == pytest.approx(100.1)
    assert cm.slipped(100, "sell") == pytest.approx(99.9)


def test_unverified_flag():
    assert not CostModel(TABLE, "p").verified


def test_floor_shares():
    assert floor_shares(2.9999999999) == 3
    assert floor_shares(-1) == 0
    assert floor_shares(float("inf")) == 0

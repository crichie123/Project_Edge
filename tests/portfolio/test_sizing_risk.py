from hypothesis import given
from hypothesis import strategies as st

from project_edge.portfolio.risk import cap_by_limits
from project_edge.portfolio.sizing import size_position


def test_minimum_of_four_quantities():
    r = size_position(nav=500_000, cash=500_000, entry=100, stop=96, median_tv=1e9, buy_cost_per_share=0.2,
                      risk_per_trade=0.005, max_positions=15, max_participation=0.01)
    assert r.q_risk == 625          # 2500 / 4
    assert r.q_alloc == 333         # 33333 / 100
    assert r.qty == 333 and r.binding == "allocation"


def test_liquidity_binds():
    r = size_position(500_000, 500_000, 100, 96, 1_000_000, 0.2, 0.005, 15, 0.01)
    assert r.qty == 100 and r.binding == "liquidity"


def test_cash_binds_including_costs():
    r = size_position(500_000, 1_000, 100, 96, 1e9, 1.0, 0.005, 15, 0.01)
    assert r.qty == 9 and r.binding == "cash"


def test_invalid_stop_gives_zero():
    assert size_position(500_000, 500_000, 100, 100, 1e9, 0.2, 0.005, 15, 0.01).qty == 0


def test_aggregate_risk_cap():
    qty, why = cap_by_limits(1000, 100, 90, 100_000, committed_risk=3_500, sector_value=None,
                             max_aggregate_risk=0.04, max_stock_weight=0.2, max_sector_weight=0.25)
    assert qty == 50 and why == "aggregate_risk"   # room 500 / 10


def test_sector_cap_only_when_known():
    q_known, why = cap_by_limits(1000, 100, 99, 100_000, 0, 24_000, 0.04, 0.2, 0.25)
    assert q_known == 10 and why == "sector_weight"
    q_unknown, _ = cap_by_limits(1000, 100, 99, 100_000, 0, None, 0.04, 0.2, 0.25)
    assert q_unknown == 200                         # stock-weight cap only


@given(nav=st.floats(1e3, 1e8), cash=st.floats(-1e3, 1e8), entry=st.floats(1, 1e5), gap=st.floats(0.01, 0.5),
       tv=st.floats(0, 1e10))
def test_quantities_never_negative(nav, cash, entry, gap, tv):
    r = size_position(nav, cash, entry, entry * (1 - gap), tv, entry * 0.002, 0.005, 15, 0.01)
    assert r.qty >= 0
    assert r.qty * (entry + entry * 0.002) <= max(cash, 0) + 1e-6
    q, _ = cap_by_limits(r.qty, entry, entry * (1 - gap), nav, 0.0, None, 0.04, 0.2, 0.25)
    assert 0 <= q <= r.qty

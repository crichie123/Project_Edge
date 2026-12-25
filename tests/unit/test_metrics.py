from datetime import date

import pandas as pd
import pytest

from project_edge.analytics.benchmark import align, compare
from project_edge.analytics.metrics import cagr, drawdown, max_drawdown_duration, trade_stats


def test_cagr_one_year_doubling():
    nav = pd.Series([100.0] + [0] * 251 + [200.0])
    assert cagr(nav, 252) == pytest.approx(1.0)


def test_drawdown_and_duration():
    nav = pd.Series([100, 110, 99, 105, 111, 100.0])
    assert drawdown(nav).min() == pytest.approx(99 / 110 - 1)
    assert max_drawdown_duration(nav) == 2


def test_trade_stats():
    t = pd.DataFrame({"net_pnl": [100, -50, 200, -50], "sessions_held": [5, 3, 10, 2]})
    s = trade_stats(t)
    assert s["win_rate"] == 0.5 and s["profit_factor"] == pytest.approx(3.0)
    assert s["win_loss_ratio"] == pytest.approx(3.0) and s["expectancy"] == pytest.approx(50)
    assert trade_stats(pd.DataFrame()) == {"total_trades": 0}


def test_benchmark_missing_is_reported_not_substituted():
    daily = pd.DataFrame({"date": [date(2024, 1, 1), date(2024, 1, 2)], "nav": [100.0, 101.0]})
    assert align(daily, None) == (None, "Not available: benchmark TRI not imported")
    tri = pd.DataFrame({"date": [date(2024, 1, 1)], "tri": [1000.0]})
    df, status = align(daily, tri)
    assert len(df) == 1 and status.startswith("incomplete: 1")


def test_benchmark_compare_identical_series():
    d = [date(2024, 1, i) for i in range(1, 6)]
    nav = [100, 101, 102, 101, 103.0]
    aligned = pd.DataFrame({"date": d, "nav": nav, "tri": [x * 10 for x in nav]})
    c = compare(aligned, 252)
    assert c["excess_cagr"] == pytest.approx(0) and c["tracking_error"] == pytest.approx(0)

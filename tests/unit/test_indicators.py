from datetime import date

import numpy as np
import pandas as pd
import pytest

from project_edge.indicators.atr import true_range, wilder_atr
from project_edge.indicators.ema import ema
from project_edge.strategies.trend_breakout import compute_signals, segments
from tests.conftest import business_days, with_overrides


def test_ema_seeded_with_sma():
    v = np.array([1.0, 2, 3, 4, 5, 6])
    e = ema(v, 3)
    assert np.isnan(e[:2]).all()
    assert e[2] == pytest.approx(2.0)                 # SMA of 1,2,3
    assert e[3] == pytest.approx(0.5 * 4 + 0.5 * 2.0)  # alpha = 2/(3+1)
    assert e[5] == pytest.approx(0.5 * 6 + 0.5 * (0.5 * 5 + 0.5 * 3.0))


def test_ema_short_series_all_nan():
    assert np.isnan(ema(np.array([1.0, 2.0]), 3)).all()


def test_true_range_uses_previous_close():
    h, lo, c = np.array([10.0, 12, 11]), np.array([9.0, 11, 8]), np.array([9.5, 11.5, 9])
    tr = true_range(h, lo, c)
    assert np.isnan(tr[0])
    assert tr[1] == pytest.approx(2.5)  # |12 - 9.5|
    assert tr[2] == pytest.approx(3.5)  # |8 - 11.5|


def test_wilder_atr_seed_and_smoothing():
    n, p = 8, 3
    h = np.arange(n) + 2.0
    lo = np.arange(n) + 0.0
    c = np.arange(n) + 1.0
    atr = wilder_atr(h, lo, c, p)
    assert np.isnan(atr[:p]).all()
    assert atr[p] == pytest.approx(2.0)          # every TR is 2
    assert atr[p + 1] == pytest.approx(2.0)


def test_segments_break_on_missing_session():
    days = business_days(date(2024, 1, 1), 6)
    idx = {d: i for i, d in enumerate(days)}
    seg = segments([days[0], days[1], days[3], days[4]], idx)
    assert list(seg) == [0, 0, 1, 1]


def _bars(days, closes, tv=2e9):
    c = np.asarray(closes, float)
    return pd.DataFrame({"instrument_id": "X", "symbol": "X", "trade_date": days, "open": c, "high": c + 1,
                         "low": c - 1, "close": c, "volume": 1000, "traded_value": tv})


@pytest.fixture
def small(exp_cfg):
    return with_overrides(exp_cfg, strategy={"ema_period": 5, "ema_slope_lookback": 2, "atr_period": 3,
                                             "breakout_lookback": 3, "liquidity_lookback": 3}).strategy


def test_fresh_breakout_and_prior_high_excludes_today(small):
    closes = [10, 11, 12, 13, 14, 15, 14, 13, 14, 16, 17, 16]
    days = business_days(date(2024, 1, 1), len(closes))
    s = compute_signals(_bars(days, closes), [], days, small)
    # day 9 (16) breaks the prior 3-close high (14,13,14 -> 14); day 10 (17) is a breakout but not fresh.
    assert s.prior_high.iloc[9] == pytest.approx(14)
    assert bool(s.breakout.iloc[9]) and bool(s.fresh.iloc[9])
    assert bool(s.breakout.iloc[10]) and not bool(s.fresh.iloc[10])
    assert bool(s.signal.iloc[9])
    assert s.strength.iloc[9] == pytest.approx((16 - 14) / s.atr.iloc[9])


def test_liquidity_filter_blocks_signal(small):
    closes = [10, 11, 12, 13, 14, 15, 14, 13, 14, 16]
    days = business_days(date(2024, 1, 1), len(closes))
    s = compute_signals(_bars(days, closes, tv=1e6), [], days, small)
    assert bool(s.fresh.iloc[9]) and not bool(s.signal.iloc[9])


def test_missing_session_restarts_warmup(small):
    closes = list(range(10, 30))
    days = business_days(date(2024, 1, 1), len(closes))
    b = _bars(days, closes).drop(index=10).reset_index(drop=True)
    s = compute_signals(b, [], days, small)
    assert s.segment.iloc[10] == 1
    assert s.ema.iloc[10:14].isna().all()       # restarts: needs 5 values again
    assert s.ema.iloc[14] == pytest.approx(np.mean(closes[11:16]))


def test_split_adjustment_has_no_lookahead(small):
    closes = [10, 11, 12, 13, 14, 15, 7.5, 8, 8.5]  # 1:2 split effective on day 6
    days = business_days(date(2024, 1, 1), len(closes))
    s_split = compute_signals(_bars(days, closes), [(days[6], 0.5)], days, small)
    s_plain = compute_signals(_bars(days[:6], closes[:6]), [], days, small)
    # values before the split day equal the unadjusted computation: future actions do not leak backwards
    pd.testing.assert_series_equal(s_split.ema.iloc[:6], s_plain.ema, check_names=False)
    assert s_split.ema.iloc[6] < 10                # expressed in post-split raw terms

"""EDGE-001 signals: fresh 20-session closing breakout above a rising EMA200 (spec §5, §6).

Indicators are computed on the split/bonus-adjusted series and expressed in raw-price terms of the same day
(divide by K_t). Because adj_s / K_t = raw_s * (product of factors effective in (s, t]), a value on day t
depends only on actions already effective by t: no look-ahead through the adjustment.

A missed session breaks the chain (v1.1 §4.2): indicators restart from scratch on the next contiguous
segment and no signal is produced until warm-up completes again.
"""

from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

from project_edge.config.validation import StrategyConfig
from project_edge.data.corporate_actions import cumulative_factor
from project_edge.indicators.atr import wilder_atr
from project_edge.indicators.ema import ema

SIGNAL_COLUMNS = ["instrument_id", "symbol", "trade_date", "open", "high", "low", "close", "volume",
                  "traded_value", "factor_k", "ema", "ema_lag", "atr", "prior_high", "median_tv", "trend",
                  "breakout", "fresh", "strength", "signal", "segment"]


def segments(trade_dates: list[date], session_index: dict[date, int]) -> np.ndarray:
    """Segment id per bar; a new segment starts whenever a market session was skipped."""
    pos = np.array([session_index[d] for d in trade_dates])
    breaks = np.concatenate([[0], (np.diff(pos) != 1).astype(int)])
    return np.cumsum(breaks)


def _segment_indicators(adj: pd.DataFrame, cfg: StrategyConfig) -> pd.DataFrame:
    c, h, lo = adj.close.to_numpy(float), adj.high.to_numpy(float), adj.low.to_numpy(float)
    e = ema(c, cfg.ema_period)
    out = pd.DataFrame(index=adj.index)
    out["ema_adj"] = e
    out["ema_lag_adj"] = pd.Series(e, index=adj.index).shift(cfg.ema_slope_lookback)
    out["atr_adj"] = wilder_atr(h, lo, c, cfg.atr_period)
    out["prior_high_adj"] = adj.close.shift(1).rolling(cfg.breakout_lookback, min_periods=cfg.breakout_lookback).max()
    out["median_tv"] = adj.traded_value.rolling(cfg.liquidity_lookback, min_periods=cfg.liquidity_lookback).median()
    return out


def compute_signals(bars: pd.DataFrame, events: list[tuple[date, float]], sessions: list[date],
                    cfg: StrategyConfig) -> pd.DataFrame:
    """Signals for one instrument. `bars` sorted by trade_date; `events` = accepted (effective_date, factor)."""
    bars = bars.sort_values("trade_date").reset_index(drop=True)
    if bars.empty:
        return pd.DataFrame(columns=SIGNAL_COLUMNS)
    session_index = {d: i for i, d in enumerate(sessions)}
    k = cumulative_factor(pd.DatetimeIndex(pd.to_datetime(bars.trade_date)), events).to_numpy()
    adj = bars[["open", "high", "low", "close"]].mul(k, axis=0)
    adj["traded_value"] = bars.traded_value
    seg = segments(list(bars.trade_date), session_index)
    ind = pd.concat([_segment_indicators(adj[seg == s], cfg) for s in np.unique(seg)]).sort_index()

    out = bars[["instrument_id", "symbol", "trade_date", "open", "high", "low", "close", "volume",
                "traded_value"]].copy()
    out["factor_k"] = k
    out["ema"] = ind.ema_adj / k
    out["ema_lag"] = ind.ema_lag_adj / k
    out["atr"] = ind.atr_adj / k
    out["prior_high"] = ind.prior_high_adj / k
    out["median_tv"] = ind.median_tv
    ready = out[["ema", "ema_lag", "atr", "prior_high", "median_tv"]].notna().all(axis=1)
    out["trend"] = ready & (out.close > out.ema) & (ind.ema_adj > ind.ema_lag_adj)
    breakout = (adj.close > ind.prior_high_adj) & ind.prior_high_adj.notna()
    prev_known = pd.Series(seg).eq(pd.Series(seg).shift(1)) & ind.prior_high_adj.shift(1).notna()
    out["breakout"] = breakout
    out["fresh"] = breakout & prev_known & ~breakout.shift(1, fill_value=False)
    out["strength"] = (out.close - out.prior_high) / out.atr
    out["signal"] = ready & out.trend & out.fresh & (out.median_tv >= cfg.min_median_traded_value)
    out["segment"] = seg
    return out[SIGNAL_COLUMNS]


def regime_series(index_price: pd.DataFrame, cfg: StrategyConfig) -> pd.Series:
    """EDGE-001B: index close above its EMA200 and EMA200 above its value 20 sessions earlier. Index by date."""
    if index_price is None or index_price.empty:
        return pd.Series(dtype=bool)
    ip = index_price.sort_values("date").reset_index(drop=True)
    e = pd.Series(ema(ip.close.to_numpy(float), cfg.ema_period))
    ok = (ip.close > e) & (e > e.shift(cfg.ema_slope_lookback)) & e.shift(cfg.ema_slope_lookback).notna()
    return pd.Series(ok.to_numpy(), index=list(ip.date))

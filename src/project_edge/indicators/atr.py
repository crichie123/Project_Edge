"""True range and Wilder ATR (spec §4.2)."""

from __future__ import annotations

import numpy as np


def true_range(high: np.ndarray, low: np.ndarray, close: np.ndarray) -> np.ndarray:
    """TR needs the previous close, so the first bar of a segment has no TR (NaN)."""
    tr = np.full(len(close), np.nan)
    if len(close) > 1:
        pc = close[:-1]
        tr[1:] = np.maximum.reduce([high[1:] - low[1:], np.abs(high[1:] - pc), np.abs(low[1:] - pc)])
    return tr


def wilder_atr(high: np.ndarray, low: np.ndarray, close: np.ndarray, period: int) -> np.ndarray:
    """ATR over one contiguous segment, seeded with the mean of the first `period` true ranges."""
    tr = true_range(high, low, close)
    out = np.full(len(close), np.nan)
    if len(close) < period + 1:
        return out
    prev = float(np.mean(tr[1:period + 1]))
    out[period] = prev
    for i in range(period + 1, len(close)):
        prev = ((period - 1) * prev + tr[i]) / period
        out[i] = prev
    return out

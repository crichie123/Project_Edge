"""EMA seeded with the SMA of the first `period` valid values (spec §4.1)."""

from __future__ import annotations

import numpy as np


def ema(values: np.ndarray, period: int) -> np.ndarray:
    """EMA over one contiguous segment. NaN until `period` values exist; the seed is their simple mean."""
    out = np.full(len(values), np.nan)
    if len(values) < period:
        return out
    alpha = 2.0 / (period + 1)
    prev = float(np.mean(values[:period]))
    out[period - 1] = prev
    for i in range(period, len(values)):
        prev = alpha * values[i] + (1 - alpha) * prev
        out[i] = prev
    return out

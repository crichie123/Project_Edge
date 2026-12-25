"""Gap-aware stop fills and the Chandelier trailing stop (spec §5.3, §5.4, §8.1)."""

from __future__ import annotations


def stop_fill(open_: float, low: float, stop: float) -> tuple[float, str] | None:
    """Reference fill for a protective sell stop on a daily bar, or None if not triggered.

    Opened at/below the stop -> fill at the open (never at the better stop price).
    Otherwise the low touched the stop -> fill at the stop.
    """
    if open_ <= stop:
        return open_, "stop_gap"
    if low <= stop:
        return stop, "stop_intraday"
    return None


def next_stop(active: float, highest_close: float, atr: float, multiple: float, initial: float) -> float:
    """Stop for the NEXT session: never decreases and never falls below the initial stop."""
    candidate = highest_close - multiple * atr
    return max(active, candidate, initial)


def is_locked(open_: float, high: float, low: float, close: float) -> bool:
    """A single-price bar (high == low) is treated as locked at a price limit: no fill is assumed."""
    return high == low

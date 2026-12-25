"""Performance metrics (spec §10). Definitions are in docs/METHODOLOGY.md; every figure carries its sample size."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd


def _nan() -> float:
    return float("nan")


def daily_returns(nav: pd.Series) -> pd.Series:
    return nav.pct_change().dropna()


def cagr(nav: pd.Series, periods_per_year: int) -> float:
    n = len(nav) - 1
    if n <= 0 or nav.iloc[0] <= 0:
        return _nan()
    return (nav.iloc[-1] / nav.iloc[0]) ** (periods_per_year / n) - 1


def ann_vol(r: pd.Series, periods_per_year: int) -> float:
    return float(r.std(ddof=1) * math.sqrt(periods_per_year)) if len(r) > 1 else _nan()


def sharpe(r: pd.Series, rf_annual: float, periods_per_year: int) -> float:
    if len(r) < 2 or r.std(ddof=1) == 0:
        return _nan()
    ex = r - ((1 + rf_annual) ** (1 / periods_per_year) - 1)
    return float(ex.mean() / r.std(ddof=1) * math.sqrt(periods_per_year))


def sortino(r: pd.Series, rf_annual: float, periods_per_year: int) -> float:
    if len(r) < 2:
        return _nan()
    ex = r - ((1 + rf_annual) ** (1 / periods_per_year) - 1)
    downside = np.sqrt(np.mean(np.minimum(ex, 0) ** 2))
    return float(ex.mean() / downside * math.sqrt(periods_per_year)) if downside > 0 else _nan()


def drawdown(nav: pd.Series) -> pd.Series:
    return nav / nav.cummax() - 1


def max_drawdown_duration(nav: pd.Series) -> int:
    """Longest run of sessions spent below a previous peak."""
    under = (nav < nav.cummax()).to_numpy()
    best = cur = 0
    for u in under:
        cur = cur + 1 if u else 0
        best = max(best, cur)
    return best


def trade_stats(trades: pd.DataFrame) -> dict:
    if trades is None or trades.empty:
        return {"total_trades": 0}
    pnl = trades.net_pnl
    wins, losses = pnl[pnl > 0], pnl[pnl <= 0]
    avg_win = float(wins.mean()) if len(wins) else _nan()
    avg_loss = float(losses.mean()) if len(losses) else _nan()
    return {
        "total_trades": int(len(trades)),
        "win_rate": float(len(wins) / len(trades)),
        "avg_win": avg_win,
        "avg_loss": avg_loss,
        "win_loss_ratio": abs(avg_win / avg_loss) if len(wins) and len(losses) and avg_loss != 0 else _nan(),
        "profit_factor": float(wins.sum() / -losses.sum()) if len(losses) and losses.sum() < 0 else _nan(),
        "expectancy": float(pnl.mean()),
        "avg_holding_sessions": float(trades.sessions_held.mean()),
        "median_holding_sessions": float(trades.sessions_held.median()),
    }


def summary(daily: pd.DataFrame, trades: pd.DataFrame, costs: pd.DataFrame, rf: float, ppy: int) -> dict:
    nav = daily.set_index("date").nav
    r = daily_returns(nav)
    dd = drawdown(nav)
    c = cagr(nav, ppy)
    mdd = float(dd.min()) if len(dd) else _nan()
    total_costs = float(costs.total.sum()) if costs is not None and len(costs) else 0.0
    total_slip = float(costs.slippage.sum()) if costs is not None and len(costs) else 0.0
    traded = float(costs.value.sum()) if costs is not None and len(costs) else 0.0
    years = (len(nav) - 1) / ppy if len(nav) > 1 else _nan()
    out = {
        "sessions": int(len(nav)),
        "years": years,
        "start_nav": float(nav.iloc[0]) if len(nav) else _nan(),
        "end_nav": float(nav.iloc[-1]) if len(nav) else _nan(),
        "net_return": float(nav.iloc[-1] / nav.iloc[0] - 1) if len(nav) else _nan(),
        "gross_return_before_costs": float((nav.iloc[-1] + total_costs + total_slip) / nav.iloc[0] - 1)
        if len(nav) else _nan(),
        "cagr": c,
        "ann_vol": ann_vol(r, ppy),
        "sharpe": sharpe(r, rf, ppy),
        "sortino": sortino(r, rf, ppy),
        "max_drawdown": mdd,
        "max_drawdown_duration_sessions": max_drawdown_duration(nav),
        "calmar": c / abs(mdd) if mdd and mdd < 0 else _nan(),
        "avg_exposure": float(daily.exposure.mean()),
        "avg_cash_pct": float((daily.cash / daily.nav).mean()),
        "turnover_annual": traded / float(nav.mean()) / years if years and years > 0 else _nan(),
        "total_costs": total_costs,
        "total_slippage": total_slip,
        "risk_free_rate": rf,
    }
    out.update(trade_stats(trades))
    return out


def period_returns(daily: pd.DataFrame, freq: str) -> pd.DataFrame:
    """freq 'ME' (month) or 'YE' (year): compounded NAV return per period."""
    nav = daily.set_index(pd.to_datetime(daily.date)).nav
    end = nav.resample(freq).last()
    start = pd.concat([pd.Series([nav.iloc[0]], index=[nav.index[0]]), end.iloc[:-1]]).to_numpy()
    return pd.DataFrame({"period_end": end.index.date, "return": end.to_numpy() / start - 1})

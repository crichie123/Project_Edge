"""Assemble engine inputs (signals by date, actions, universe, sectors, regime) from a Dataset."""

from __future__ import annotations

from collections import defaultdict
from datetime import date

import pandas as pd

from project_edge.config.validation import ExperimentConfig
from project_edge.data.calendar import sessions_from_data
from project_edge.data.dataset import Dataset
from project_edge.data.membership import members_on
from project_edge.engine.backtester import MarketData
from project_edge.strategies.trend_breakout import compute_signals, regime_series


class MissingDataError(Exception):
    pass


def price_events(actions: pd.DataFrame) -> dict[str, list[tuple[date, float]]]:
    acc = actions[(actions.status == "accepted") & actions.kind.isin(["split_bonus", "demerger"])]
    out: dict[str, list[tuple[date, float]]] = defaultdict(list)
    for r in acc.itertuples():
        out[r.instrument_id].append((r.effective_date, float(r.factor)))
    return out


def build_market_data(ds: Dataset, cfg: ExperimentConfig) -> tuple[MarketData, pd.DataFrame]:
    """Returns (MarketData, all signal rows). Requires point-in-time membership (spec §1.1: no substitutes)."""
    if ds.membership is None:
        raise MissingDataError("no point-in-time membership imported (nse_indices_membership); "
                               "the universe cannot be formed. See docs/DATA_ACQUISITION.md")
    sessions = sessions_from_data(ds.bars.trade_date, ds.index_price.date if len(ds.index_price) else [])
    events = price_events(ds.actions)
    frames = [compute_signals(g, events.get(iid, []), sessions, cfg.strategy)
              for iid, g in ds.bars.groupby("instrument_id")]
    sig = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    by_date: dict[date, dict[str, dict]] = defaultdict(dict)
    for r in sig.to_dict("records"):
        by_date[r["trade_date"]][r["instrument_id"]] = r

    act: dict[date, list[dict]] = defaultdict(list)
    usable = ds.actions[((ds.actions.status == "accepted") & ds.actions.kind.isin(["split_bonus", "demerger"]))
                        | ((ds.actions.kind == "dividend") & ds.actions.dividend.notna()
                           & (ds.actions.status != "skipped"))]
    for r in usable.to_dict("records"):
        act[r["effective_date"]].append(r)

    m, index_name = ds.membership, cfg.universe_index
    cache: dict[date, set[str]] = {}

    def universe(d: date) -> set[str]:
        if d not in cache:
            cache[d] = members_on(m, index_name, d)
        return cache[d]

    sector_map = dict(zip(ds.sectors["isin"], ds.sectors.sector, strict=True)) if ds.sectors is not None else {}
    regime = None
    if cfg.strategy.regime_filter:
        rs = regime_series(ds.index_price, cfg.strategy)
        regime = {d: bool(v) for d, v in rs.items()}
    return MarketData(sessions, dict(by_date), dict(act), universe, lambda iid: sector_map.get(iid), regime), sig

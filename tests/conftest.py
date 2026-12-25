"""Shared fixtures. No test touches the network."""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import pytest

from project_edge.config.loader import load_experiment, load_project, repo_root
from project_edge.engine.backtester import MarketData
from project_edge.execution.costs import CostModel

ROOT = repo_root()


def business_days(start: date, n: int) -> list[date]:
    out, d = [], start
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out


def with_overrides(cfg, **sections):
    """cfg copy with nested section updates, e.g. strategy={'max_holding_sessions': 3}."""
    upd = {k: getattr(cfg, k).model_copy(update=v) for k, v in sections.items()}
    return cfg.model_copy(update=upd)


@pytest.fixture
def exp_cfg():
    return load_experiment(ROOT, "EDGE-001A")


@pytest.fixture
def project_cfg():
    return load_project(ROOT)


@pytest.fixture
def cost_model():
    return CostModel.from_file(ROOT / "config" / "costs.yaml", "statutory_baseline", 1.0, 10.0)


def bar(iid, o, h, lo, c, atr=2.0, signal=False, strength=1.0, median_tv=1e9, symbol=None):
    return {"instrument_id": iid, "symbol": symbol or iid, "open": o, "high": h, "low": lo, "close": c,
            "atr": atr, "signal": signal, "strength": strength, "median_tv": median_tv}


def market(days: list[date], bars_by_day: list[dict], members=None, actions=None, regime=None) -> MarketData:
    """bars_by_day[i] = {iid: bar} for days[i]."""
    sig = {d: b for d, b in zip(days, bars_by_day, strict=True)}
    all_ids = {i for b in bars_by_day for i in b}
    mem = set(all_ids) if members is None else set(members)
    return MarketData(days, sig, actions or {}, lambda d: mem, lambda iid: None, regime)


def rpc_body(payload) -> bytes:
    """A JSON-RPC response shaped like the NSE MCP (payload JSON inside result.content[0].text)."""
    return json.dumps({"jsonrpc": "2.0", "id": 1,
                       "result": {"content": [{"type": "text", "text": json.dumps(payload)}]}}).encode()


def write_raw(root: Path, tool: str, name: str, payload) -> Path:
    p = root / "data" / "raw" / "nse_mcp" / tool / f"{name}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(rpc_body(payload))
    return p

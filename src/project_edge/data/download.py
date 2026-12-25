"""Acquisition from the NSE MCP: stock history chunks, corporate actions, index history (spec v1.1 §3.0.3)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from project_edge.data.sources.nse_mcp import McpClient


@dataclass
class AcquireReport:
    symbols_done: list[str] = field(default_factory=list)
    symbols_empty: list[str] = field(default_factory=list)      # no history (renamed/delisted/unknown)
    actions_flagged: dict[str, str] = field(default_factory=dict)  # symbol -> error/warning text
    indices: dict[str, int] = field(default_factory=dict)        # index -> sessions
    network_calls: int = 0


def acquire_stock(client: McpClient, symbol: str, start: str, end: str, chunk_months: int) -> int:
    """Chain get_stock_history backwards from `end` until `start`; return rows received."""
    rows, end_d = 0, end
    while end_d >= start:
        r = client.call("get_stock_history", symbol=symbol, months=chunk_months, endDate=end_d)
        data = r.get("data") if isinstance(r, dict) else None
        if not data:
            break
        rows += len(data)
        nxt = r.get("next_end_date")
        if not nxt or nxt >= end_d:
            break
        end_d = nxt
    return rows


def acquire_actions(client: McpClient, symbol: str, start: str, end: str) -> str | None:
    r = client.call("get_corporate_actions", symbol=symbol, fromDate=start, toDate=end)
    if not isinstance(r, dict):
        return f"unexpected payload: {str(r)[:100]}"
    if r.get("error"):
        return f"error: {r['error']}"
    if r.get("warning"):
        return f"warning: {r['warning']}"
    return None


def acquire_index(client: McpClient, index_name: str, start: str, end: str, chunk_months: int) -> int:
    rows, end_d = 0, end
    while end_d >= start:
        r = client.call("get_index_history", indexName=index_name, months=chunk_months, endDate=end_d)
        data = r.get("data") if isinstance(r, dict) else None
        if not data:
            break
        rows += len(data)
        nxt = r.get("next_end_date")
        if not nxt or nxt >= end_d:
            break
        end_d = nxt
    return rows


def acquire(client: McpClient, symbols: list[str], index_names: list[str], start: str, end: str,
            stock_chunk_months: int, index_chunk_months: int,
            progress: Callable[[str], None] = print) -> AcquireReport:
    rep = AcquireReport()
    for name in index_names:
        rep.indices[name] = acquire_index(client, name, start, end, index_chunk_months)
        progress(f"index {name}: {rep.indices[name]} rows")
    for i, sym in enumerate(symbols, 1):
        n = acquire_stock(client, sym, start, end, stock_chunk_months)
        (rep.symbols_done if n else rep.symbols_empty).append(sym)
        flag = acquire_actions(client, sym, start, end)
        if flag:
            rep.actions_flagged[sym] = flag
        progress(f"[{i}/{len(symbols)}] {sym}: {n} rows{'; actions ' + flag if flag else ''}"
                 f" (network calls so far {client.network_calls})")
    rep.network_calls = client.network_calls
    return rep

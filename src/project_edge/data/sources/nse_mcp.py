"""Client for NSE's official MCP server (JSON-RPC over HTTPS), spec v1.1 §3.0.

- Sequential, throttled calls; backoff on failure; stops after repeated failures (never works around blocks).
- Every response body is stored verbatim, once, under data/raw/nse_mcp/<tool>/<key>.json, with a manifest
  entry. A rerun reads the stored body instead of calling the server again (resumable acquisition).
- Read-only tools only; force_gc and the live CM-market server are refused.
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from project_edge.data.manifest import Manifest, sha256_bytes

FORBIDDEN_TOOLS = frozenset({"force_gc"})
HISTORICAL_SERVER_PATH = "/bhavcopy/cm/mcp"

Transport = Callable[[str, bytes, dict, float], tuple[int, bytes]]


class McpError(Exception):
    """The server answered, but with a JSON-RPC or tool error."""


class McpBlocked(Exception):
    """Repeated HTTP/network failures; the run must stop."""


def urllib_transport(url: str, body: bytes, headers: dict, timeout: float) -> tuple[int, bytes]:
    req = urllib.request.Request(url, body, headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read() or b""


def parse_body(body: bytes):
    """Decode a JSON-RPC response (plain JSON or SSE `data:` lines) and return the tool's payload."""
    text = body.decode("utf-8")
    if not text.lstrip().startswith("{"):
        text = "".join(line[5:].strip() for line in text.splitlines() if line.startswith("data:"))
    msg = json.loads(text)
    if "error" in msg:
        raise McpError(f"JSON-RPC error: {msg['error']}")
    result = msg.get("result", {})
    if "tools" in result:  # tools/list
        return result
    content = result.get("content") or []
    payload_text = content[0].get("text", "") if content else ""
    if result.get("isError"):
        raise McpError(f"tool error: {payload_text[:300]}")
    try:
        return json.loads(payload_text)
    except json.JSONDecodeError:
        return payload_text


def raw_key(args: dict) -> str:
    if not args:
        return "_"
    key = "__".join(f"{k}={args[k]}" for k in sorted(args))
    return re.sub(r"[^A-Za-z0-9=_.-]+", "_", key)


@dataclass
class McpClient:
    url: str
    raw_dir: Path
    manifest: Manifest
    min_interval: float = 1.5
    backoff: tuple[float, ...] = (30, 60, 120, 240)
    timeout: float = 60
    user_agent: str = "project-edge/0.1"
    transport: Transport = urllib_transport
    sleep: Callable[[float], None] = time.sleep
    clock: Callable[[], float] = time.monotonic
    network_calls: int = field(default=0, init=False)
    _last_call: float | None = field(default=None, init=False)

    def __post_init__(self) -> None:
        if not self.url.rstrip("/").endswith(HISTORICAL_SERVER_PATH):
            raise ValueError(f"only the historical bhavcopy server is allowed for backtest data, got {self.url}")

    def list_tools(self) -> dict:
        return self._request("tools/list", {}, self.raw_dir / "_tools_list" / f"{time.strftime('%Y-%m-%d')}.json")

    def call(self, tool: str, **args):
        if tool in FORBIDDEN_TOOLS:
            raise ValueError(f"tool {tool} is forbidden (not read-only)")
        path = self.raw_dir / tool / f"{raw_key(args)}.json"
        return self._request("tools/call", {"name": tool, "arguments": args}, path)

    def call_fresh(self, tool: str, path_suffix: str, **args):
        """Call a tool whose answer changes over time (e.g. get_cache_status); stored under a dated key."""
        if tool in FORBIDDEN_TOOLS:
            raise ValueError(f"tool {tool} is forbidden (not read-only)")
        path = self.raw_dir / tool / f"{raw_key(args)}__{path_suffix}.json"
        return self._request("tools/call", {"name": tool, "arguments": args}, path)

    def _throttle(self) -> None:
        if self._last_call is not None:
            wait = self.min_interval - (self.clock() - self._last_call)
            if wait > 0:
                self.sleep(wait)
        self._last_call = self.clock()

    def _request(self, method: str, params: dict, path: Path):
        if path.exists():
            return parse_body(path.read_bytes())
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream",
                   "User-Agent": self.user_agent}
        failures = 0
        while True:
            self._throttle()
            self.network_calls += 1
            try:
                status, data = self.transport(self.url, body, headers, self.timeout)
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                status, data = None, str(e).encode()
            if status == 200:
                break
            if failures >= len(self.backoff):
                raise McpBlocked(f"{method} {params.get('name', '')}: {failures + 1} consecutive failures, "
                                 f"last status {status}. Stopping; retry later.")
            self.sleep(self.backoff[failures])
            failures += 1
        payload = parse_body(data)  # raises McpError before anything is stored
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, path)
        self.manifest.record(path, sha256=sha256_bytes(data), source_id="nse_mcp", source_url=self.url,
                             method=method, tool=params.get("name"), arguments=params.get("arguments"),
                             http_status=status, bytes=len(data))
        return payload

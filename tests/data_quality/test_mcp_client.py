import json

import pytest

from project_edge.data.manifest import Manifest
from project_edge.data.sources.nse_mcp import McpBlocked, McpClient, McpError, parse_body
from tests.conftest import rpc_body

URL = "https://mcp.nseindia.in/bhavcopy/cm/mcp"


class FakeTransport:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, url, body, headers, timeout):
        self.calls.append(json.loads(body))
        return self.responses.pop(0)


def client(tmp_path, transport, sleeps):
    clock = iter(range(0, 10_000, 10))
    return McpClient(URL, tmp_path / "raw", Manifest(tmp_path / "m.jsonl", tmp_path), transport=transport,
                     sleep=sleeps.append, clock=lambda: next(clock))


def test_parse_plain_and_sse():
    plain = rpc_body({"data": [1]})
    sse = b"event: message\ndata: " + plain + b"\n\n"
    assert parse_body(plain) == parse_body(sse) == {"data": [1]}


def test_parse_errors():
    with pytest.raises(McpError):
        parse_body(json.dumps({"jsonrpc": "2.0", "error": {"code": -1}}).encode())
    err = {"jsonrpc": "2.0", "result": {"isError": True, "content": [{"type": "text", "text": "bad symbol"}]}}
    with pytest.raises(McpError):
        parse_body(json.dumps(err).encode())


def test_call_caches_and_resumes_without_network(tmp_path):
    sleeps = []
    t = FakeTransport([(200, rpc_body({"data": ["x"]}))])
    c = client(tmp_path, t, sleeps)
    assert c.call("get_stock_history", symbol="TCS") == {"data": ["x"]}
    assert c.network_calls == 1 and len(c.manifest.entries()) == 1
    c2 = client(tmp_path, FakeTransport([]), sleeps)   # a fresh client reads the stored body
    assert c2.call("get_stock_history", symbol="TCS") == {"data": ["x"]}
    assert c2.network_calls == 0


def test_backoff_then_success(tmp_path):
    sleeps = []
    t = FakeTransport([(403, b""), (503, b""), (200, rpc_body({"ok": 1}))])
    assert client(tmp_path, t, sleeps).call("x", a=1) == {"ok": 1}
    assert sleeps == [30, 60]


def test_blocked_after_backoff_exhausted(tmp_path):
    sleeps = []
    t = FakeTransport([(403, b"")] * 5)
    c = client(tmp_path, t, sleeps)
    with pytest.raises(McpBlocked):
        c.call("x", a=1)
    assert sleeps == [30, 60, 120, 240] and c.network_calls == 5
    assert not (tmp_path / "raw" / "x").exists()   # nothing stored on failure


def test_tool_error_not_stored(tmp_path):
    err = json.dumps({"jsonrpc": "2.0", "result": {"isError": True, "content": [{"text": "no"}]}}).encode()
    c = client(tmp_path, FakeTransport([(200, err)]), [])
    with pytest.raises(McpError):
        c.call("x", a=1)
    assert c.manifest.entries() == []


def test_throttle_enforces_min_interval(tmp_path):
    sleeps = []
    times = iter([0.0, 0.5, 1.5])  # first call stamps 0.0; second sees 0.5 elapsed -> waits 1.0
    c = McpClient(URL, tmp_path / "raw", Manifest(tmp_path / "m.jsonl", tmp_path),
                  transport=FakeTransport([(200, rpc_body(1)), (200, rpc_body(2))]),
                  sleep=sleeps.append, clock=lambda: next(times))
    c.call("x", a=1)
    c.call("x", a=2)
    assert sleeps == [pytest.approx(1.0)]


def test_force_gc_and_live_server_refused(tmp_path):
    c = client(tmp_path, FakeTransport([]), [])
    with pytest.raises(ValueError):
        c.call("force_gc")
    with pytest.raises(ValueError):
        McpClient("https://mcp.nseindia.in/cm/mcp", tmp_path, c.manifest)

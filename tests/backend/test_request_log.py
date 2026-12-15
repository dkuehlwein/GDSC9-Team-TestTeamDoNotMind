"""The per-request log line (ADR 0010) and the bodiless 304."""
import logging

import pytest

from backend.api.request_log import describe_mcp

MCP_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


@pytest.fixture
def reqlog(caplog):
    caplog.set_level(logging.INFO, logger="backend.request")
    return caplog


def _lines(caplog):
    return [r.getMessage() for r in caplog.records if r.name == "backend.request"]


def test_rest_line_has_ua_status_query(client, reqlog):
    client.get("/api/datasets?x=1", headers={"User-Agent": "eval-agent/1.0"})
    line = _lines(reqlog)[-1]
    assert line.startswith("req GET /api/datasets?x=1 200 ")
    assert 'ua="eval-agent/1.0"' in line


def test_health_not_logged(client, reqlog):
    client.get("/health")
    assert not any("/health" in m for m in _lines(reqlog))


def test_mcp_tool_call_logged_and_still_works(client, reqlog):
    r = client.post("/mcp", headers=MCP_HEADERS, json={
        "jsonrpc": "2.0", "id": 1, "method": "tools/call",
        "params": {"name": "get_indicators", "arguments": {"place_ids": ["country:BBB"]}}})
    assert r.status_code == 200 and "result" in r.json()  # body was replayed intact
    line = _lines(reqlog)[-1]
    assert "mcp=tools/call tool=get_indicators" in line
    assert 'args={"place_ids":["country:BBB"]}' in line


def test_describe_mcp_variants():
    assert describe_mcp(b"not json").startswith("mcp=unparsed")
    init = b'{"method":"initialize","params":{"protocolVersion":"2025-06-18","clientInfo":{"name":"x","version":"2"}}}'
    assert describe_mcp(init) == "mcp=initialize client=x/2 proto=2025-06-18"
    up = b'{"method":"tools/call","params":{"name":"upload_geojson","arguments":{"geojson":"{}"}}}'
    assert "args=" not in describe_mcp(up) and "args_bytes=" in describe_mcp(up)
    batch = b'[{"method":"tools/list"},{"method":"tools/call","params":{"name":"get_gaps","arguments":{}}}]'
    assert describe_mcp(batch) == "mcp=tools/list | mcp=tools/call tool=get_gaps args={}"
    long = b'{"method":"tools/call","params":{"name":"t","arguments":{"q":"' + b"a" * 1000 + b'"}}}'
    assert describe_mcp(long).endswith("...")


def test_304_has_no_body(client):
    etag = client.get("/api/datasets").headers["etag"]
    r = client.get("/api/datasets", headers={"If-None-Match": etag})
    assert r.status_code == 304
    assert r.content == b""

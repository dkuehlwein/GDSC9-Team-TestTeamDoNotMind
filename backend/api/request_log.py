"""One log line per request, so we can see what the organizers' evaluation agent asks for.

uvicorn's access line has no user agent, no timing, and shows every MCP call as
`POST /mcp/`. This line adds those, plus the JSON-RPC method, tool name and (shortened)
arguments of MCP calls. `/health` (the ALB check) is skipped. Chat message content is
never logged: /api/chat bodies are not read here.

    req POST /mcp/ 200 412ms ip=1.2.3.4 ua="python-httpx/0.28" mcp=tools/call tool=get_gaps args={"place_ids":["country:FRA"]}

Log lines go to stderr (in our deployment, CloudWatch Logs).
"""
from __future__ import annotations

import json
import logging
import sys
import time

log = logging.getLogger("backend.request")

MAX_PEEK = 64 * 1024   # only parse MCP bodies up to this size (uploads are larger)
MAX_ARGS = 400         # chars of tool arguments kept per line
MAX_UA = 200
_SKIP_ARGS = {"upload_geojson"}  # user data; log its size only


def setup_logging() -> None:
    """Make the `backend.*` INFO lines reach stderr. Without a handler Python only prints
    WARNING and up, so the chat's `chat ok` lines were never in CloudWatch."""
    root = logging.getLogger("backend")
    if not any(getattr(h, "_gdsc", False) for h in root.handlers):
        h = logging.StreamHandler(sys.stderr)
        h.setFormatter(logging.Formatter("%(levelname)s: %(name)s %(message)s"))
        h._gdsc = True  # type: ignore[attr-defined]
        root.addHandler(h)
    root.setLevel(logging.INFO)  # still propagates; the root logger has no handler in uvicorn


def _short(s: str, n: int) -> str:
    return s if len(s) <= n else s[:n] + "..."


def describe_mcp(body: bytes) -> str:
    """`mcp=<method> tool=<name> args=<json>` for each JSON-RPC message in the body."""
    try:
        msg = json.loads(body)
    except ValueError:
        return f"mcp=unparsed bytes={len(body)}"
    parts = []
    for m in msg if isinstance(msg, list) else [msg]:
        if not isinstance(m, dict):
            continue
        method = m.get("method", "?")
        p = m.get("params") if isinstance(m.get("params"), dict) else {}
        s = f"mcp={method}"
        if method == "tools/call":
            tool = p.get("name", "?")
            s += f" tool={tool}"
            args = p.get("arguments")
            if tool in _SKIP_ARGS:
                s += f" args_bytes={len(json.dumps(args))}"
            elif args is not None:
                s += " args=" + _short(json.dumps(args, separators=(",", ":"), ensure_ascii=False), MAX_ARGS)
        elif method == "initialize":
            ci = p.get("clientInfo") or {}
            s += f" client={ci.get('name', '?')}/{ci.get('version', '?')} proto={p.get('protocolVersion', '?')}"
        parts.append(s)
    return " | ".join(parts) or f"mcp=empty bytes={len(body)}"


class RequestLogMiddleware:
    """Pure ASGI. Buffers small POST /mcp bodies to read the tool call, then replays them."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("path", "").startswith("/health"):
            await self.app(scope, receive, send)
            return
        t0 = time.monotonic()
        method = scope.get("method", "GET")
        path = scope.get("path", "")
        headers = {k.lower(): v for k, v in scope.get("headers", ())}
        extra = ""

        if method == "POST" and path.rstrip("/") == "/mcp":
            buffered, size, more = [], 0, True
            while more and size <= MAX_PEEK:
                msg = await receive()
                buffered.append(msg)
                if msg["type"] != "http.request":
                    break
                size += len(msg.get("body", b""))
                more = msg.get("more_body", False)
            if not more and all(m["type"] == "http.request" for m in buffered):
                extra = " " + describe_mcp(b"".join(m.get("body", b"") for m in buffered))
            else:
                extra = f" mcp=large bytes>{MAX_PEEK}"
            pending = list(buffered)

            async def replay():
                return pending.pop(0) if pending else await receive()
            inner_receive = replay
        else:
            inner_receive = receive

        status = [0]

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                status[0] = message["status"]
            await send(message)

        try:
            await self.app(scope, inner_receive, send_wrapper)
        finally:
            qs = scope.get("query_string", b"").decode("latin-1")
            ua = (headers.get(b"user-agent") or b"-").decode("latin-1")
            ref = headers.get(b"referer")
            client = (scope.get("client") or ("-",))[0]
            log.info('req %s %s %d %dms ip=%s ua="%s"%s%s', method, path + (f"?{qs}" if qs else ""),
                     status[0], (time.monotonic() - t0) * 1000, client, _short(ua, MAX_UA),
                     f' ref="{_short(ref.decode("latin-1"), 200)}"' if ref else "", extra)

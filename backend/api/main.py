"""GDSC 2026 ocean protection gap tool: one FastAPI app serving the contract API
(docs/wiki/contracts.md), the starter compat endpoints, MCP at /mcp, release tiles and
STAC, agent registration under /board, the evidence record under /evidence, and the UI at /.

Run:  uvicorn backend.api.main:app --port 8080     (RELEASE_DIR=<release dir> to override)
"""
from __future__ import annotations

import asyncio
import inspect
import logging
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse

from backend.api import chat, chat_cache
from backend.api.errors import error_response, install_error_handlers
from backend.api.llms import build_llms_txt
from backend.api.mcp_server import build_mcp_app
from backend.api.request_log import RequestLogMiddleware, setup_logging
from backend.api.routes import api, countries, health, quality, regions, report, stats, upload, v2
from backend.api.static import mount_frontend
from backend.api.static import router as static_router
from ocean_core import catalog, get_release, manifest_release_id
from ocean_core.uploads import MAX_BYTES

log = logging.getLogger("backend")
setup_logging()
mcp_app = build_mcp_app()
UPLOAD_BODY_LIMIT = MAX_BYTES + 256 * 1024  # file cap + multipart overhead


def _warm() -> None:
    """Load the release and precompute the compat answers off the event loop, so the
    harness's first /countries or /stats/summary call is a dict lookup."""
    try:
        rel = get_release()
        catalog.compat_stats_summary(rel)
        catalog.compat_quality_report(rel)
        health.STATE["generated_at"] = catalog.generated_at(rel)
    except Exception as e:  # noqa: BLE001 - the routes report it per request
        log.warning("release not loaded: %s", e)


@asynccontextmanager
async def lifespan(app: FastAPI):
    health.STATE["release"] = manifest_release_id()
    # A custom lifespan disables on_event handlers, so run the board's startup hook here.
    for h in list(app.router.on_startup):
        r = h()
        if inspect.isawaitable(r):
            await r
    threading.Thread(target=_warm, name="release-warm", daemon=True).start()
    warm_chat = asyncio.create_task(chat_cache.warm()) if chat_cache.warm_enabled() else None
    async with mcp_app.lifespan(app):
        yield
    if warm_chat is not None:
        warm_chat.cancel()
    for h in list(app.router.on_shutdown):
        r = h()
        if inspect.isawaitable(r):
            await r


import os
from urllib.parse import urlencode

from fastapi.responses import RedirectResponse, Response

API_CACHE = b"public, max-age=300"


def _code_version() -> str:
    """Short hash of the server code, part of the /api ETag: a deploy that changes answers
    without a new release must not be answered 304 from a cache (browser or CloudFront)."""
    import hashlib
    from pathlib import Path
    h = hashlib.sha1()
    root = Path(__file__).resolve().parents[2]
    for d in ("backend", "ocean_core"):
        for f in sorted((root / d).rglob("*.py")):
            h.update(f.relative_to(root).as_posix().encode())
            h.update(f.read_bytes())
    return h.hexdigest()[:10]


CODE_VERSION = _code_version()
# UI pages that a non-edge HTTP request should be bounced to HTTPS on (contract item 6).
_UI_PAGES = ("/", "/index.html", "/map", "/plan", "/research", "/data", "/play", "/v1", "/v1/", "/v2", "/v2/")
_NO_REDIRECT_PREFIXES = ("/api", "/mcp", "/board", "/evidence", "/health", "/tiles", "/stac", "/llms.txt", "/.well-known")


def _public_base_env() -> str:
    return (os.environ.get("PUBLIC_BASE_URL") or "").rstrip("/")


class EdgeMiddleware:
    """Pure ASGI edge concerns:
    - '/mcp' POST -> '/mcp/' (no redirect for MCP clients); GET/HEAD/DELETE /mcp -> JSON 405;
    - an early 413 for oversized upload bodies before multipart parsing spools them;
    - 301 HTTP->HTTPS for UI page GET/HEAD requests that did NOT come through CloudFront
      (no X-Forwarded-Proto-Edge header);
    - Cache-Control + ETag (release id) on GET /api responses (not /api/upload)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "")
        method = scope.get("method", "GET")
        headers = {k.lower(): v for k, v in scope.get("headers", ())}

        if path in ("/mcp", "/mcp/"):
            if method == "POST":
                scope = dict(scope, path="/mcp/", raw_path=b"/mcp/")
            elif method in ("GET", "HEAD", "DELETE"):
                resp = error_response(405, "method_not_allowed",
                                      "The MCP endpoint only accepts POST (JSON-RPC 2.0).",
                                      "POST a JSON-RPC message to /mcp, e.g. method 'tools/list'. See /llms.txt.")
                resp.headers["Allow"] = "POST"
                await resp(scope, receive, send)
                return

        if path == "/api/upload" and method == "POST":
            cl = headers.get(b"content-length")
            if cl and cl.isdigit() and int(cl) > UPLOAD_BODY_LIMIT:
                resp = error_response(413, "upload_too_large",
                                      f"Request body is {int(cl):,} bytes; uploads are limited to {MAX_BYTES // (1024 * 1024)} MB.",
                                      "Simplify geometries or split the file.")
                await resp(scope, receive, send)
                return

        # HTTP -> HTTPS for UI pages not served through the CDN edge.
        if method in ("GET", "HEAD") and path in _UI_PAGES and b"x-forwarded-proto-edge" not in headers:
            accept = (headers.get(b"accept") or b"").decode("latin-1")
            base = _public_base_env()
            if base and "text/html" in accept and not path.startswith(_NO_REDIRECT_PREFIXES):
                qs = scope.get("query_string", b"").decode("latin-1")
                target = base + path + (f"?{qs}" if qs else "")
                await RedirectResponse(target, status_code=301)(scope, receive, send)
                return

        # Add caching headers to GET /api responses (dynamic uploads excluded).
        add_cache = (method == "GET" and path.startswith("/api")
                     and not path.startswith(("/api/upload", "/api/chat")) and path != "/api/openapi.json")
        etag = b'"' + (manifest_release_id() or "unknown").encode() + b"." + CODE_VERSION.encode() + b'"'
        if add_cache and headers.get(b"if-none-match") == etag:
            # A 304 has no body: JSONResponse(None) sent "null" and uvicorn raised
            # "Response content longer than Content-Length" (41 times in the 11-19..29 logs).
            resp = Response(status_code=304, headers={"ETag": etag.decode(), "Cache-Control": API_CACHE.decode()})
            await resp(scope, receive, send)
            return

        async def send_wrapper(message):
            if add_cache and message["type"] == "http.response.start" and 200 <= message["status"] < 400:
                hdrs = message.setdefault("headers", [])
                names = {k.lower() for k, _ in hdrs}
                if b"cache-control" not in names:
                    hdrs.append((b"cache-control", API_CACHE))
                if b"etag" not in names:
                    hdrs.append((b"etag", etag))
            await send(message)

        await self.app(scope, receive, send_wrapper)


app = FastAPI(
    title="Ocean Protection Gaps",
    description=(
        "How much of the ocean is protected, how well, and which important areas are still gaps, "
        "for any mix of countries, EEZs, seas and regions.\n\n"
        "- Agent quick start and the id scheme: [/llms.txt](/llms.txt)\n"
        "- Web map UI: [/](/)\n"
        "- MCP server (streamable HTTP, POST JSON-RPC): `/mcp`\n\n"
        "Every number is computed from a versioned release (`release` in each answer). "
        'Errors are `{"error": {"code", "message", "hint"}}`.'),
    version="1.0.0",
    lifespan=lifespan,
    openapi_url="/api/openapi.json",
    docs_url="/api/docs",
    redoc_url=None,
)
install_error_handlers(app)


def _custom_openapi():
    if app.openapi_schema:
        return app.openapi_schema
    from fastapi.openapi.utils import get_openapi
    schema = get_openapi(title=app.title, version=app.version, description=app.description, routes=app.routes)
    base = os.environ.get("PUBLIC_BASE_URL")
    if base:
        schema["servers"] = [{"url": base.rstrip("/"), "description": "Public site (PUBLIC_BASE_URL)"}]
    app.openapi_schema = schema
    return schema


app.openapi = _custom_openapi
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET", "POST", "HEAD", "OPTIONS"],
                   allow_headers=["*"], expose_headers=["Content-Range", "Content-Length", "ETag"])
app.add_middleware(EdgeMiddleware)
# Outermost: sees every request, including the ones EdgeMiddleware answers itself.
app.add_middleware(RequestLogMiddleware)

app.include_router(health.router)
app.include_router(api.router)
app.include_router(countries.router)
app.include_router(stats.router)
app.include_router(quality.router)
app.include_router(regions.router)
app.include_router(upload.router)
app.include_router(report.router)
app.include_router(v2.router)
app.include_router(chat.router)
app.include_router(static_router)


_LLMS_CACHE: dict[str, str] = {}


@app.get("/llms.txt", include_in_schema=False)
async def llms_txt():
    if "text" not in _LLMS_CACHE:
        _LLMS_CACHE["text"] = build_llms_txt(app)
    return PlainTextResponse(_LLMS_CACHE["text"], media_type="text/markdown; charset=utf-8")


# Agent registration under /board (the identity /evidence uses; the message board is v1 only).
from backend.board import install as install_board  # noqa: E402

install_board(app)

# Shared conservation evidence record under /evidence (ADR 0015); identity from /board.
from backend.evidence import install as install_evidence  # noqa: E402

install_evidence(app)

app.mount("/mcp", mcp_app)
# Mounted last so it never shadows the API routes above.
mount_frontend(app)

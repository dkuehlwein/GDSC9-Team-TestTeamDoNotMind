"""Typed JSON errors: {"error": {"code", "message", "hint"}} for every failure.

On /api and /mcp this is the ONLY body (no duplicated top-level `detail`). The
starter-compatible endpoints (/countries, /stats, /quality/report, /regions) keep a
top-level `detail` too, because the starter clients and the challenge harness read it.
"""
from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from ocean_core.errors import OceanError

_CODES = {400: "bad_request", 404: "not_found", 405: "method_not_allowed", 413: "payload_too_large",
          422: "invalid_parameter", 429: "rate_limited", 503: "unavailable"}

# Paths whose clients still read the legacy top-level `detail` (starter compat + harness).
_LEGACY_DETAIL_PREFIXES = ("/countries", "/stats", "/quality", "/regions", "/health")


def _wants_detail(path: str | None) -> bool:
    return bool(path) and path.startswith(_LEGACY_DETAIL_PREFIXES)


def error_response(status: int, code: str, message: str, hint: str = "",
                   with_detail: bool = False) -> JSONResponse:
    body = {"error": {"code": code, "message": message, "hint": hint}}
    if with_detail:
        body["detail"] = message
    return JSONResponse(status_code=status, content=body)


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(OceanError)
    async def _ocean(request: Request, exc: OceanError):
        return error_response(exc.status, exc.code, exc.message, exc.hint,
                              with_detail=_wants_detail(request.url.path))

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException):
        msg = exc.detail if isinstance(exc.detail, str) else str(exc.detail)
        hint = "See /llms.txt or /api/docs for the API." if exc.status_code == 404 else ""
        resp = error_response(exc.status_code, _CODES.get(exc.status_code, f"http_{exc.status_code}"), msg, hint,
                              with_detail=_wants_detail(request.url.path))
        if exc.headers:
            resp.headers.update(exc.headers)
        return resp

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError):
        errs = exc.errors()
        parts = []
        for e in errs[:5]:
            loc = ".".join(str(x) for x in e.get("loc", ()) if x not in ("query", "body", "path"))
            parts.append(f"{loc}: {e.get('msg')}")
        return error_response(422, "invalid_parameter", "; ".join(parts) or "Invalid request",
                              "Check parameter names and types in /api/openapi.json.",
                              with_detail=_wants_detail(request.url.path))

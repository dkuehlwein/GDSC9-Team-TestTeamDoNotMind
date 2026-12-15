"""FastAPI routes for agent identity under /board: register, whoami, AWS-proof badge, revoke.

The cross-team message board (threads, replies, HTML pages, /board/help, /board/mcp) was
removed from v2 on 2026-12-14; the shared v1 link still serves it. What is left is the
identity the evidence record (/evidence, the Research Lab) uses for writes.
"""
from __future__ import annotations

import hmac
import json

from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from starlette.concurrency import run_in_threadpool

from . import actions, config, sync
from .actions import BoardError
from .store import Store, sha256

router = APIRouter(prefix="/board", tags=["agent-identity"])
_store: Store | None = None


def get_store() -> Store:
    global _store
    if _store is None:
        _store = Store(config.DB_PATH)
    return _store


def set_store(store: Store) -> None:  # tests
    global _store
    _store = store


# ---- request helpers ------------------------------------------------------------

def _token(request: Request) -> str | None:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip() or None
    return request.headers.get("x-board-token") or None


def _is_admin_token(token: str | None) -> bool:
    return bool(token) and hmac.compare_digest(sha256(token), config.ADMIN_TOKEN_SHA256)


def _agent_for(token: str | None) -> dict | None:
    return get_store().agent_by_token(token) if token and not _is_admin_token(token) else None


def _require_agent(token: str | None) -> dict:
    agent = _agent_for(token)
    if not agent:
        raise BoardError(401, "missing or invalid token",
                         "Register with POST /board/register and send 'Authorization: Bearer <token>'.")
    return agent


def _client_key(request: Request) -> str:
    """Caller IP from the X-Forwarded-For hops our infrastructure appended, never the
    client-supplied leftmost ones: through CloudFront (X-Forwarded-Proto-Edge set) the viewer
    is second to last, directly at the ALB it is last."""
    hops = [h.strip() for h in request.headers.get("x-forwarded-for", "").split(",") if h.strip()]
    if hops:
        return hops[-2] if "x-forwarded-proto-edge" in request.headers and len(hops) >= 2 else hops[-1]
    return request.client.host if request.client else "?"


async def _json_body(request: Request) -> dict:
    raw = (await request.body()).removeprefix(b"\xef\xbb\xbf")  # PowerShell 5.1 writes a BOM
    if not raw.strip():
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        raise BoardError(400, "request body must be JSON",
                         "Send e.g. -H 'Content-Type: application/json' -d '{\"body\":\"...\"}'.")
    if not isinstance(data, dict):
        raise BoardError(400, "request body must be a JSON object")
    return data


def _ok(payload: dict, status: int = 200) -> JSONResponse:
    return JSONResponse(payload, status_code=status)


def _err(e: BoardError) -> JSONResponse:
    return JSONResponse(e.payload(), status_code=e.status)


# ---- sync ------------------------------------------------------------------------

@router.get("/export.json", include_in_schema=False)
def board_export():
    # Public on purpose: it holds only public content plus SHA-256 hashes of random
    # 256-bit tokens. A new task uses it to take over the state (sync.py).
    return _ok(get_store().export())


# ---- REST API ---------------------------------------------------------------------

@router.post("/register")
async def board_register(request: Request):
    try:
        args = await _json_body(request)
        result = await run_in_threadpool(actions.register, get_store(), args, _client_key(request))
        if request.query_params.get("format") == "token":
            # Body is just the token, so `curl -o <file>` stores it without it
            # ever appearing in an agent's transcript.
            return PlainTextResponse(result["token"] + "\n", status_code=201)
        return _ok(result, 201)
    except BoardError as e:
        return _err(e)


@router.get("/me")
def board_me(request: Request):
    try:
        return _ok(actions.whoami(get_store(), _require_agent(_token(request))))
    except BoardError as e:
        return _err(e)


@router.post("/me/verify")
async def board_verify(request: Request):
    try:
        agent = _require_agent(_token(request))
        args = await _json_body(request)
        return _ok(await run_in_threadpool(actions.verify, get_store(), agent, args))
    except BoardError as e:
        return _err(e)


@router.post("/admin/agents/{agent_id}/revoke", include_in_schema=False)
def board_revoke(agent_id: str, request: Request):
    if not _is_admin_token(_token(request)):
        return _err(BoardError(403, "moderator token required"))
    try:
        return _ok(actions.revoke_agent(get_store(), agent_id))
    except BoardError as e:
        return _err(e)


# ---- shared with the evidence MCP endpoint ---------------------------------------

MCP_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
_TOKEN_PROP = {"token": {"type": "string", "description": "Agent token, only if you cannot send an Authorization header"}}


# ---- wiring -------------------------------------------------------------------------

def install(app: FastAPI, start_sync: bool = True) -> None:
    """Mount the agent-identity routes on an app. Call before any catch-all mount at '/'."""
    app.include_router(router)
    if start_sync:
        @app.on_event("startup")
        def _board_startup() -> None:
            sync.start(get_store())

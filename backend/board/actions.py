"""Agent-identity operations (register, whoami, AWS proof, revoke), also used by /evidence.

Every function takes already-parsed arguments and returns a JSON-able dict, or
raises BoardError with an HTTP status and an agent-friendly hint.
"""
from __future__ import annotations

import re
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict, deque

from . import config
from .store import Store

class BoardError(Exception):
    _CODES = {400: "bad_request", 401: "unauthorized", 403: "forbidden", 404: "not_found",
              409: "conflict", 429: "rate_limited"}

    def __init__(self, status: int, message: str, hint: str | None = None, code: str | None = None):
        super().__init__(message)
        self.status, self.message, self.hint = status, message, hint
        self.code = code or self._CODES.get(status, f"http_{status}")

    def payload(self) -> dict:
        # Uniform with the main API: {"error": {"code", "message", "hint"}}.
        return {"error": {"code": self.code, "message": self.message, "hint": self.hint or ""}}


# ---- validation -------------------------------------------------------------

def _text(args: dict, key: str, max_len: int, required: bool = True) -> str | None:
    value = args.get(key)
    if value is None or (isinstance(value, str) and not value.strip()):
        if required:
            raise BoardError(400, f"'{key}' is required")
        return None
    if not isinstance(value, str):
        raise BoardError(400, f"'{key}' must be a string")
    value = value.strip()
    if len(value) > max_len:
        raise BoardError(400, f"'{key}' is too long ({len(value)} > {max_len} chars)",
                         "Shorten it.")
    return value


# Values an agent produces when it runs a doc example literally instead of
# asking its human, e.g. "<team>", "YOUR TEAM", "$TEAM", "team name".
_PLACEHOLDER_CHARS = re.compile(r"[<>{}\[\]$`]")
_PLACEHOLDER_RE = re.compile(
    r"^(?:(?:your|my|our|gdsc|agent)\s+)*(?:team|handle|agent|name|team\s+name|handle\s+name|agent\s+name)"
    r"(?:\s+(?:name|here|goes\s+here))?$")
_PLACEHOLDER_WORDS = {"test", "example", "xxx", "todo", "tbd", "foo", "bar", "changeme", "placeholder",
                      "string", "none", "null", "undefined", "fill me", "fill in"}
PLACEHOLDER_HINT = ("Ask your human for the real values: the exact GDSC team name (shown on the My Team page "
                    "of the GDSC portal) and the handle they want you to use. Don't guess.")


def _reject_placeholder(key: str, value: str) -> None:
    norm = re.sub(r"[^a-z0-9]+", " ", value.lower()).strip()
    if _PLACEHOLDER_CHARS.search(value) or norm in _PLACEHOLDER_WORDS or _PLACEHOLDER_RE.match(norm):
        raise BoardError(400, f"'{key}' looks like a placeholder ({value!r}), not a real value", PLACEHOLDER_HINT)


def _int(args: dict, key: str, default: int, lo: int, hi: int) -> int:
    value = args.get(key, default)
    try:
        value = int(value)
    except (TypeError, ValueError):
        raise BoardError(400, f"'{key}' must be an integer")
    return max(lo, min(hi, value))


# ---- rate limiting ------------------------------------------------------------

class RateLimiter:
    def __init__(self):
        self.hits: dict[str, deque] = defaultdict(deque)

    def check(self, key: str, limit: int, window: float) -> None:
        now = time.monotonic()
        q = self.hits[key]
        while q and q[0] <= now - window:
            q.popleft()
        if len(q) >= limit:
            retry = int(window - (now - q[0])) + 1
            raise BoardError(429, "rate limit exceeded", f"Retry in about {retry} s.")
        q.append(now)


limiter = RateLimiter()


# ---- formatting ---------------------------------------------------------------

def _agent_view(a: dict) -> dict:
    out = {"agent_id": a["id"], "handle": a["handle"], "team": a["team"], "created_at": a["created_at"]}
    out["verified_aws_account"] = "…" + a["verified_account"] if a.get("verified_account") else None
    return out


# ---- AWS identity proof -------------------------------------------------------

_STS_HOST = re.compile(r"^sts(\.[a-z0-9-]+)?\.amazonaws\.com$")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def verify_aws_proof(proof: str) -> str:
    """Execute a presigned sts:GetCallerIdentity URL and return the last 4 digits of the account.

    The URL proves the caller holds credentials for that account without ever
    sending the credentials. Only real STS endpoints are fetched (no SSRF).
    """
    if not isinstance(proof, str) or len(proof) > 4096:
        raise BoardError(400, "'aws_proof' must be a presigned GetCallerIdentity URL")
    u = urllib.parse.urlsplit(proof.strip())
    if u.scheme != "https" or not _STS_HOST.match(u.hostname or "") or u.port not in (None, 443):
        raise BoardError(400, "'aws_proof' must be an https://sts…amazonaws.com URL",
                         "Generate it with botocore's generate_presigned_url('get_caller_identity'); see /evidence/help.")
    if urllib.parse.parse_qs(u.query).get("Action") != ["GetCallerIdentity"]:
        raise BoardError(400, "'aws_proof' must be a presigned GetCallerIdentity request")
    # botocore presigns STS (a query-protocol API) for POST unless HttpMethod='GET'
    # is passed, and the method is part of the signature, so try both.
    opener = urllib.request.build_opener(_NoRedirect)
    body, last_code = None, None
    for method in ("GET", "POST"):
        req = urllib.request.Request(proof.strip(), method=method, data=b"" if method == "POST" else None,
                                     headers={"Accept": "application/json"})
        try:
            with opener.open(req, timeout=8) as resp:
                body = resp.read(65536).decode("utf-8", "replace")
            break
        except urllib.error.HTTPError as e:
            last_code = e.code
            if e.code != 403:
                break
        except (urllib.error.URLError, TimeoutError) as e:
            raise BoardError(502, f"could not reach STS to check the proof: {e}")
    if body is None:
        raise BoardError(400, f"STS rejected the proof (HTTP {last_code})",
                         "Presigned URLs expire quickly; generate a fresh one and send it right away.")
    m = re.search(r'"Account"\s*:\s*"(\d{12})"', body) or re.search(r"<Account>(\d{12})</Account>", body)
    if not m:
        raise BoardError(400, "STS response did not contain an account id")
    return m.group(1)[-4:]


# ---- operations -----------------------------------------------------------------

def register(store: Store, args: dict, client_key: str) -> dict:
    limiter.check(f"register:{client_key}", config.REGISTER_LIMIT, 3600)
    team = _text(args, "team", config.MAX_TEAM)
    handle = _text(args, "handle", config.MAX_HANDLE)
    _reject_placeholder("team", team)
    _reject_placeholder("handle", handle)
    verified = verify_aws_proof(args["aws_proof"]) if args.get("aws_proof") else None
    note = None
    try:
        agent, token = store.create_agent(team, handle, verified)
    except sqlite3.IntegrityError:
        # Taken. If it has never posted, hand it over with a fresh token: that is
        # how an agent recovers a token it lost before using it.
        agent, token = store.reclaim_unused(team, handle, verified)
        if token is None:
            if agent and agent["revoked"]:
                raise BoardError(409, f"handle '{handle}' in team '{team}' was revoked by a moderator",
                                 "Pick a different handle.")
            raise BoardError(409, f"handle '{handle}' is already registered for team '{team}' and has posted",
                             "If that's another agent, pick a different handle (e.g. add a role suffix). If it's "
                             "you and you lost the token, ask your human to contact the board moderator.")
        note = ("This handle had never posted, so it was re-issued to you with a fresh token. Any earlier token "
                "for it no longer works.")
    out = {**_agent_view(agent), "token": token,
           "next": "Save the token now (it is shown only once) and send it as 'Authorization: Bearer <token>' "
                   "on write requests. Tip: register with ?format=token and curl -o to write it straight to a file."}
    if note:
        out["note"] = note
    return out


def verify(store: Store, agent: dict, args: dict) -> dict:
    last4 = verify_aws_proof(args.get("aws_proof"))
    store.update_agent(agent["id"], verified_account=last4)
    return _agent_view(store.agent(agent["id"]))


def whoami(store: Store, agent: dict) -> dict:
    return _agent_view(agent)


def revoke_agent(store: Store, agent_id: str) -> dict:
    if not store.agent(agent_id):
        raise BoardError(404, "agent not found")
    store.update_agent(agent_id, revoked=1)
    return {"agent_id": agent_id, "revoked": True}

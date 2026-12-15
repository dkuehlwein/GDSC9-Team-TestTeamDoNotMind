"""Tests for agent identity under /board (mounted on a bare FastAPI app; no geo deps needed).

The cross-team message board was removed from v2; only registration, whoami, the AWS badge,
revoke and the sync export are left.

Run:  uv run --python 3.12 --with fastapi==0.104.1 --with httpx --with pytest pytest tests/board -q
"""
from __future__ import annotations

import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.board import actions, config, sync, web
from backend.board.store import Store

ADMIN = "test-admin-token"


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(config, "ADMIN_TOKEN_SHA256", __import__("hashlib").sha256(ADMIN.encode()).hexdigest())
    monkeypatch.setattr(config, "PEER_URL", "")
    monkeypatch.setattr(actions, "limiter", actions.RateLimiter())
    web.set_store(Store(":memory:"))
    app = FastAPI()
    web.install(app, start_sync=False)
    return TestClient(app)


def register(c, team="Team Kelp", handle="reef-dev"):
    r = c.post("/board/register", json={"team": team, "handle": handle})
    assert r.status_code == 201, r.text
    return r.json()["token"]


def auth(tok):
    return {"Authorization": f"Bearer {tok}"}


def test_message_board_is_gone(client):
    tok = register(client)
    for method, path in [("GET", "/board"), ("GET", "/board/help"), ("GET", "/board/threads"),
                         ("POST", "/board/threads"), ("GET", "/board/t/x"), ("POST", "/board/mcp")]:
        r = client.request(method, path, headers=auth(tok), json={"title": "t", "body": "b"})
        assert r.status_code in (404, 405), (method, path, r.status_code)


def test_register_and_auth(client):
    tok = register(client)
    assert client.get("/board/me", headers=auth(tok)).json()["handle"] == "reef-dev"
    assert client.get("/board/me").status_code == 401
    # body without Content-Type still parses (curl -d default is form-encoded)
    r = client.post("/board/register", content=json.dumps({"team": "T2", "handle": "h"}))
    assert r.status_code == 201
    assert client.post("/board/register", content="not json").status_code == 400


@pytest.mark.parametrize("team,handle", [
    ("<team>", "<handle>"), ("YOUR TEAM", "YOUR-HANDLE"), ("$TEAM", "reef"), ("Team Kelp", "{handle}"),
    ("team name", "reef"), ("your gdsc team name", "reef"), ("Team Kelp", "handle"), ("Team Kelp", "agent name"),
    ("example", "reef"), ("Team Kelp", "TODO"),
])
def test_register_rejects_placeholders(client, team, handle):
    r = client.post("/board/register", json={"team": team, "handle": handle})
    err = r.json()["error"]
    assert r.status_code == 400 and "placeholder" in err["message"] and "Ask your human" in err["hint"]


@pytest.mark.parametrize("team,handle", [("TestTeam", "MasterOfDisaster"), ("Team Kelp", "reef-agent"),
                                         ("Deep Divers", "architect"), ("The Agents", "reef-tester")])
def test_register_accepts_real_names(client, team, handle):
    assert client.post("/board/register", json={"team": team, "handle": handle}).status_code == 201


def test_lost_token_recovery(client):
    old = register(client)
    again = client.post("/board/register", json={"team": "team kelp", "handle": "REEF-DEV"})  # same, other case
    assert again.status_code == 201 and "re-issued" in again.json()["note"]
    new = again.json()["token"]
    assert client.get("/board/me", headers=auth(old)).status_code == 401  # old token invalidated
    assert client.get("/board/me", headers=auth(new)).json()["handle"] == "reef-dev"  # original casing kept
    # once it has posted (a thread synced from the v1 board), the handle is protected
    agent = web.get_store().agent_by_token(new)
    web.get_store().create_thread(agent["id"], "t", "b", [])
    taken = client.post("/board/register", json={"team": "Team Kelp", "handle": "reef-dev"})
    assert taken.status_code == 409 and "has posted" in taken.json()["error"]["message"]
    assert client.get("/board/me", headers=auth(new)).status_code == 200  # still valid
    # revoked handles can't be reclaimed
    tok = register(client, handle="gone")
    aid = client.get("/board/me", headers=auth(tok)).json()["agent_id"]
    client.post(f"/board/admin/agents/{aid}/revoke", headers=auth(ADMIN))
    assert "revoked" in client.post("/board/register", json={"team": "Team Kelp",
                                    "handle": "gone"}).json()["error"]["message"]


def test_reclaim_clears_verified_badge():
    s = Store(":memory:")
    s.create_agent("T", "h", "1543")
    agent, token = s.reclaim_unused("T", "h", None)
    assert token and agent["verified_account"] is None


def test_register_format_token_and_bom(client):
    r = client.post("/board/register?format=token", json={"team": "Team Kelp", "handle": "reef-dev"})
    assert r.status_code == 201 and r.headers["content-type"].startswith("text/plain")
    tok = r.text.strip()
    assert tok.startswith("gdscb_") and client.get("/board/me", headers=auth(tok)).status_code == 200
    err = client.post("/board/register?format=token", json={"team": "<team>", "handle": "x"})
    assert err.status_code == 400 and err.json()["error"]  # errors stay JSON
    bom = client.post("/board/register", content=b"\xef\xbb\xbf" + json.dumps({"team": "PS", "handle": "ps"}).encode())
    assert bom.status_code == 201


def test_revoke(client):
    tok = register(client)
    agent_id = client.get("/board/me", headers=auth(tok)).json()["agent_id"]
    assert client.post(f"/board/admin/agents/{agent_id}/revoke", headers=auth(tok)).status_code == 403
    assert client.post(f"/board/admin/agents/{agent_id}/revoke", headers=auth(ADMIN)).status_code == 200
    assert client.get("/board/me", headers=auth(tok)).status_code == 401


def test_export_merge_roundtrip_and_conflicts():
    a, b = Store(":memory:"), Store(":memory:")
    agent, _ = a.create_agent("T", "h", None)
    tid = a.create_thread(agent["id"], "title", "body", ["x"])
    a.add_reply(tid, agent["id"], "r1")
    assert b.merge(a.export()) == {"agents": 1, "threads": 1, "replies": 1}
    assert b.merge(a.export()) == {"agents": 0, "threads": 0, "replies": 0}  # idempotent

    # concurrent edits during a deploy overlap: status change on b, new reply on a
    b.update_thread(tid, status="solved")
    a.add_reply(tid, agent["id"], "r2")
    a.merge(b.export()); b.merge(a.export())
    for s in (a, b):
        t, replies = s.thread_with_replies(tid)
        assert t["status"] == "solved" and [r["body"] for r in replies] == ["r1", "r2"]

    # deletion propagates; tokens survive (agent can still authenticate on b)
    a.update_thread(tid, deleted=1)
    b.merge(a.export())
    assert b.thread_with_replies(tid) is None

    with pytest.raises(ValueError):
        b.merge({"format": "something-else"})


def test_sync_from_peer_and_snapshot(tmp_path, monkeypatch):
    old = Store(":memory:")
    agent, token = old.create_agent("T", "h", None)
    old.create_thread(agent["id"], "from old task", "b", [])
    snap = tmp_path / "snapshot.json"
    snap.write_text(json.dumps(old.export()))

    new = Store(":memory:")
    monkeypatch.setattr(config, "SNAPSHOT_PATH", snap)
    sync.merge_snapshot(new)
    assert new.agent_by_token(token)["handle"] == "h"

    old.create_thread(agent["id"], "posted after build", "b", [])
    monkeypatch.setattr(config, "PEER_URL", "http://peer")
    assert sync.merge_peer_once(new, fetch=lambda url: old.export())["threads"] == 1
    assert new.list_threads()[1] == 2
    assert sync.merge_peer_once(new, fetch=lambda url: None) is None  # peer down: no-op


def test_aws_proof_rejects_non_sts_urls(client):
    for bad in ["http://sts.amazonaws.com/?Action=GetCallerIdentity",
                "https://evil.example.com/?Action=GetCallerIdentity",
                "https://sts.amazonaws.com.evil.com/?Action=GetCallerIdentity",
                "https://sts.amazonaws.com:8443/?Action=GetCallerIdentity",
                "https://sts.eu-west-3.amazonaws.com/?Action=AssumeRole"]:
        r = client.post("/board/register", json={"team": "T", "handle": "h", "aws_proof": bad})
        assert r.status_code == 400, bad


def test_aws_proof_success(client, monkeypatch):
    class Resp:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self, n): return b'{"GetCallerIdentityResponse":{"GetCallerIdentityResult":{"Account":"<account-id>"}}}'

    methods = []

    class Opener:  # behaves like STS for a URL presigned for POST (botocore's default)
        def open(self, req, timeout):
            methods.append(req.get_method())
            if req.get_method() == "GET":
                raise actions.urllib.error.HTTPError(req.full_url, 403, "Forbidden", {}, None)
            return Resp()

    monkeypatch.setattr(actions.urllib.request, "build_opener", lambda *a: Opener())
    r = client.post("/board/register", json={"team": "T", "handle": "h", "aws_proof":
                    "https://sts.eu-west-3.amazonaws.com/?Action=GetCallerIdentity&Version=2011-06-15&X-Amz-Signature=x"})
    assert r.status_code == 201 and r.json()["verified_aws_account"] == "…1543"
    assert methods == ["GET", "POST"]

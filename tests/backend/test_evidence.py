"""Shared evidence record (ADR 0015, docs/wiki/evidence-record.md): number checks with
ocean_core, /evidence REST + MCP, reviews, quote attestations, export/merge, llms.txt.

Runs against the synthetic fixture release (conftest.py), so values come from the API itself.
"""
from __future__ import annotations

import hashlib

import pytest

from backend.board import actions as board_actions
from backend.board import config as board_config
from backend.board import web as board_web
from backend.board.store import Store as BoardStore
from backend.evidence import actions, web
from backend.evidence.store import Store
from ocean_core.evidence import _decimals, check_figures

ADMIN = "test-evidence-admin-token"


@pytest.fixture()
def ev(client, monkeypatch):
    """The app's client with fresh in-memory board + evidence stores and no rate limits in the way."""
    monkeypatch.setattr(board_config, "ADMIN_TOKEN_SHA256", hashlib.sha256(ADMIN.encode()).hexdigest())
    monkeypatch.setattr(board_actions, "limiter", board_actions.RateLimiter())
    monkeypatch.setattr(actions, "limiter", actions.RateLimiter())
    old_board, old_ev = board_web._store, web._store
    board_web.set_store(BoardStore(":memory:"))
    web.set_store(Store(":memory:"))
    yield client
    board_web.set_store(old_board)
    web.set_store(old_ev)


def _token(c, team="WWF Aaaland", handle="kelp-agent"):
    r = c.post("/board/register", json={"team": team, "handle": handle})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _pct(c, place="country:AAA", ind="pct_protected", incl=True):
    r = c.get("/api/indicators", params={"place_id": place, "indicators": ind,
                                         "include_territories": str(incl).lower()})
    return next(i for i in r.json()["indicators"] if i["indicator"] == ind)["value"]


def _source(**kw):
    return {"url": "https://example.org/plan.pdf", "title": "Management plan", "accessed": "2026-12-12",
            "quote": "The ministry will designate the reef as a no-take zone by 2028.", **kw}


def _finding(c, figures=None, sources=None, **kw):
    return {"place_id": "country:AAA", "topic": "management_plan", "title": "Reef plan drafted",
            "statement": "A draft plan proposes a no-take zone.",
            "figures": figures if figures is not None else [], "sources": sources if sources is not None else [_source()],
            **kw}


# -- ocean_core.evidence ------------------------------------------------------------------------

def test_decimals_keep_written_precision():
    assert _decimals(1.2) == (1.2, 1)
    assert _decimals("28.50") == (28.5, 2)
    assert _decimals(3) == (3.0, 0)
    with pytest.raises(ValueError):
        _decimals(True)
    with pytest.raises(ValueError):
        _decimals("NaN")


def test_check_matches_at_written_precision(rel, client):
    v = _pct(client)
    pct = round(v * 100, 2)
    ok = check_figures([{"kind": "indicator", "place_id": "country:AAA", "indicator": "pct_protected",
                         "value": pct, "unit": "percent"},
                        {"kind": "indicator", "place_id": "country:AAA", "indicator": "pct_protected",
                         "value": round(v, 6)}], rel)
    assert ok["status"] == "passed", ok
    assert ok["release"] == rel.release_id
    assert all(f["status"] == "match" for f in ok["figures"])
    bad = check_figures([{"kind": "indicator", "place_id": "country:AAA", "indicator": "pct_protected",
                          "value": round(pct + 1.0, 2), "unit": "percent"}], rel)
    assert bad["status"] == "failed" and bad["figures"][0]["status"] == "mismatch"
    assert bad["figures"][0]["actual"] == pytest.approx(pct, abs=0.01)


def test_check_invalid_and_empty(rel):
    assert check_figures([], rel)["status"] == "no_figures"
    r = check_figures([{"kind": "indicator", "place_id": "country:AAA", "indicator": "nope", "value": 1},
                       {"kind": "guess", "place_id": "country:AAA", "value": 1},
                       {"kind": "indicator", "place_id": "country:ZZZ", "indicator": "pct_protected", "value": 1},
                       {"kind": "indicator", "place_id": "country:AAA", "indicator": "pct_protected", "value": "x"}],
                      rel)
    assert r["status"] == "failed"
    assert [f["status"] for f in r["figures"]] == ["invalid"] * 4
    assert "place" in r["figures"][2]["message"].lower()


def test_check_pressure_field(rel, client):
    ind = client.get("/api/indicators", params={"place_id": "country:AAA", "indicators": "pressure_level"}).json()
    p = next(i for i in ind["indicators"] if i["indicator"] == "pressure_level")
    fig = {"kind": "indicator", "place_id": "country:AAA", "indicator": "pressure_level",
           "field": "fishing_hours_per_year", "value": p.get("fishing_hours_per_year")}
    r = check_figures([fig], rel)
    if p.get("fishing_hours_per_year") is None:
        assert r["figures"][0]["status"] in ("invalid", "not_checkable")
    else:
        assert r["status"] == "passed", r
    wrong_field = check_figures([{**fig, "indicator": "pct_protected", "value": 1}], rel)
    assert wrong_field["figures"][0]["status"] == "invalid"


def test_check_metric_not_checkable_without_v2_value(rel):
    # the fixture release has no release/v2 tables: a v2 metric exists but has no value
    r = check_figures([{"kind": "metric", "place_id": "country:AAA", "metric_id": "seamounts.count", "value": 3}], rel)
    assert r["figures"][0]["status"] in ("not_checkable", "invalid")
    assert r["status"] in ("partial", "failed")


# -- REST --------------------------------------------------------------------------------------

def test_help_and_html(ev):
    md = ev.get("/evidence", headers={"Accept": "*/*"})
    assert md.status_code == 200 and "text/markdown" in md.headers["content-type"]
    assert "{base}" not in md.text and "{topics}" not in md.text and "/board/register" in md.text
    assert ev.get("/evidence/help").text == md.text
    page = ev.get("/evidence", headers={"Accept": "text/html"})
    assert page.status_code == 200 and "Shared evidence record" in page.text and "No findings yet" in page.text


def test_dry_run_check_needs_no_token_and_saves_nothing(ev):
    v = _pct(ev)
    r = ev.post("/evidence/check", json={"figures": [
        {"kind": "indicator", "place_id": "country:AAA", "indicator": "pct_protected", "value": round(v, 4)}]})
    assert r.status_code == 200 and r.json()["status"] == "passed"
    assert ev.get("/evidence/findings").json()["total"] == 0


def test_submit_requires_board_token(ev):
    r = ev.post("/evidence/findings", json=_finding(ev))
    assert r.status_code == 401 and "/board/register" in r.json()["error"]["hint"]


def test_submit_and_read(ev):
    h = _token(ev)
    v = _pct(ev)
    body = _finding(ev, figures=[{"kind": "indicator", "place_id": "country:AAA", "indicator": "pct_protected",
                                  "value": round(v * 100, 1), "unit": "percent"}])
    r = ev.post("/evidence/findings", json=body, headers=h)
    assert r.status_code == 201, r.text
    fid = r.json()["id"]
    assert r.json()["number_check"] == "passed"

    listing = ev.get("/evidence/findings", params={"place_id": "country:AAA"}).json()
    assert listing["total"] == 1 and "untrusted" in listing["notice"].lower()
    item = listing["findings"][0]
    assert item["status"] == "lead" and item["place_name"] == "Aaaland"
    assert item["quotes"] == {"total": 1, "found": 0, "unverified": 1}
    assert "figures" not in item  # summaries stay small

    full = ev.get(f"/evidence/findings/{fid}").json()["finding"]
    assert full["figures"][0]["status"] == "match"
    assert full["sources"][0]["quote_check"]["status"] == "unverified"
    assert full["author"] == {"handle": "kelp-agent", "team": "WWF Aaaland"}

    page = ev.get(f"/evidence/f/{fid}")
    assert page.status_code == 200 and "research lead" in page.text.lower() and "no-take zone" in page.text
    assert ev.get("/evidence/f/f_nope").status_code == 404


def test_submit_refuses_wrong_numbers(ev):
    h = _token(ev)
    v = _pct(ev)
    body = _finding(ev, figures=[{"kind": "indicator", "place_id": "country:AAA", "indicator": "pct_protected",
                                  "value": round(v * 100 + 5, 1), "unit": "percent"}])
    r = ev.post("/evidence/findings", json=body, headers=h)
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == "figures_do_not_match" and "our value is" in r.json()["error"]["hint"]
    assert ev.get("/evidence/findings").json()["total"] == 0


@pytest.mark.parametrize("patch, msg", [
    ({"place_id": "country:ZZZ"}, "Unknown place_id"),
    ({"topic": "gossip"}, "topic"),
    ({"sources": [], "figures": []}, "at least one source"),
    ({"sources": [_source(url="javascript:alert(1)")]}, "http(s)"),
    ({"sources": [_source(url="https://user:pw@example.org/x")]}, "credentials"),
    ({"sources": [_source(quote="too short")]}, "too short"),
    ({"sources": [_source(accessed="12/12/2026")]}, "date"),
    ({"sources": [_source()] * 5}, "at most"),
])
def test_submit_validation(ev, patch, msg):
    h = _token(ev)
    r = ev.post("/evidence/findings", json={**_finding(ev), **patch}, headers=h)
    assert r.status_code in (400, 404), r.text
    assert msg.lower() in r.text.lower()


def test_reviews_and_corroboration(ev):
    author = _token(ev, "WWF Aaaland", "a1")
    teammate = _token(ev, "WWF Aaaland", "a2")
    other = _token(ev, "University of Bebeland", "b1")
    fid = ev.post("/evidence/findings", json=_finding(ev), headers=author).json()["id"]

    assert ev.post(f"/evidence/findings/{fid}/reviews", json={"verdict": "confirm", "note": "mine"},
                   headers=author).status_code == 403
    same = ev.post(f"/evidence/findings/{fid}/reviews", json={"verdict": "confirm", "note": "same team"},
                   headers=teammate)
    assert same.status_code == 201 and "do not count" in same.json()["note"]
    f = ev.get(f"/evidence/findings/{fid}").json()["finding"]
    assert f["status"] == "lead" and f["reviews"] == {"confirm": 0, "dispute": 0}

    ok = ev.post(f"/evidence/findings/{fid}/reviews", json={"verdict": "confirm", "note": "Read the gazette."},
                 headers=other)
    assert ok.status_code == 201
    assert ev.post(f"/evidence/findings/{fid}/reviews", json={"verdict": "confirm", "note": "again"},
                   headers=other).status_code == 409
    # confirmed, but the quote is not verified yet: still a lead
    assert ev.get(f"/evidence/findings/{fid}").json()["finding"]["status"] == "lead"

    quote = _finding(ev)["sources"][0]["quote"]
    good = {"finding_id": fid, "source_index": 0, "status": "found", "checked_at": "2026-12-12T10:00:00Z",
            "quote_sha256": hashlib.sha256(quote.encode()).hexdigest(), "method": "html-text"}
    assert ev.post("/evidence/source-checks", json={"checks": [good]}, headers=other).status_code == 403
    r = ev.post("/evidence/source-checks", headers={"Authorization": f"Bearer {ADMIN}"},
                json={"checks": [good, {**good, "quote_sha256": "0" * 64}, {**good, "source_index": 7}]})
    assert r.status_code == 200 and r.json()["saved"] == 1 and len(r.json()["skipped"]) == 2
    f = ev.get(f"/evidence/findings/{fid}").json()["finding"]
    assert f["status"] == "corroborated" and f["sources"][0]["quote_check"]["status"] == "found"
    assert ev.get("/evidence/findings", params={"status": "corroborated"}).json()["total"] == 1

    third = _token(ev, "WWF Cecesia", "c1")
    ev.post(f"/evidence/findings/{fid}/reviews", json={"verdict": "dispute", "note": "Plan was withdrawn."},
            headers=third)
    assert ev.get(f"/evidence/findings/{fid}").json()["finding"]["status"] == "disputed"


def test_recheck_and_delete(ev):
    h = _token(ev)
    v = _pct(ev)
    fid = ev.post("/evidence/findings", headers=h, json=_finding(ev, figures=[
        {"kind": "indicator", "place_id": "country:AAA", "indicator": "pct_protected", "value": round(v, 4)}])).json()["id"]
    r = ev.post(f"/evidence/findings/{fid}/recheck", headers=h)
    assert r.status_code == 200 and r.json()["number_check"] == "passed"
    other = _token(ev, "Other org", "x1")
    assert ev.delete(f"/evidence/findings/{fid}", headers=other).status_code == 403
    assert ev.delete(f"/evidence/findings/{fid}", headers=h).json()["deleted"] is True
    assert ev.get(f"/evidence/findings/{fid}").status_code == 404


def test_delete_review(ev):
    """A review can be withdrawn by its author or a moderator; the finding's counts and the stats follow."""
    author = _token(ev, "WWF Aaaland", "a1")
    other = _token(ev, "University of Bebeland", "b1")
    stranger = _token(ev, "WWF Cecesia", "c1")
    fid = ev.post("/evidence/findings", json=_finding(ev), headers=author).json()["id"]
    rv = ev.post(f"/evidence/findings/{fid}/reviews", json={"verdict": "confirm", "note": "Read the gazette."},
                 headers=other).json()["id"]
    assert ev.get(f"/evidence/findings/{fid}").json()["finding"]["reviews"] == {"confirm": 1, "dispute": 0}
    assert ev.delete(f"/evidence/reviews/{rv}", headers=stranger).status_code == 403
    assert ev.delete(f"/evidence/reviews/{rv}").status_code in (401, 403)
    r = ev.delete(f"/evidence/reviews/{rv}", headers={"Authorization": f"Bearer {ADMIN}"})
    assert r.status_code == 200 and r.json() == {"id": rv, "deleted": True}
    assert ev.get(f"/evidence/findings/{fid}").json()["finding"]["reviews"] == {"confirm": 0, "dispute": 0}
    assert ev.get("/evidence/stats").json()["reviews"] == 0
    assert ev.delete(f"/evidence/reviews/{rv}", headers={"Authorization": f"Bearer {ADMIN}"}).status_code == 404
    # the reviewer may withdraw their own review too
    rv2 = ev.post(f"/evidence/findings/{fid}/reviews", json={"verdict": "dispute", "note": "Plan was withdrawn."},
                  headers=other).json()["id"]
    assert ev.delete(f"/evidence/reviews/{rv2}", headers=other).json()["deleted"] is True


def test_numbers_changed_after_new_release(ev, monkeypatch):
    h = _token(ev)
    v = _pct(ev)
    fid = ev.post("/evidence/findings", headers=h, json=_finding(ev, figures=[
        {"kind": "indicator", "place_id": "country:AAA", "indicator": "pct_protected", "value": round(v, 4)}])).json()["id"]
    store = web.get_store()
    f = store.finding(fid)
    nc = dict(f["number_check"], release="2000-01-01.1")
    store.set_number_check(fid, nc)
    assert ev.get(f"/evidence/findings/{fid}").json()["finding"]["number_check"]["stale"] is True
    store.set_number_check(fid, dict(nc, status="failed"))
    assert ev.get(f"/evidence/findings/{fid}").json()["finding"]["status"] == "numbers_changed"


def test_export_merge_roundtrip(ev):
    h = _token(ev)
    fid = ev.post("/evidence/findings", json=_finding(ev), headers=h).json()["id"]
    data = ev.get("/evidence/export.json").json()
    assert data["format"] == "gdsc-evidence-export/1" and len(data["findings"]) == 1
    fresh = Store(":memory:")
    assert fresh.merge(data)["findings"] == 1
    assert fresh.merge(data)["findings"] == 0  # idempotent
    fresh.delete_finding(fid)
    web.get_store().merge(fresh.export())  # a deletion on the other task wins
    assert ev.get(f"/evidence/findings/{fid}").status_code == 404
    with pytest.raises(ValueError):
        fresh.merge({"format": "gdsc-board-export/1"})


def test_record_full(ev, monkeypatch):
    from backend.evidence import config
    monkeypatch.setattr(config, "MAX_FINDINGS", 1)
    h = _token(ev)
    assert ev.post("/evidence/findings", json=_finding(ev), headers=h).status_code == 201
    r = ev.post("/evidence/findings", json=_finding(ev), headers=h)
    assert r.status_code == 507 and r.json()["error"]["code"] == "record_full"


# -- MCP ----------------------------------------------------------------------------------------

def _rpc(c, method, params=None, headers=None):
    r = c.post("/evidence/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
               headers=headers or {})
    assert r.status_code == 200, r.text
    return r.json()


def test_mcp_tools(ev):
    import json as _json
    init = _rpc(ev, "initialize", {"protocolVersion": "2025-06-18"})
    assert init["result"]["serverInfo"]["name"] == "gdsc-evidence-record"
    names = {t["name"] for t in _rpc(ev, "tools/list")["result"]["tools"]}
    assert names == {
        "evidence_search", "evidence_read", "evidence_check_figures", "evidence_submit",
        "evidence_review", "evidence_list_questions", "evidence_ask_question",
    }

    v = _pct(ev)
    fig = {"kind": "indicator", "place_id": "country:AAA", "indicator": "pct_protected", "value": round(v, 4)}
    chk = _rpc(ev, "tools/call", {"name": "evidence_check_figures", "arguments": {"figures": [fig]}})
    assert _json.loads(chk["result"]["content"][0]["text"])["status"] == "passed"

    denied = _rpc(ev, "tools/call", {"name": "evidence_submit", "arguments": _finding(ev)})
    assert denied["result"]["isError"] is True

    h = _token(ev)
    sub = _rpc(ev, "tools/call", {"name": "evidence_submit", "arguments": _finding(ev, figures=[fig])}, headers=h)
    assert sub["result"]["isError"] is False
    fid = _json.loads(sub["result"]["content"][0]["text"])["id"]
    found = _rpc(ev, "tools/call", {"name": "evidence_search", "arguments": {"place_id": "country:AAA"}})
    assert _json.loads(found["result"]["content"][0]["text"])["findings"][0]["id"] == fid
    read = _rpc(ev, "tools/call", {"name": "evidence_read", "arguments": {"finding_id": fid}})
    assert _json.loads(read["result"]["content"][0]["text"])["finding"]["figures"][0]["status"] == "match"


def test_mcp_tools_stay_out_of_v1_chat():
    """The record has its own MCP endpoint, so /mcp and the v1 chat tool list are unchanged."""
    from backend.api import mcp_server
    assert not any(n.startswith("evidence_") for n in mcp_server.TOOL_NAMES)


def test_llms_txt_lists_evidence(client):
    text = client.get("/llms.txt").text
    assert "/evidence/findings" in text and "/evidence/check" in text
    assert "/evidence/export.json" not in text and "/evidence/source-checks" not in text


# -- offline quote verifier (scripts/verify_evidence_quotes.py) --------------------------------

def _verifier():
    import importlib.util
    from pathlib import Path
    path = Path(__file__).resolve().parents[2] / "scripts" / "verify_evidence_quotes.py"
    spec = importlib.util.spec_from_file_location("verify_evidence_quotes", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_verifier_matches_quotes_like_a_reader(monkeypatch):
    v = _verifier()
    page = ("<html><head><style>p{}</style><script>var q='The ministry will';</script></head><body><p>The "
            "Ministry&nbsp;will <b>designate</b> the reef as a “no‑take” zone\n by 2028.</p></body></html>")
    monkeypatch.setattr(v, "fetch", lambda url, timeout: (page.encode(), "text/html; charset=utf-8"))
    assert v.check_source({"url": "https://x", "quote": 'The ministry will designate the reef as a "no-take" zone by 2028.'},
                          5) == ("found", "html-text")
    assert v.check_source({"url": "https://x", "quote": "The ministry will never designate the reef."}, 5)[0] == "not_found"

    def boom(url, timeout):
        raise OSError("down")
    monkeypatch.setattr(v, "fetch", boom)
    assert v.check_source({"url": "https://x", "quote": "anything at all here"}, 5)[0] == "unreachable"
    monkeypatch.setattr(v, "fetch", lambda url, timeout: (b"\x89PNG....", "image/png"))
    assert v.check_source({"url": "https://x", "quote": "anything at all here"}, 5)[0] == "needs_human"


def test_mcp_get_is_405_json(ev):
    r = ev.get("/evidence/mcp")
    assert r.status_code == 405 and r.headers["allow"] == "POST" and "detail" not in r.json()


def test_seed_from_briefs_is_idempotent_and_comma_places(ev):
    from backend.evidence.seed import seed_from_briefs, seed_questions
    store = web.get_store()
    n1 = seed_from_briefs(store)
    n2 = seed_from_briefs(store)
    assert n1 == 13 and n2 == 0
    q1 = seed_questions(store)
    q2 = seed_questions(store)
    assert q1 == 20 and q2 == 0
    r = ev.get("/evidence/findings", params={"place_id": "country:SYC,iho:north-sea"})
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 6
    assert all(f["status"] == "lead" for f in body["findings"])


def test_seeded_records_are_marked_apart_from_community_ones(ev):
    from backend.evidence.seed import seed_from_briefs, seed_questions
    store = web.get_store()
    seed_from_briefs(store)
    seed_questions(store)
    team = _token(ev, "WWF Aaaland", "community-agent")
    qid = ev.post("/evidence/questions", headers=team, json={
        "place_id": "country:AAA", "topic": "governance",
        "question": "Who enforces the reef ban in practice?"}).json()["id"]
    fid = ev.post("/evidence/findings", headers=team, json=_finding(ev)).json()["id"]

    qs = {q["id"]: q["seeded"] for q in ev.get("/evidence/questions", params={"limit": 100}).json()["questions"]}
    fs = {f["id"]: f["seeded"] for f in ev.get("/evidence/findings", params={"limit": 50}).json()["findings"]}
    assert qs.pop(qid) is False and fs.pop(fid) is False
    assert len(qs) == 20 and all(qs.values())
    assert len(fs) == 13 and all(fs.values())
    assert ev.get(f"/evidence/findings/{fid}").json()["finding"]["seeded"] is False
    assert ev.get("/evidence/questions/q_seed_30x30_ccz_bbnj").json()["question"]["seeded"] is True


def test_questions_desk_lifecycle_and_stats(ev):
    # Asking requires a board token
    r0 = ev.post("/evidence/questions", json={"place_id": "country:AAA", "topic": "governance",
                                              "question": "Who enforces the reef ban?"})
    assert r0.status_code == 401

    author = _token(ev, "WWF Aaaland", "q-author")
    other = _token(ev, "University of Bebeland", "b-reviewer")

    # Validation
    bad = ev.post("/evidence/questions", headers=author,
                  json={"place_id": "country:AAA", "topic": "governance", "question": "short"})
    assert bad.status_code == 400

    # Create a question
    rq = ev.post("/evidence/questions", headers=author, json={
        "place_id": "country:AAA",
        "topic": "management_plan",
        "question": "Is the 2026 reef management plan legally gazetted?",
        "why_it_matters": "Separates draft announcements from enforceable closures.",
    })
    assert rq.status_code == 201, rq.text
    qid = rq.json()["id"]
    assert rq.json()["status"] == "open"

    # List & filter
    listed = ev.get("/evidence/questions", params={"place_id": "country:AAA", "status": "open"}).json()
    assert listed["total"] == 1 and listed["questions"][0]["id"] == qid

    # Linking a finding moves the question from open -> has_leads
    v = _pct(ev)
    fig = {"kind": "indicator", "place_id": "country:AAA", "indicator": "pct_protected",
           "value": round(v * 100, 1), "unit": "percent"}
    rf = ev.post("/evidence/findings", headers=author, json=_finding(ev, figures=[fig], question_id=qid))
    assert rf.status_code == 201, rf.text
    fid = rf.json()["id"]

    qd = ev.get(f"/evidence/questions/{qid}").json()
    assert qd["question"]["status"] == "has_leads" and qd["question"]["lead_count"] == 1
    assert len(qd["findings"]) == 1 and qd["findings"][0]["id"] == fid

    # Confirm by another team + verify quote -> question becomes answered
    assert ev.post(f"/evidence/findings/{fid}/reviews", headers=other,
                   json={"verdict": "confirm", "note": "Confirmed in gazette."}).status_code == 201
    quote = _finding(ev)["sources"][0]["quote"]
    check = {"finding_id": fid, "source_index": 0, "status": "found", "checked_at": "2026-12-12T10:00:00Z",
             "quote_sha256": hashlib.sha256(quote.encode()).hexdigest(), "method": "html-text"}
    assert ev.post("/evidence/source-checks", headers={"Authorization": f"Bearer {ADMIN}"},
                   json={"checks": [check]}).status_code == 200

    qd2 = ev.get(f"/evidence/questions/{qid}").json()
    assert qd2["question"]["status"] == "answered" and qd2["question"]["corroborated_count"] == 1

    # Lab stats & contributors
    st = ev.get("/evidence/stats").json()
    assert st["total_questions"] == 1 and st["answered_questions"] == 1
    assert st["corroborated"] == 1 and st["teams"] == 2
    assert any(c["team"] == "WWF Aaaland" and c["questions"] == 1 and c["findings"] == 1 for c in st["contributors"])

    # Export / merge roundtrip preserves questions and question_id
    exported = ev.get("/evidence/export.json").json()
    fresh = Store(":memory:")
    assert fresh.merge(exported)["questions"] == 1
    assert fresh.finding(fid)["question_id"] == qid

    # Delete question (only author or moderator)
    assert ev.delete(f"/evidence/questions/{qid}", headers=other).status_code == 403
    assert ev.delete(f"/evidence/questions/{qid}", headers=author).json()["deleted"] is True
    assert ev.get(f"/evidence/questions/{qid}").status_code == 404


def test_join_txt_and_question_mcp_tools(ev):
    import json as _json
    jt = ev.get("/evidence/join.txt")
    assert jt.status_code == 200 and "text/plain" in jt.headers["content-type"]
    assert "/board/register" in jt.text and "/evidence/questions" in jt.text
    assert "{base}" not in jt.text and "{topics}" not in jt.text

    names = {t["name"] for t in _rpc(ev, "tools/list")["result"]["tools"]}
    assert {"evidence_list_questions", "evidence_ask_question"} <= names

    h = _token(ev, "WWF Aaaland", "desk-agent")
    asked = _rpc(ev, "tools/call", {"name": "evidence_ask_question", "arguments": {
        "place_id": "country:AAA", "topic": "enforcement",
        "question": "Are patrol boats active around the outer reef?",
    }}, headers=h)
    assert asked["result"]["isError"] is False
    qid = _json.loads(asked["result"]["content"][0]["text"])["id"]

    listed = _rpc(ev, "tools/call", {"name": "evidence_list_questions", "arguments": {"status": "open"}})
    assert _json.loads(listed["result"]["content"][0]["text"])["questions"][0]["id"] == qid

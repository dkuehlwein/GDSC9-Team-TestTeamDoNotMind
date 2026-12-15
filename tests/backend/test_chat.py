"""POST /api/chat and GET /api/chat/status (docs/wiki/chat-contract.md) with a fake Bedrock client."""
from __future__ import annotations

import asyncio
import json
import time

import pytest

from backend.api import chat


class FakeBedrock:
    """Scripted Converse: each item is a response dict, an exception, or a callable(kwargs)."""

    def __init__(self, script):
        self.script = list(script)
        self.calls: list[dict] = []

    def converse(self, **kwargs):
        self.calls.append(kwargs)
        item = self.script.pop(0) if self.script else _text("done")
        if isinstance(item, Exception):
            raise item
        return item(kwargs) if callable(item) else item


def _text(t):
    return {"stopReason": "end_turn", "output": {"message": {"role": "assistant", "content": [{"text": t}]}}}


def _uses(*uses, text=None):
    content = ([{"text": text}] if text else []) + [
        {"toolUse": {"toolUseId": f"t{i}", "name": n, "input": a}} for i, (n, a) in enumerate(uses)]
    return {"stopReason": "tool_use", "output": {"message": {"role": "assistant", "content": content}}}


def _client_error(code):
    from botocore.exceptions import ClientError
    return ClientError({"Error": {"Code": code, "Message": "x"}}, "Converse")


@pytest.fixture
def fake(monkeypatch):
    holder = {}

    def install(script):
        holder["c"] = FakeBedrock(script)
        monkeypatch.setattr(chat, "get_client", lambda: holder["c"])
        return holder["c"]

    monkeypatch.setattr(chat, "RETRY_WAIT_S", 0)
    chat.LIMITER.reset()
    chat.GLOBAL_LIMITER.reset()
    yield install
    chat.LIMITER.reset()
    chat.GLOBAL_LIMITER.reset()


def _ask(client, text="How protected is Aaaland?", **extra):
    return client.post("/api/chat", json={"messages": [{"role": "user", "content": text}], **extra})


def _results(call):
    """toolResult blocks the server sent back in the last user turn of a converse call."""
    return [b["toolResult"] for b in call["messages"][-1]["content"] if "toolResult" in b]


# -- toolSpecs come from the MCP server ----------------------------------------------------
def test_tool_specs_come_from_mcp_tool_list():
    from backend.api.mcp_server import TOOL_NAMES, mcp

    tools = asyncio.run(mcp.list_tools())
    specs = asyncio.run(chat.data_tool_specs())
    by_name = {s["toolSpec"]["name"]: s["toolSpec"] for s in specs}
    assert set(by_name) == {t.name for t in tools} - chat.EXCLUDED_TOOLS
    assert set(by_name) == set(TOOL_NAMES) - chat.EXCLUDED_TOOLS
    for t in tools:
        if t.name not in chat.EXCLUDED_TOOLS:
            # the same JSON schema, apart from the chat's bounds (row limit, no live-OBIS polygon)
            assert by_name[t.name]["inputSchema"]["json"] == chat.chat_schema(t.name, t.parameters)
            if t.name not in chat.CHAT_LIMITS and t.name not in chat.CHAT_DROPPED_PARAMS:
                assert by_name[t.name]["inputSchema"]["json"] == t.parameters
    ui = {s["toolSpec"]["name"] for s in chat.ui_tool_specs()}
    assert ui == {"set_filters", "move_map"} and not ui & set(by_name)


# -- happy path ----------------------------------------------------------------------------
def test_happy_path_with_tool_call_and_actions(client, fake):
    bed = fake([
        _uses(("get_indicators", {"place_ids": ["country:AAA"]}),
              ("move_map", {"place_ids": ["AAA"]}),
              ("set_filters", {"view": "gaps", "gaptypes": ["ebsa"], "layers": ["wdpa-mpa", "ebsa"]})),
        _text("Aaaland: **25%** protected.\nUsed: WDPA, release fixture."),
    ])
    r = _ask(client, context={"places": ["country:BBB"], "view": "off", "extra": "ignored"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == {"answer", "actions", "tools"}
    assert body["answer"].startswith("Aaaland: **25%**")
    assert body["tools"] == [{"name": "get_indicators", "ok": True}]
    assert body["actions"] == [
        {"type": "move_map", "place_ids": ["country:AAA"]},  # bare ISO3 normalised
        {"type": "set_filters", "layers": ["wdpa-mpa", "ebsa"], "view": "gaps", "gaptypes": ["ebsa"]}]
    assert r.headers["cache-control"] == "no-store"
    first, second = bed.calls
    assert first["modelId"] == chat.DEFAULT_MODEL_ID
    assert "country:BBB" in first["system"][-1]["text"]          # page context reaches the model
    names = {t["toolSpec"]["name"] for t in first["toolConfig"]["tools"] if "toolSpec" in t}
    assert "upload_geojson" not in names and {"get_gaps", "set_filters", "move_map"} <= names
    res = _results(second)
    assert [x["status"] for x in res] == ["success"] * 3
    ind = res[0]["content"][0]["json"]                           # real MCP tool output, not a copy
    assert ind["release"] == "fixture-2026-11-13.1"
    assert {i["indicator"] for i in ind["indicators"]} >= {"pct_protected"}


def test_model_id_from_env(client, fake, monkeypatch):
    monkeypatch.setenv("CHAT_MODEL_ID", "eu.test-model")
    bed = fake([_text("hi")])
    assert _ask(client).status_code == 200
    assert bed.calls[0]["modelId"] == "eu.test-model"


def test_data_tool_error_goes_back_to_model(client, fake):
    bed = fake([_uses(("get_indicators", {"place_ids": ["country:NOPE"]})), _text("Unknown place.")])
    body = _ask(client).json()
    assert body["tools"] == [{"name": "get_indicators", "ok": False}]
    res = _results(bed.calls[1])[0]
    assert res["status"] == "error" and "place_not_found" in res["content"][0]["text"]


# -- action validation ---------------------------------------------------------------------
@pytest.mark.parametrize("name,args,needle", [
    ("move_map", {"place_ids": ["country:NOPE"]}, "unknown place ids: country:NOPE"),
    ("move_map", {}, "give place_ids or bbox"),
    ("move_map", {"bbox": [10, 50, 20]}, "bbox"),
    ("set_filters", {"layers": ["bogus.layer"]}, "unknown layer ids: bogus.layer"),
    ("set_filters", {"gaptypes": ["wdpa-mpa"]}, "unknown gap types: wdpa-mpa"),
    ("set_filters", {"view": "heatmap"}, "view must be one of"),
    ("set_filters", {"view": "gaps-share"}, "view must be one of"),  # retired 2026-12-11
    ("set_filters", {"gapshare": 0.3}, "unknown keys: gapshare"),
    ("set_filters", {"zoom": 3}, "unknown keys: zoom"),
    ("set_filters", {}, "nothing to change"),
])
def test_invalid_actions_are_tool_errors_not_actions(client, fake, name, args, needle):
    bed = fake([_uses((name, args)), _text("Sorry, I could not change the map.")])
    r = _ask(client, "Show it")
    assert r.status_code == 200
    assert r.json()["actions"] == [] and r.json()["tools"] == []
    res = _results(bed.calls[1])[0]
    assert res["status"] == "error" and needle in res["content"][0]["text"]


def test_valid_bbox_and_filters():
    assert chat.validate_move_map({"bbox": [-10, 40, 5, 52]}) == {"type": "move_map", "bbox": [-10.0, 40.0, 5.0, 52.0]}
    assert chat.validate_set_filters({"view": "gaps", "terr": False}) == {
        "type": "set_filters", "view": "gaps", "terr": False}
    assert chat.validate_set_filters({"layers": ["wdpa.oecm"]})["layers"] == ["wdpa.oecm"]  # layer id also ok
    # The World regions reference layer can be switched on from the chat too (parity with map_link).
    assert chat.validate_set_filters({"layers": ["world-regions", "ebsa"]})["layers"] == ["world-regions", "ebsa"]


# -- round cap and time budget -------------------------------------------------------------
def test_round_cap(client, fake):
    loop = [_uses(("search_places", {"q": "aaa"})) for _ in range(20)]
    bed = fake(loop)
    r = _ask(client)
    assert len(bed.calls) == chat.MAX_TOOL_ROUNDS + 1
    assert r.status_code == 504 and r.json()["error"]["code"] == "chat_timeout"
    assert "tool rounds" in r.json()["error"]["message"]
    last_user = bed.calls[-1]["messages"][-1]["content"]
    assert any(b.get("text") == chat.FINAL_NOTE for b in last_user)


def test_round_cap_with_text_still_answers(client, fake):
    script = [_uses(("search_places", {"q": "aaa"})) for _ in range(chat.MAX_TOOL_ROUNDS)]
    script.append(_uses(("search_places", {"q": "aaa"}), text="Partial answer from what I have."))
    bed = fake(script)
    r = _ask(client)
    assert r.status_code == 200 and r.json()["answer"] == "Partial answer from what I have."
    assert len(r.json()["tools"]) == chat.MAX_TOOL_ROUNDS and len(bed.calls) == chat.MAX_TOOL_ROUNDS + 1


def test_timeout_budget(client, fake, monkeypatch):
    monkeypatch.setattr(chat, "BUDGET_S", 0.3)

    def slow(_kw):
        time.sleep(1.0)
        return _text("too late")

    fake([slow])
    t0 = time.monotonic()
    r = _ask(client)
    assert time.monotonic() - t0 < 0.9                # the budget fires, the slow call is abandoned
    assert r.status_code == 504 and r.json()["error"]["code"] == "chat_timeout"
    assert r.json()["error"]["hint"]


def test_bedrock_read_timeout_is_504(client, fake):
    from botocore.exceptions import ReadTimeoutError
    fake([ReadTimeoutError(endpoint_url="https://bedrock")])
    r = _ask(client)
    assert r.status_code == 504 and r.json()["error"]["code"] == "chat_timeout"


# -- 400 -----------------------------------------------------------------------------------
@pytest.mark.parametrize("body", [
    None,
    {},
    {"messages": []},
    {"messages": [{"role": "assistant", "content": "hi"}]},
    {"messages": [{"role": "user", "content": "a"}, {"role": "user", "content": "b"}]},
    {"messages": [{"role": "user", "content": "x" * 2001}]},
    {"messages": [{"role": "user", "content": "a"}, {"role": "assistant", "content": "b"}] * 10
                 + [{"role": "user", "content": "c"}]},
    {"messages": [{"role": "system", "content": "a"}]},
    {"messages": [{"role": "user", "content": "   "}]},
    {"messages": [{"role": "user", "content": "a"}], "context": {"places": "country:AAA"}},
    {"messages": [{"role": "user", "content": "a"}], "extra": 1},
])
def test_bad_requests(client, fake, body):
    bed = fake([])
    r = client.post("/api/chat", json=body) if body is not None else client.post(
        "/api/chat", content=b"{not json", headers={"content-type": "application/json"})
    assert r.status_code == 400, r.text
    err = r.json()["error"]
    assert err["code"] == "bad_request" and err["message"] and err["hint"]
    assert set(r.json()) == {"error"} and bed.calls == []


def test_max_valid_conversation_is_accepted(client, fake):
    msgs = [{"role": "assistant", "content": "Hi! Ask me."}] + [
        {"role": r, "content": "x" * 2000} for r in ["user", "assistant"] * 9] + [{"role": "user", "content": "ok?"}]
    assert len(msgs) == 20
    bed = fake([_text("yes")])
    assert client.post("/api/chat", json={"messages": msgs}).status_code == 200
    assert bed.calls[0]["messages"][0]["role"] == "user"   # leading assistant greeting dropped


# -- 429 -----------------------------------------------------------------------------------
def test_rate_limit_per_minute_by_forwarded_ip(client, fake):
    fake([_text("ok")] * 20)
    hdr = {"X-Forwarded-For": "203.0.113.7, 10.0.0.1"}
    for _ in range(10):
        assert client.post("/api/chat", json={"messages": [{"role": "user", "content": "q"}]},
                           headers=hdr).status_code == 200
    r = client.post("/api/chat", json={"messages": [{"role": "user", "content": "q"}]}, headers=hdr)
    assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited"
    assert int(r.headers["retry-after"]) >= 1
    other = client.post("/api/chat", json={"messages": [{"role": "user", "content": "q"}]},
                        headers={"X-Forwarded-For": "198.51.100.1"})
    assert other.status_code == 200                       # another visitor is not affected


def test_rate_limit_ignores_client_supplied_forwarded_hops(client, fake):
    """A visitor can't dodge the limit by sending a fresh X-Forwarded-For each time: through
    CloudFront the key is the hop CloudFront appended (second to last), never the first."""
    fake([_text("ok")] * 20)
    edge = {"X-Forwarded-Proto-Edge": "https"}
    for i in range(10):
        hdr = {**edge, "X-Forwarded-For": f"192.0.2.{i}, 203.0.113.9, 10.0.0.1"}
        assert client.post("/api/chat", json={"messages": [{"role": "user", "content": "q"}]},
                           headers=hdr).status_code == 200
    hdr = {**edge, "X-Forwarded-For": "192.0.2.99, 203.0.113.9, 10.0.0.2"}
    r = client.post("/api/chat", json={"messages": [{"role": "user", "content": "q"}]}, headers=hdr)
    assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited"


def test_client_key_hops():
    from starlette.requests import Request

    def key(xff, edge=False):
        hdrs = [(b"x-forwarded-for", xff.encode())] + ([(b"x-forwarded-proto-edge", b"https")] if edge else [])
        return chat.client_key(Request({"type": "http", "headers": hdrs, "client": ("10.9.9.9", 1)}))

    assert key("spoof, 203.0.113.9, 10.0.0.1", edge=True) == "203.0.113.9"   # CloudFront -> ALB
    assert key("spoof, 198.51.100.4") == "198.51.100.4"                      # direct to the ALB
    assert key("198.51.100.4", edge=True) == "198.51.100.4"                  # too few hops: last one
    assert key("") == "10.9.9.9"


def test_global_limit_caps_all_visitors(client, fake, monkeypatch):
    fake([_text("ok")] * 10)
    monkeypatch.setattr(chat, "GLOBAL_LIMITER", chat.RateLimiter(per_minute=3, per_hour=100, max_keys=1))
    codes = [client.post("/api/chat", json={"messages": [{"role": "user", "content": "q"}]},
                         headers={"X-Forwarded-For": f"198.51.100.{i}"}).status_code for i in range(4)]
    assert codes == [200, 200, 200, 429]


def test_rate_limiter_hour_window_and_memory_bound():
    lim = chat.RateLimiter(per_minute=10, per_hour=60, max_keys=3)
    for i in range(10):
        assert lim.hit("a", float(i)) == 0
    assert 1 <= lim.hit("a", 10.0) <= 60                  # minute cap
    assert lim.hit("a", 61.0) == 0                        # oldest aged out of the minute window
    lim2 = chat.RateLimiter(per_minute=100, per_hour=5, max_keys=3)
    for i in range(5):
        assert lim2.hit("a", float(i)) == 0
    assert lim2.hit("a", 10.0) >= 3500                    # hour cap, waits for the oldest to age out
    assert lim2.hit("a", 3601.0) == 0
    for k in "bcdef":
        lim2.hit(k, 1.0)
    assert len(lim2) == 3                                 # bounded number of visitors


# -- 503 -----------------------------------------------------------------------------------
@pytest.mark.parametrize("exc", [
    "AccessDeniedException", "ResourceNotFoundException", "ThrottlingException", "ServiceUnavailableException"])
def test_bedrock_errors_are_503(client, fake, exc):
    fake([_client_error(exc), _client_error(exc)])   # a throttle is retried once
    r = _ask(client)
    assert r.status_code == 503, r.text
    assert r.json()["error"]["code"] == "chat_unavailable" and r.json()["error"]["hint"]


def test_no_credentials_is_503(client, fake):
    from botocore.exceptions import NoCredentialsError
    fake([NoCredentialsError()])
    assert _ask(client).json()["error"]["code"] == "chat_unavailable"


def test_client_setup_failure_is_503_and_status_false(client, monkeypatch):
    chat.LIMITER.reset()
    chat.GLOBAL_LIMITER.reset()

    def broken():
        raise chat._unavailable("no creds")

    monkeypatch.setattr(chat, "get_client", broken)
    r = _ask(client)
    assert r.status_code == 503 and r.json()["error"]["code"] == "chat_unavailable"
    s = client.get("/api/chat/status")
    assert s.status_code == 200 and s.json() == {"available": False, "model": chat.DEFAULT_MODEL_ID}


def test_real_client_without_credentials_is_503(monkeypatch, tmp_path):
    for k in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN", "AWS_PROFILE",
              "AWS_CONTAINER_CREDENTIALS_RELATIVE_URI", "AWS_CONTAINER_CREDENTIALS_FULL_URI"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("AWS_CONFIG_FILE", str(tmp_path / "none"))
    monkeypatch.setenv("AWS_SHARED_CREDENTIALS_FILE", str(tmp_path / "none"))
    monkeypatch.setenv("AWS_EC2_METADATA_DISABLED", "true")
    monkeypatch.setattr(chat, "_client", None)
    with pytest.raises(chat.ChatError) as ei:
        chat.get_client()
    assert ei.value.status == 503 and ei.value.code == "chat_unavailable"


def test_empty_model_answer_is_503(client, fake):
    empty = {"stopReason": "end_turn", "output": {"message": {"role": "assistant", "content": []}}}
    bed = fake([empty, empty])
    assert _ask(client).status_code == 503
    assert len(bed.calls) == 2                                    # asked once more first


def test_one_empty_answer_is_asked_again(client, fake):
    empty = {"stopReason": "end_turn", "output": {"message": {"role": "assistant", "content": []}}}
    bed = fake([empty, _text("Aaaland is 12% protected.")])
    r = _ask(client)
    assert r.status_code == 200 and r.json()["answer"] == "Aaaland is 12% protected." and len(bed.calls) == 2


@pytest.mark.parametrize("code", ["ThrottlingException", "ServiceUnavailableException", "InternalServerException"])
def test_one_throttle_is_retried(client, fake, code):
    # Eval 2026-12-06d: one grader chat call ended in a 503 after 2.7 s; one retry saves it.
    bed = fake([_client_error(code), _text("Aaaland is 12% protected.")])
    r = _ask(client)
    assert r.status_code == 200 and r.json()["answer"] == "Aaaland is 12% protected." and len(bed.calls) == 2


def test_access_denied_is_not_retried(client, fake):
    bed = fake([_client_error("AccessDeniedException"), _text("never")])
    assert _ask(client).status_code == 503 and len(bed.calls) == 1


def test_503_log_says_why(client, fake, caplog):
    fake([_client_error("ThrottlingException"), _client_error("ThrottlingException")])
    with caplog.at_level("INFO", logger=chat.log.name):
        _ask(client)
    assert "ThrottlingException" in caplog.text
    assert chat._UNAVAILABLE_CODES["ThrottlingException"] in caplog.text


# -- status --------------------------------------------------------------------------------
def test_status_available_without_model_call(client, fake, monkeypatch):
    monkeypatch.setenv("CHAT_MODEL_ID", "eu.other")
    bed = fake([])
    r = client.get("/api/chat/status")
    assert r.status_code == 200 and r.json() == {"available": True, "model": "eu.other"}
    assert bed.calls == [] and r.headers["cache-control"] == "no-store" and "etag" not in r.headers


def test_message_content_is_not_logged(client, fake, caplog):
    secret = "my-very-private-question-xyz"
    fake([_uses(("search_places", {"q": "aaa"})), _text("answer-text-abc")])
    with caplog.at_level("DEBUG", logger="backend.chat"):
        assert _ask(client, secret).status_code == 200
    logged = "\n".join(r.getMessage() for r in caplog.records)
    assert "chat ok" in logged and secret not in logged and "answer-text-abc" not in logged


# -- honesty about map changes (eval 2026-12-02 #1) ----------------------------------------
@pytest.mark.parametrize("text,wanted", [
    ("Zoom to New Caledonia", True),
    ("Show only KBA on the map", True),
    ("turn off the EBSA layer", True),
    ("How protected is Aaaland?", False),
    ("How do I show only one dataset?", False),
    ("Which countries have the most gaps?", False),
    # French (classic page in French, 2026-12-14); English words that look French stay as before
    ("Zoome sur la Nouvelle-Calédonie", True),
    ("Affiche seulement les KBA sur la carte", True),
    ("Montre les lacunes EBSA dans Brésil", True),
    ("Désactive la couche EBSA", True),
    ("Quel est le niveau de protection de la France ?", False),
    ("Comment afficher un seul jeu de données ?", False),
    ("Which MPAs are active?", False),
    ("Comment on the gaps in France", False),
])
def test_wants_map_change(text, wanted):
    assert chat.wants_map_change(text) is wanted


@pytest.mark.parametrize("text,claims", [
    ("I've changed the map to show only KBA.", True),
    ("I've zoomed to New Caledonia.", True),
    ("I have switched the view to gaps.", True),
    ("The map now shows only KBA sites.", True),
    ("Aaaland is 25% protected (WDPA).", False),
    ("I could not zoom there: no place called Atlantis was found.", False),
    ("J'ai zoomé sur la Nouvelle-Calédonie.", True),
    ("J’ai affiché seulement les KBA.", True),
    ("La carte montre maintenant les sites KBA.", True),
    ("La France est protégée à 25 % (WDPA).", False),
    ("Je n’ai pas pu zoomer : aucun lieu nommé Atlantis.", False),
])
def test_claims_map_change(text, claims):
    assert chat.claims_map_change(text) is claims


@pytest.mark.parametrize("text,howto", [
    ("How do I compare two countries?", True),
    ("Comment comparer deux pays ?", True),
    ("Où est la mer de Corail ?", True),
    ("Comment on the gaps in France", False),
    ("Parle-moi de cette région", False),
])
def test_is_how_to(text, howto):
    assert chat.is_how_to(text) is howto


def test_not_changed_note_follows_the_reply_language():
    assert chat.not_changed_note("I've zoomed to Aaaland.") == chat.NOT_CHANGED_NOTE
    assert chat.not_changed_note("J'ai zoomé sur Aaaland.") == chat.NOT_CHANGED_NOTE_FR


def test_change_request_without_tool_call_is_retried_with_tool_choice_any(client, fake):
    bed = fake([
        _text("I've zoomed to Aaaland."),                         # no tool call: not applied
        _uses(("move_map", {"place_ids": ["country:AAA"]})),
        _text("Zoomed to Aaaland."),
    ])
    body = _ask(client, "Zoom to Aaaland").json()
    assert body["answer"] == "Zoomed to Aaaland."
    assert body["actions"] == [{"type": "move_map", "place_ids": ["country:AAA"]}]
    first, forced, last = bed.calls
    assert "toolChoice" not in first["toolConfig"]
    assert forced["toolConfig"]["toolChoice"] == {"any": {}}
    assert forced["toolConfig"]["tools"] == first["toolConfig"]["tools"]
    texts = [b.get("text") for m in last["messages"] for b in m["content"]]
    assert "I've zoomed to Aaaland." not in texts                # the false reply was dropped
    assert "toolChoice" not in last["toolConfig"]


def test_question_without_change_is_not_retried(client, fake):
    bed = fake([_text("Aaaland is 25% protected.")])
    assert _ask(client, "How protected is Aaaland?").json()["answer"] == "Aaaland is 25% protected."
    assert len(bed.calls) == 1


def test_false_claim_after_tools_is_rewritten_by_the_model(client, fake):
    bed = fake([
        _uses(("search_places", {"q": "aaa"})),
        _text("I've zoomed the map to Aaaland."),                   # claim, but no move_map
        _text("I could not zoom the map to Aaaland this time."),
    ])
    body = _ask(client, "Zoom to Aaaland").json()
    assert body["answer"] == "I could not zoom the map to Aaaland this time."
    assert body["actions"] == []
    last = bed.calls[-1]["messages"]
    assert last[-2] == {"role": "assistant", "content": [{"text": "I've zoomed the map to Aaaland."}]}
    assert last[-1] == {"role": "user", "content": [{"text": chat.HONESTY_NOTE}]}


def test_false_claim_correction_can_make_the_change(client, fake):
    fake([
        _uses(("search_places", {"q": "aaa"})),
        _text("The map now shows only EBSA."),
        _uses(("set_filters", {"layers": ["ebsa"]})),
        _text("Showing only EBSA."),
    ])
    body = _ask(client, "Show only EBSA").json()
    assert body["answer"] == "Showing only EBSA."
    assert body["actions"] == [{"type": "set_filters", "layers": ["ebsa"]}]


def test_repeated_false_claim_says_the_map_was_not_changed(client, fake):
    bed = fake([
        _uses(("search_places", {"q": "aaa"})),
        _text("I've zoomed to Aaaland."),
        _text("I've zoomed to Aaaland."),
    ])
    body = _ask(client, "Zoom to Aaaland").json()
    assert body["answer"] == f"I've zoomed to Aaaland.\n\n{chat.NOT_CHANGED_NOTE}"
    assert len(bed.calls) == 3


def test_claim_with_action_is_left_alone(client, fake):
    bed = fake([_uses(("move_map", {"place_ids": ["country:AAA"]})), _text("I've zoomed to Aaaland.")])
    assert _ask(client, "Zoom to Aaaland").json()["answer"] == "I've zoomed to Aaaland."
    assert len(bed.calls) == 2


def test_false_claim_at_round_cap_still_gets_one_correction_round(client, fake):
    script = [_uses(("search_places", {"q": "aaa"})) for _ in range(chat.MAX_TOOL_ROUNDS)]
    script += [_text("I've zoomed to Aaaland."), _uses(("move_map", {"place_ids": ["country:AAA"]})),
               _text("Zoomed to Aaaland.")]
    bed = fake(script)
    body = _ask(client, "Zoom to Aaaland").json()
    assert body["actions"] == [{"type": "move_map", "place_ids": ["country:AAA"]}]
    assert body["answer"] == "Zoomed to Aaaland." and len(bed.calls) == chat.MAX_TOOL_ROUNDS + 3


# -- prompt caching (eval 2026-12-06) --------------------------------------------------------
def test_prompt_cache_points_after_static_prompt_and_tools(client, fake, monkeypatch):
    monkeypatch.setattr(chat, "_cache_on", True)
    bed = fake([_text("Hi.")])
    assert _ask(client, "Hello").status_code == 200
    call = bed.calls[0]
    assert call["system"][1] == chat.CACHE_POINT                 # after the fixed prompt, before the page context
    assert call["system"][2]["text"].startswith("Page context")
    assert call["toolConfig"]["tools"][-1] == chat.CACHE_POINT
    assert all("toolSpec" in t for t in call["toolConfig"]["tools"][:-1])


def test_prompt_cache_rejected_falls_back_without_it(client, fake, monkeypatch):
    monkeypatch.setattr(chat, "_cache_on", True)
    bed = fake([_client_error("ValidationException"), _text("Hi.")])
    r = _ask(client, "Hello")
    assert r.status_code == 200 and r.json()["answer"] == "Hi."
    assert chat.CACHE_POINT not in bed.calls[1]["system"]
    assert chat.CACHE_POINT not in bed.calls[1]["toolConfig"]["tools"]
    assert chat.prompt_cache_enabled() is False                  # off for the rest of the process


def test_other_errors_do_not_turn_the_cache_off(client, fake, monkeypatch):
    monkeypatch.setattr(chat, "_cache_on", True)
    fake([_client_error("ThrottlingException"), _client_error("ThrottlingException")])
    assert _ask(client, "Hello").status_code == 503
    assert chat.prompt_cache_enabled() is True


# -- streamed reply (eval 2026-12-06: the map moved only after the whole answer) ---------------
def _stream(client, text, **extra):
    import json as _json
    r = client.post("/api/chat", json={"messages": [{"role": "user", "content": text}], **extra},
                    headers={"Accept": "application/x-ndjson, application/json"})
    return r, [_json.loads(line) for line in r.text.splitlines() if line.strip()]


def test_stream_sends_steps_and_actions_before_the_answer(client, fake):
    fake([
        _uses(("search_places", {"q": "Aaaland"})),
        _uses(("move_map", {"place_ids": ["country:AAA"]})),
        _text("Zoomed to Aaaland."),
    ])
    r, events = _stream(client, "Zoom to Aaaland")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/x-ndjson")
    assert r.headers["cache-control"] == "no-store"
    assert [e["type"] for e in events] == ["step", "action", "done"]
    assert events[0]["text"] == "Searching places…"
    assert events[1]["action"] == {"type": "move_map", "place_ids": ["country:AAA"]}
    done = events[-1]
    assert done["answer"] == "Zoomed to Aaaland."
    assert done["actions"] == [events[1]["action"]]               # the same list as the JSON reply
    assert done["tools"] == [{"name": "search_places", "ok": True}]


def test_stream_reports_errors_as_a_last_line(client, fake):
    fake([_client_error("ThrottlingException"), _client_error("ThrottlingException")])
    r, events = _stream(client, "Hello")
    assert r.status_code == 200
    assert events == [{"type": "error", "status": 503, "error": {
        "code": "chat_unavailable", "message": chat._UNAVAILABLE_CODES["ThrottlingException"],
        "hint": "The map and the data API still work; try the chat again later."}}]


def test_stream_bad_request_stays_a_json_error(client, fake):
    fake([])
    r = client.post("/api/chat", json={"messages": []}, headers={"Accept": "application/x-ndjson"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "bad_request"


def test_without_ndjson_accept_the_reply_is_plain_json(client, fake):
    fake([_text("Hi.")])
    r = _ask(client, "Hello")
    assert r.headers["content-type"].startswith("application/json")


# -- streamed text (eval 2026-12-06b: a 9 s summary showed nothing until the end) ---------------
class FakeStreamBedrock(FakeBedrock):
    """converse_stream: turns each scripted Converse response into stream events."""

    streamed = 0

    def converse_stream(self, **kwargs):
        self.streamed += 1
        resp = self.converse(**kwargs)
        events = [{"messageStart": {"role": "assistant"}}]
        for i, b in enumerate(resp["output"]["message"]["content"]):
            if "text" in b:
                for part in (b["text"][:4], b["text"][4:]):
                    if part:
                        events.append({"contentBlockDelta": {"contentBlockIndex": i, "delta": {"text": part}}})
            else:
                tu = b["toolUse"]
                events.append({"contentBlockStart": {"contentBlockIndex": i, "start": {
                    "toolUse": {"toolUseId": tu["toolUseId"], "name": tu["name"]}}}})
                raw = json.dumps(tu["input"])
                for part in (raw[:5], raw[5:]):
                    events.append({"contentBlockDelta": {"contentBlockIndex": i, "delta": {"toolUse": {"input": part}}}})
            events.append({"contentBlockStop": {"contentBlockIndex": i}})
        events.append({"messageStop": {"stopReason": resp["stopReason"]}})
        return {"stream": events}


@pytest.fixture
def fake_stream(monkeypatch):
    def install(script):
        c = FakeStreamBedrock(script)
        monkeypatch.setattr(chat, "get_client", lambda: c)
        return c

    chat.LIMITER.reset()
    chat.GLOBAL_LIMITER.reset()
    yield install
    chat.LIMITER.reset()
    chat.GLOBAL_LIMITER.reset()


def test_stream_sends_answer_text_as_it_is_written(client, fake_stream):
    fake_stream([
        _uses(("search_places", {"q": "Aaaland"}), text="Let me look."),
        _uses(("move_map", {"place_ids": ["country:AAA"]})),
        _text("Zoomed to Aaaland."),
    ])
    r, events = _stream(client, "Zoom to Aaaland")
    kinds = [e["type"] for e in events]
    assert kinds[-1] == "done" and events[-1]["answer"] == "Zoomed to Aaaland."
    assert events[-1]["actions"] == [{"type": "move_map", "place_ids": ["country:AAA"]}]   # tool input from deltas
    # Draft text of each model call; a reset before each later call.
    texts, drafts = [], []
    for e in events:
        if e["type"] == "text_reset":
            drafts.append("".join(texts))
            texts = []
        elif e["type"] == "text":
            texts.append(e["text"])
    drafts.append("".join(texts))
    assert drafts == ["Let me look.", "", "Zoomed to Aaaland."]
    assert kinds.index("action") < len(kinds) - 1


def test_stream_error_event_maps_like_converse(client, fake_stream):
    c = fake_stream([])
    c.converse_stream = lambda **kw: {"stream": [{"throttlingException": {"message": "slow down"}}]}
    r, events = _stream(client, "Hello")
    assert events[-1]["type"] == "error" and events[-1]["status"] == 503


def test_plain_json_reply_never_streams_text(client, fake_stream):
    bed = fake_stream([_text("Hi.")])
    r = _ask(client, "Hello")
    assert r.json()["answer"] == "Hi." and len(bed.calls) == 1 and bed.streamed == 0   # converse, not converse_stream


def test_stream_denied_falls_back_to_converse(client, fake_stream, monkeypatch):
    monkeypatch.setattr(chat, "_stream_on", True)
    c = fake_stream([_text("Hi.")])

    def denied(**kw):
        raise _client_error("AccessDeniedException")
    c.converse_stream = denied
    r, events = _stream(client, "Hello")
    assert events[-1] == {"type": "done", "answer": "Hi.", "actions": [], "tools": []}
    assert chat._stream_on is False


def test_stream_retries_a_throttle_once(client, fake_stream, monkeypatch):
    monkeypatch.setattr(chat, "RETRY_WAIT_S", 0)
    bed = fake_stream([_client_error("ThrottlingException"), _text("Aaaland is 12% protected.")])
    r, events = _stream(client, "How protected is Aaaland?")
    assert events[-1]["type"] == "done" and events[-1]["answer"] == "Aaaland is 12% protected."
    assert "".join(e["text"] for e in events if e["type"] == "text") == "Aaaland is 12% protected."
    assert len(bed.calls) == 2


# -- the analytical tools (package 8, docs/wiki/chat-contract.md "Tools") --------------------
def _offered(call) -> dict:
    return {t["toolSpec"]["name"]: t["toolSpec"] for t in call["toolConfig"]["tools"] if "toolSpec" in t}


def test_analytical_tools_are_offered_upload_is_not(client, fake):
    bed = fake([_text("Hi.")])
    _ask(client)
    offered = _offered(bed.calls[0])
    assert {"protection_progress", "country_drivers", "rank_priorities", "species_in_area"} <= set(offered)
    assert "upload_geojson" not in offered and chat.EXCLUDED_TOOLS == {"upload_geojson"}
    rank = offered["rank_priorities"]["inputSchema"]["json"]["properties"]["limit"]
    assert rank["maximum"] == chat.CHAT_LIMITS["rank_priorities"] == rank["default"]
    species = offered["species_in_area"]["inputSchema"]["json"]["properties"]
    assert "geojson" not in species and {"place_id", "site_id"} <= set(species)


def test_progress_question_calls_protection_progress(client, fake):
    bed = fake([
        _uses(("search_places", {"q": "Aaaland"})),
        _uses(("protection_progress", {"place_ids": ["country:AAA"], "from_year": 2010})),
        _text("Aaaland: from 1.0% in 2010 to 25% today, +24 points (WDPA)."),
    ])
    body = _ask(client, "How has Aaaland's protected share changed since 2010?").json()
    assert [t["name"] for t in body["tools"]] == ["search_places", "protection_progress"]
    assert all(t["ok"] for t in body["tools"])
    res = _results(bed.calls[2])[0]
    assert res["status"] == "success"
    out = res["content"][0]["json"]                                 # the real MCP tool's answer
    assert out["first_year"] == 2010 and out["target"] == {"share": 0.3, "year": 2030}
    for s in out["series"]:
        assert "times_faster_needed" not in (s.get("pace") or {})   # never "N times faster"


def test_rank_priorities_is_capped_and_compacted(client, fake):
    bed = fake([_uses(("rank_priorities", {"limit": 200})), _text("Screening only.")])
    _ask(client, "Which candidate areas rank highest?")
    res = _results(bed.calls[1])[0]
    assert res["status"] == "success"
    out = res["content"][0]["json"]
    assert out["limit"] <= chat.CHAT_LIMITS["rank_priorities"]
    assert len(out["rows"]) <= chat.CHAT_LIMITS["rank_priorities"]
    for row in out["rows"]:
        assert "bbox" not in row and "place_ids" not in row
        assert {"rank", "score", "name"} <= set(row)


def test_species_in_area_drawn_polygon_is_refused_in_the_chat(client, fake):
    bed = fake([_uses(("species_in_area", {"geojson": "drawn_area"})), _text("Use the area card.")])
    body = _ask(client, "Which species live in my area?").json()
    assert body["tools"] == [{"name": "species_in_area", "ok": False}]
    res = _results(bed.calls[1])[0]
    assert res["status"] == "error" and "analyze_area" in res["content"][0]["text"]


def test_compact_result_keeps_values():
    rank = {"release": "r", "total": 3, "presets": {"balanced": {"label": "Balanced 30×30", "desc": "x"}},
            "datasets": [{"id": "protection_gap", "pillar": "wildlife", "label": "Unprotected share"}],
            "rows": [{"id": "kba:1", "name": "A", "rank": 1, "score": 0.85, "bbox": [0, 0, 1, 1],
                      "places": [{"place_id": "country:GRL", "name": "Greenland"}],
                      "governance": {"label": "Denmark", "band": "High", "wgi_rl": 2.01, "countries": [{}]},
                      "pillars": {"wildlife": {"score": 0.8, "datasets_used": 2, "note": "based on 2 of 3 datasets"}}}]}
    out = chat.compact_result("rank_priorities", rank)
    assert out["presets"] == {"balanced": "Balanced 30×30"}
    assert out["datasets"] == {"protection_gap": "Unprotected share (wildlife)"}
    row = out["rows"][0]
    assert row["score"] == 0.85 and row["places"] == ["Greenland"] and "bbox" not in row
    assert row["governance"]["wgi_rl"] == 2.01 and "countries" not in row["governance"]
    assert row["pillars"] == {"wildlife": {"score": 0.8, "note": "based on 2 of 3 datasets"}}
    species = {"groups_meta": [1], "recorded": {"species_count": 9, "items": [
        {"scientific_name": "X", "photo": None, "obis_url": "u", "redlist_category": "VU"}]},
        "known_for": {"species": [{"scientific_name": f"S{i}"} for i in range(40)]}}
    sp = chat.compact_result("species_in_area", species)
    assert "groups_meta" not in sp and sp["recorded"]["species_count"] == 9
    assert sp["recorded"]["items"] == [{"scientific_name": "X", "redlist_category": "VU"}]
    assert len(sp["known_for"]["species"]) == chat.KNOWN_FOR_MAX and sp["known_for"]["species_total"] == 40
    assert chat.compact_result("get_indicators", rank) is rank


@pytest.mark.parametrize("text,tools,issue", [
    ("Portugal needs to go 338 times faster to reach 30%.", {"protection_progress"}, "times_faster"),
    ("A 12-fold increase in pace is needed.", {"country_drivers"}, "times_faster"),
    ("Il faudrait aller 12 fois plus vite pour atteindre 30 %.", {"protection_progress"}, "times_faster"),
    ("+3.8 points since 2010; 6.4 points a year are needed for 30%.", {"protection_progress"}, None),
    ("Portugal needs to go 338 times faster.", {"get_indicators"}, None),  # only after the progress tools
    ("I recommend protecting the Reykjanes Ridge ISRA first.", {"rank_priorities"}, "advice"),
    ("This site should be protected.", {"rank_priorities"}, "advice"),
    ("Je recommande de protéger ce site en priorité.", {"rank_priorities"}, "advice"),
    ("Ce site devrait être protégé.", {"rank_priorities"}, "advice"),
    ("Ce site mérite d'être protégé.", {"rank_priorities"}, "advice"),
    ("It ranks 1st in this screening (Balanced weights).", {"rank_priorities"}, None),
    ("Il est 1er dans ce classement indicatif (pondération équilibrée).", {"rank_priorities"}, None),
    ("This site should be protected.", {"get_gaps"}, None),
])
def test_wording_issue(text, tools, issue):
    assert chat.wording_issue(text, tools) == issue


def test_times_faster_reply_is_rewritten_once(client, fake):
    bed = fake([
        _uses(("protection_progress", {"place_ids": ["country:AAA"]})),
        _text("Aaaland must go 40 times faster."),
        _text("Aaaland gains 0.2 points a year; 3 points a year are needed to reach 30%."),
    ])
    body = _ask(client, "Is Aaaland on track for 30%?").json()
    assert body["answer"].startswith("Aaaland gains 0.2 points a year")
    last = bed.calls[-1]["messages"]
    assert last[-1] == {"role": "user", "content": [{"text": chat.wording_note("times_faster")}]}
    assert len(bed.calls) == 3


def test_advice_reply_is_rewritten_only_once(client, fake):
    bed = fake([
        _uses(("rank_priorities", {})),
        _text("You should protect it: it must be protected."),
        _text("It must be protected."),
    ])
    body = _ask(client, "Which area ranks first?").json()
    assert body["answer"] == "It must be protected."     # one rewrite request, then the model's reply
    assert len(bed.calls) == 3

"""Replay cache for typical chat questions (eval 2026-12-06c, ADR 0011, chat-contract.md)
and how-to questions that never change the map."""
from __future__ import annotations

import asyncio

import pytest

from backend.api import chat, chat_cache

from .test_chat import _ask, _stream, _text, _uses, fake  # noqa: F401 - fake is a fixture

ZOOM = [
    _uses(("search_places", {"q": "Aaaland"})),
    _uses(("move_map", {"place_ids": ["country:AAA"]})),
    _text("Zoomed to Aaaland."),
]


@pytest.fixture
def cache_on(monkeypatch):
    monkeypatch.setenv("CHAT_ANSWER_CACHE", "1")
    chat_cache.CACHE.reset()
    yield chat_cache.CACHE
    chat_cache.CACHE.reset()


def test_second_ask_is_replayed_without_a_model_call(client, fake, cache_on):  # noqa: F811
    bed = fake(list(ZOOM))
    first = _ask(client, "Zoom to Aaaland").json()
    assert len(bed.calls) == 3
    r = _ask(client, "  zoom to aaaland? ")                 # case, spaces, punctuation do not matter
    assert r.status_code == 200 and r.json() == first
    assert len(bed.calls) == 3 and cache_on.hits == 1


def test_replay_streams_actions_then_done(client, fake, cache_on):  # noqa: F811
    fake(list(ZOOM))
    _ask(client, "Zoom to Aaaland")
    r, events = _stream(client, "Zoom to Aaaland")
    assert r.headers["content-type"].startswith("application/x-ndjson")
    assert [e["type"] for e in events] == ["action", "done"]
    assert events[0]["action"] == {"type": "move_map", "place_ids": ["country:AAA"]}
    assert events[1]["answer"] == "Zoomed to Aaaland."


def test_streamed_answers_are_stored_too(client, fake, cache_on):  # noqa: F811
    bed = fake(list(ZOOM))
    _stream(client, "Zoom to Aaaland")
    assert _ask(client, "Zoom to Aaaland").json()["answer"] == "Zoomed to Aaaland."
    assert len(bed.calls) == 3


def test_self_contained_question_replays_on_another_page(client, fake, cache_on):  # noqa: F811
    bed = fake(list(ZOOM))
    _ask(client, "Zoom to Aaaland")
    r = _ask(client, "Zoom to Aaaland", context={"places": ["country:BBB"], "layers": ["mpa"]})
    assert r.json()["answer"] == "Zoomed to Aaaland." and len(bed.calls) == 3


@pytest.mark.parametrize("question", ["tell me about this region", "what is protected there", "is it in a gap"])
def test_questions_about_the_page_replay_only_on_the_same_page(client, fake, cache_on, question):  # noqa: F811
    bed = fake([_text("One."), _text("Two."), _text("Three.")])
    ctx = {"places": ["country:AAA"]}
    assert _ask(client, question, context=ctx).json()["answer"] == "One."
    assert _ask(client, question, context=ctx).json()["answer"] == "One."          # same page: replay
    assert _ask(client, question, context={"places": ["country:BBB"]}).json()["answer"] == "Two."
    assert len(bed.calls) == 2


def test_answer_that_used_the_selected_place_is_not_replayed_elsewhere(client, fake, cache_on):  # noqa: F811
    bed = fake([
        _uses(("get_gaps", {"place_ids": ["country:AAA"]})), _text("Aaaland has 3 gaps."),
        _text("Fresh answer."),
    ])
    _ask(client, "How many protection gaps are there", context={"places": ["country:AAA"]})
    r = _ask(client, "How many protection gaps are there", context={"places": ["country:BBB"]})
    assert r.json()["answer"] == "Fresh answer." and len(bed.calls) == 3


def test_earlier_chat_is_part_of_the_exact_key(client, fake, cache_on):  # noqa: F811
    bed = fake([_text("A."), _text("B.")])
    _ask(client, "What does that mean")
    msgs = [{"role": "user", "content": "Hi"}, {"role": "assistant", "content": "Hello."},
            {"role": "user", "content": "What does that mean"}]
    r = client.post("/api/chat", json={"messages": msgs})
    assert r.json()["answer"] == "B." and len(bed.calls) == 2


def test_map_not_changed_replies_are_not_kept(client, fake, cache_on):  # noqa: F811
    bed = fake([_text("I've zoomed to Aaaland."), _text("I've zoomed to Aaaland."), _text("I've zoomed to Aaaland."),
                _text("Hi.")])
    first = _ask(client, "Zoom to Aaaland please").json()
    assert first["answer"].endswith(chat.NOT_CHANGED_NOTE)
    n = len(bed.calls)
    _ask(client, "Zoom to Aaaland please")
    assert len(bed.calls) > n                                     # asked the model again


def test_errors_are_not_cached(client, fake, cache_on):  # noqa: F811
    from .test_chat import _client_error
    err = _client_error("ThrottlingException")
    bed = fake([err, _client_error("ThrottlingException"), _text("Now it works.")])
    assert _ask(client, "How protected is Aaaland").status_code == 503
    assert _ask(client, "How protected is Aaaland").json()["answer"] == "Now it works." and len(bed.calls) == 3


def test_cache_off_by_env(client, fake, cache_on, monkeypatch):  # noqa: F811
    monkeypatch.setenv("CHAT_ANSWER_CACHE", "0")
    bed = fake([_text("A."), _text("B.")])
    _ask(client, "How protected is Aaaland")
    assert _ask(client, "How protected is Aaaland").json()["answer"] == "B." and len(bed.calls) == 2


def test_a_new_release_starts_empty(client, fake, cache_on, monkeypatch):  # noqa: F811
    bed = fake([_text("A."), _text("B.")])
    _ask(client, "How protected is Aaaland")
    monkeypatch.setattr(chat, "_cache_scope", lambda: "other-release|m")
    assert _ask(client, "How protected is Aaaland").json()["answer"] == "B." and len(bed.calls) == 2


def test_rate_limit_still_applies_to_replays(client, fake, cache_on):  # noqa: F811
    fake(list(ZOOM))
    codes = [_ask(client, "Zoom to Aaaland").status_code for _ in range(11)]
    assert codes[:10] == [200] * 10 and codes[10] == 429


def test_lru_bound_and_ttl():
    c = chat_cache.ChatCache(max_entries=2, ttl_s=60)
    reply = {"answer": "x", "actions": [], "tools": []}
    for q in ("zoom to aaaland", "zoom to bbbland"):  # each stores an exact and a question entry
        c.put("s", [{"role": "user", "content": q}], None, reply, [], [])
    assert len(c) == 2
    assert c.get("s", [{"role": "user", "content": "zoom to aaaland"}], None) is None
    c.ttl_s = -1
    assert c.get("s", [{"role": "user", "content": "zoom to bbbland"}], None) is None


@pytest.mark.parametrize("q,ok", [
    ("how do I filter by country?", True),
    ("Zoom to the Great Barrier Reef Marine Park", True),
    ("show unprotected KBAs in Fiji", True),
    ("tell me about this region", False),
    ("zoom in", False),                       # too short to mean the same everywhere
    ("show it on the map", False),
    ("Also turn on KBAs", False),
])
def test_self_contained(q, ok):
    assert chat_cache.self_contained(q) is ok


def test_warm_up_asks_the_typical_questions_once(fake, cache_on, monkeypatch):  # noqa: F811
    bed = fake([])                                    # every call answers "done"
    monkeypatch.setattr(chat_cache, "WARM_QUESTIONS", ("How protected is Aaaland", "how do I filter by country?"))
    monkeypatch.setattr(chat_cache, "region_questions", lambda: [])
    assert asyncio.run(chat_cache.warm(delay_s=0)) == 2
    assert len(bed.calls) == 2
    scope = chat._cache_scope()
    hit = cache_on.get(scope, [{"role": "user", "content": "how protected is aaaland?"}], {"places": ["country:BBB"]})
    assert hit and hit[0] == "question"


def test_warm_up_without_bedrock_does_nothing(cache_on, monkeypatch):
    def no_client():
        raise chat._unavailable("no credentials")
    monkeypatch.setattr(chat, "get_client", no_client)
    assert asyncio.run(chat_cache.warm(delay_s=0)) == 0 and len(cache_on) == 0


# -- how-to questions never change the map (eval 2026-12-06c chat-help-agent t1) -------------
def test_how_to_question_gets_no_ui_tools(client, fake):  # noqa: F811
    bed = fake([_text('Type a country in "Search places" and pick it.')])
    msgs = [{"role": "user", "content": "zoom to New Caledonia"}, {"role": "assistant", "content": "Zoomed."},
            {"role": "user", "content": "how do I filter by country?"}]
    r = client.post("/api/chat", json={"messages": msgs})
    assert r.status_code == 200 and r.json()["actions"] == []
    names = {t["toolSpec"]["name"] for t in bed.calls[0]["toolConfig"]["tools"] if "toolSpec" in t}
    assert not names & set(chat.UI_TOOLS) and "get_how_to" in names
    assert any(b.get("text") == chat.HOW_TO_NOTE for b in bed.calls[0]["system"])


def test_change_request_still_gets_ui_tools(client, fake):  # noqa: F811
    bed = fake(list(ZOOM))
    _ask(client, "Zoom to Aaaland")
    names = {t["toolSpec"]["name"] for t in bed.calls[0]["toolConfig"]["tools"] if "toolSpec" in t}
    assert set(chat.UI_TOOLS) <= names
    assert all(b.get("text") != chat.HOW_TO_NOTE for b in bed.calls[0]["system"])


def test_region_shortcuts_match_the_frontend():
    import re
    from pathlib import Path
    src = (Path(__file__).resolve().parents[2] / "frontend/src/search.ts").read_text(encoding="utf-8")
    labels = re.search(r"QUICK_REGIONS = \[([^\]]*)\]", src).group(1)
    assert tuple(re.findall(r'"([^"]+)"', labels)) == chat_cache.QUICK_REGIONS


def test_region_questions_name_the_places_the_page_shows():
    # The mock-free test release: every shortcut that exists gets one question.
    qs = chat_cache.region_questions()
    assert qs and all(q.startswith("How protected is ") and q.endswith("?") for q in qs)


def test_warm_up_includes_the_region_questions(fake, cache_on, monkeypatch):  # noqa: F811
    bed = fake([])
    monkeypatch.setattr(chat_cache, "WARM_QUESTIONS", ())
    monkeypatch.setattr(chat_cache, "region_questions", lambda: ["How protected is Coral Sea?"])
    assert asyncio.run(chat_cache.warm(delay_s=0)) == 1 and len(bed.calls) == 1
    hit = cache_on.get(chat._cache_scope(), [{"role": "user", "content": "How protected is Coral Sea?"}],
                       {"places": ["iho:coral-sea"]})
    assert hit and hit[0] == "question"

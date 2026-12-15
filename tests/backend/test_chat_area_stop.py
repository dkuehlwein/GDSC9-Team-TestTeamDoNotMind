"""Partner theme 5 (docs/wiki/partner-themes.md PT-5.1, PT-5.3): the v2 chat sends the user's
drawn area by reference, and a request the browser stops ends the agent (no more model calls)."""
from __future__ import annotations

import json
import time

import anyio
import pytest

from backend.api import chat, chat_cache

from .test_chat import _ask, _results, _stream, _text, _uses, fake  # noqa: F401 - fake is a fixture

SQUARE = {"type": "FeatureCollection", "features": [{"type": "Feature", "properties": {"name": "My reserve"},
          "geometry": {"type": "Polygon", "coordinates": [[[1, 1], [2, 1], [2, 2], [1, 2], [1, 1]]]}}]}
AREA = {"area": {"name": "My reserve", "bbox": [1, 1, 2, 2], "geojson": SQUARE}}


def test_area_reaches_the_model_by_reference_and_the_tool_gets_the_shape(client, fake, monkeypatch):
    seen = []
    real = chat.run_data_tool

    async def spy(name, args):
        seen.append((name, args))
        return await real(name, args)

    monkeypatch.setattr(chat, "run_data_tool", spy)
    bed = fake([_uses(("analyze_area", {"geojson": "drawn_area"})), _text("Your area: ...")])
    r = _ask(client, "What if we protect my area?", context=AREA)
    assert r.status_code == 200, r.text
    system = bed.calls[0]["system"][-1]["text"]
    assert "My reserve" in system and '"drawn_area"' in system
    assert "coordinates" not in system                        # the shape costs no prompt tokens
    assert seen == [("analyze_area", {"geojson": SQUARE})]   # the server put in the real shape
    assert r.json()["tools"][0]["name"] == "analyze_area"
    assert _results(bed.calls[1])[0]["status"] in ("success", "error")  # a real tool result went back


def test_ref_form_is_accepted_too():
    ctx = chat.ChatContext.model_validate(AREA)
    args, err = chat.with_area({"geojson": {"ref": "drawn_area"}, "include_territories": False}, ctx)
    assert err is None and args == {"geojson": SQUARE, "include_territories": False}
    assert chat.with_area({"geojson": SQUARE}, None) == ({"geojson": SQUARE}, None)  # a literal shape is untouched


def test_reference_without_an_area_is_a_tool_error(client, fake):
    bed = fake([_uses(("analyze_area", {"geojson": "drawn_area"})), _text("No area selected.")])
    r = _ask(client, "Analyse my area", context={"places": ["country:AAA"]})
    assert r.status_code == 200
    res = _results(bed.calls[1])[0]
    assert res["status"] == "error" and "No drawn area" in json.dumps(res)
    assert r.json()["tools"] == [{"name": "analyze_area", "ok": False}]


def test_area_without_shape_says_it_was_too_large(client, fake):
    bed = fake([_text("Too large.")])
    _ask(client, "What about my area?", context={"area": {"name": "Big", "bbox": [0, 0, 10, 10]}})
    assert "too large" in bed.calls[0]["system"][-1]["text"]


def test_oversized_area_is_a_400(client, fake):
    fake([])
    ring = [[i / 1000, (i % 7) / 1000] for i in range(40000)] + [[0, 0]]
    big = {"type": "Polygon", "coordinates": [ring]}
    r = _ask(client, "Hello there friend", context={"area": {"name": "x", "geojson": big}})
    assert r.status_code == 400 and r.json()["error"]["code"] == "bad_request"


def test_cache_keys_on_a_digest_and_never_replays_an_area_answer_elsewhere(client, fake, monkeypatch):
    monkeypatch.setenv("CHAT_ANSWER_CACHE", "1")
    chat_cache.CACHE.reset()
    try:
        bed = fake([_uses(("analyze_area", {"geojson": "drawn_area"})), _text("Area answer."),
                    _text("Fresh answer.")])
        q = "What would protecting the proposed reserve add"
        assert _ask(client, q, context=AREA).json()["answer"] == "Area answer."
        assert all("coordinates" not in k for k in chat_cache.CACHE._data)    # digest, not the shape
        assert _ask(client, q, context=AREA).json()["answer"] == "Area answer."  # same area: replay
        assert _ask(client, q).json()["answer"] == "Fresh answer."              # no area: asked again
        assert len(bed.calls) == 3
    finally:
        chat_cache.CACHE.reset()


# -- Stop (PT-5.3) ----------------------------------------------------------------------------
def test_until_disconnect_returns_the_result_when_nobody_leaves():
    async def receive():
        await anyio.sleep(10)
        return {"type": "http.disconnect"}

    async def work():
        return 42

    assert anyio.run(chat.until_disconnect, receive, work) == 42


def test_until_disconnect_reraises_work_errors():
    async def receive():
        await anyio.sleep(10)
        return {"type": "http.disconnect"}

    async def work():
        raise chat._timeout("x")

    with pytest.raises(chat.ChatError):
        anyio.run(chat.until_disconnect, receive, work)


@pytest.mark.parametrize("stream", [False, True])
def test_stopped_request_ends_the_agent(fake, stream):
    """The browser aborts while the model is thinking: the request ends at once, no further model
    call is made and nothing is cached."""
    from backend.api.main import app

    def slow(_kwargs):
        time.sleep(0.6)
        return _uses(("get_indicators", {"place_ids": ["country:AAA"]}))

    bed = fake([slow, _text("never")])
    body = json.dumps({"messages": [{"role": "user", "content": "How protected is Aaaland?"}]}).encode()
    sent: list[dict] = []

    async def run():
        msgs = [{"type": "http.request", "body": body, "more_body": False}]

        async def receive():
            if msgs:
                return msgs.pop(0)
            await anyio.sleep(0.1)          # the user presses Stop
            return {"type": "http.disconnect"}

        async def send(m):
            sent.append(m)

        accept = b"application/x-ndjson, application/json" if stream else b"application/json"
        scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST",
                 "scheme": "http", "path": "/api/chat", "raw_path": b"/api/chat", "query_string": b"",
                 "root_path": "", "headers": [(b"content-type", b"application/json"), (b"accept", accept),
                                              (b"host", b"test")],
                 "client": ("127.0.0.1", 1), "server": ("test", 80)}
        t0 = time.monotonic()
        with anyio.fail_after(5):
            await app(scope, receive, send)
        return time.monotonic() - t0

    took = anyio.run(run)
    assert took < 0.5                                   # did not wait for the slow model call
    time.sleep(0.7)                                     # let the abandoned call finish
    assert len(bed.calls) == 1                          # and no second model call was made
    bodies = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    assert b'"done"' not in bodies and b"never" not in bodies

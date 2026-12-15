"""How-to help (eval 2026-12-02 #5): one source (ocean_core/howto.py) for GET /api/help `how_to`,
MCP get_how_to, /llms.txt, the mock and the chat; the steps name controls the page really has."""
from __future__ import annotations

import json
import re
from pathlib import Path

from backend.api import chat
from ocean_core.howto import how_to

from .test_chat import _ask, _results, _text, _uses, fake  # noqa: F401 - fake is a fixture
from .test_week4_ux import _call

ROOT = Path(__file__).resolve().parents[2]


def test_help_mcp_and_llms_txt_share_the_how_to(client):
    guides = how_to()
    assert {g["id"] for g in guides} >= {"compare_places", "layers", "gaps", "export", "upload", "draw_area"}
    assert all(g["task"] and g["steps"] for g in guides)
    assert client.get("/api/help").json()["how_to"] == guides
    res = _call(client, "get_how_to", {})
    assert not res.get("isError") and res["structuredContent"]["how_to"] == guides
    txt = client.get("/llms.txt").text
    assert "## Using the web map" in txt
    for g in guides:
        assert f"- {g['task']}: {' '.join(g['steps'])}" in txt


def test_mock_fixture_matches_the_source():
    fixture = json.loads((ROOT / "frontend/mock/fixtures/how_to.json").read_text(encoding="utf-8"))
    assert fixture == how_to(), "regenerate frontend/mock/fixtures/how_to.json from ocean_core.howto"


def test_quoted_controls_exist_in_the_page():
    """Every control named in quotes is a label in the page or its scripts, so the chat never
    points people to a button that does not exist."""
    v1_html = ROOT / "frontend/v1/index.html"
    src = v1_html.read_text(encoding="utf-8") + "".join(
        p.read_text(encoding="utf-8") for p in sorted((ROOT / "frontend/src").glob("*.ts")))
    quoted = {q for g in how_to() for s in g["steps"] for q in re.findall(r'"([^"]+)"', s)}
    assert {"+ Add", "Compare", "only", "Overlap only", "CSV", "Link"} <= quoted
    missing = [q for q in sorted(quoted) if q not in src]
    assert not missing, f"how-to names controls the page does not have: {missing}"


def test_chat_answers_how_to_from_get_how_to(client, fake):  # noqa: F811
    bed = fake([
        _uses(("get_how_to", {})),
        _text('Pick the first country, then press "+ Add" next to the second. The "Compare" table lists both.'),
    ])
    r = _ask(client, "How do I compare two countries?")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["tools"] == [{"name": "get_how_to", "ok": True}] and body["actions"] == []
    assert '"+ Add"' in body["answer"]
    first, second = bed.calls
    assert "toolChoice" not in first["toolConfig"]            # a how-to question is not a map change
    assert "get_how_to" in first["system"][0]["text"]
    assert "get_how_to" in {t["toolSpec"]["name"] for t in first["toolConfig"]["tools"] if "toolSpec" in t}
    res = _results(second)[0]
    assert res["status"] == "success"
    compare = next(g for g in res["content"][0]["json"]["how_to"] if g["id"] == "compare_places")
    assert any('"+ Add"' in s for s in compare["steps"])       # the real control names reach the model
    assert len(bed.calls) == 2 and chat.wants_map_change("How do I compare two countries?") is False

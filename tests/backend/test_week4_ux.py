"""Week-4 UX items: glossary, named custom region, site search / zoom, map camera in links.

Run against the synthetic release (fixtures/make_fixture.py). Every feature is checked on
REST and MCP (capability parity), plus the chat action validators that drive the UI.
"""
from __future__ import annotations

from urllib.parse import parse_qs, urlparse

import pytest

from backend.api import chat

MCP_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
GLOSSARY_IDS = {"eez", "iho", "un_region", "mpa", "oecm", "mpatlas_levels", "ebsa", "imma", "kba", "isra",
                "gap", "should_be_protected", "pressure"}


def _call(client, name, arguments):
    r = client.post("/mcp", headers=MCP_HEADERS, json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                                      "params": {"name": name, "arguments": arguments}})
    assert r.status_code == 200, r.text
    return r.json()["result"]


def _strip(x):
    """REST responses fill optional fields with null; MCP returns them as the core built them."""
    if isinstance(x, dict):
        return {k: _strip(v) for k, v in x.items() if v is not None and v != []}
    if isinstance(x, list):
        return [_strip(v) for v in x]
    return x


def _qs(url: str) -> dict:
    return {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}


# -- 1. glossary -----------------------------------------------------------------------------
def test_glossary_in_help_has_every_term(client):
    g = client.get("/api/help").json()["glossary"]
    ids = [e["id"] for e in g]
    assert GLOSSARY_IDS <= set(ids) and len(ids) == len(set(ids))
    assert all(e["term"] and e["text"] for e in g)
    by = {e["id"]: e for e in g}
    assert "not available yet" in by["pressure"]["text"]
    assert by["should_be_protected"]["term"] == "Should be protected"
    assert "0.1%" in by["gap"]["text"]


def test_dataset_terms_use_the_dataset_description(client, rel):
    """One source of truth: a dataset term reads like the dataset's own description."""
    g = {e["id"]: e for e in client.get("/api/help").json()["glossary"]}
    for d in rel.datasets:
        desc = d.get("description")
        hit = [e for e in g.values() if e.get("dataset_id") == d["dataset_id"]]
        if desc and hit:
            assert hit[0]["text"].startswith(desc)


def test_glossary_same_on_mcp_and_llms_txt(client):
    rest = client.get("/api/help").json()["glossary"]
    res = _call(client, "get_glossary", {})
    assert not res.get("isError") and _strip(res["structuredContent"]["glossary"]) == _strip(rest)
    txt = client.get("/llms.txt").text
    assert "## Glossary" in txt
    for e in rest:
        assert f"- {e['term']}: {e['text']}" in txt


# -- 2. named custom region ------------------------------------------------------------------
def test_move_map_name_labels_a_group():
    out = chat.validate_move_map({"place_ids": ["country:AAA", "country:BBB"], "name": "  My\tregion  "})
    assert out == {"type": "move_map", "place_ids": ["country:AAA", "country:BBB"], "name": "My region"}
    with pytest.raises(chat.ActionError, match="give place_ids"):
        chat.validate_move_map({"name": "Pacific region"})
    with pytest.raises(chat.ActionError):
        chat.validate_move_map({"place_ids": ["country:AAA"], "name": "x" * 61})


def test_system_prompt_has_the_pacific_example():
    assert "Fiji, Papua New Guinea and the Solomon Islands" in chat.SYSTEM_PROMPT
    spec = {s["toolSpec"]["name"]: s for s in chat.ui_tool_specs()}["move_map"]
    assert {"name", "site"} <= set(spec["toolSpec"]["inputSchema"]["json"]["properties"])


def test_map_link_group_rest_and_mcp(client):
    url = client.get("/api/map-link", params={"place_id": ["country:AAA", "country:BBB"], "group": "My region"}).json()["url"]
    q = _qs(url)
    assert q["place"] == "country:AAA,country:BBB" and q["group"] == "My region"
    m = _call(client, "map_link", {"place_ids": ["country:AAA", "country:BBB"], "group": "My region"})
    assert _qs(m["structuredContent"]["url"]) == q
    assert client.get("/api/map-link", params={"group": "alone"}).status_code == 400


def test_chat_context_accepts_group_and_site():
    ctx = chat.ChatContext(places=["country:AAA"], group="My region", site="ebsa:ebsa:e1")
    assert ctx.group == "My region" and ctx.site == "ebsa:ebsa:e1"


# -- 3. search sites / zoom to a site --------------------------------------------------------
def test_search_sites_important_and_mpa(client):
    r = client.get("/api/sites", params={"q": "gap bank"}).json()
    assert r["sites"][0]["dataset"] == "ebsa" and r["sites"][0]["id"] == "ebsa:e1"
    r = client.get("/api/sites", params={"q": "aaa", "dataset": "wdpa-mpa"}).json()
    names = [s["name"] for s in r["sites"]]
    assert names[0] == "Aaa Marine Park" and all(s["dataset"] == "wdpa-mpa" for s in r["sites"])
    assert {"wdpa-mpa"} == set(r["datasets"])
    r = client.get("/api/sites", params={"q": "closure"}).json()
    assert {s["dataset"] for s in r["sites"]} == {"wdpa-oecm"} and r["total"] == 2
    assert client.get("/api/sites", params={"q": "x"}).status_code in (400, 422)
    assert client.get("/api/sites", params={"q": "aa", "dataset": "gfw"}).status_code == 400


def test_search_sites_drops_generic_words_when_nothing_matches(client):
    # Eval 2026-12-06b: "Great Barrier Reef Marine Park" found nothing; WDPA says "Great Barrier Reef".
    r = client.get("/api/sites", params={"q": "Gap Bank Marine Protected Area"}).json()
    assert r["sites"][0]["id"] == "ebsa:e1" and r["matched_without_generic_words"] == "gap bank"
    r = client.get("/api/sites", params={"q": "gap bank"}).json()
    assert r.get("matched_without_generic_words") is None       # only when the full query found nothing
    r = client.get("/api/sites", params={"q": "zzzz marine park"}).json()
    assert r["total"] == 0 and r.get("matched_without_generic_words") is None


def test_search_sites_second_try_drops_foreign_words_and_place(client):
    # Eval 2026-12-07c: "Parc National de Taza MPA in Algeria" found nothing; the site is "Taza".
    for q in ("Parc National de Gap Bank MPA in Algeria", "Parque Nacional de Gap Bank", "Gap Bank Marine Park in France"):
        r = client.get("/api/sites", params={"q": q}).json()
        assert r["sites"][0]["id"] == "ebsa:e1" and r["matched_without_generic_words"] == "gap bank", q
    # The first try still wins when it matches: its result is unchanged.
    r = client.get("/api/sites", params={"q": "Gap Bank Marine Protected Area"}).json()
    assert r["matched_without_generic_words"] == "gap bank"
    r = client.get("/api/sites", params={"q": "parc de la zzzz in france"}).json()
    assert r["total"] == 0 and r.get("matched_without_generic_words") is None


def test_search_sites_mcp_parity(client):
    rest = client.get("/api/sites", params={"q": "reserve"}).json()
    m = _call(client, "search_sites", {"q": "reserve"})
    assert not m.get("isError") and _strip(m["structuredContent"]) == _strip(rest)


def test_mpa_opens_like_a_site(client):
    s = client.get("/api/sites/wdpa-mpa/wdpa:1").json()
    assert s["name"] == "Aaa Marine Park" and s["bbox"] and s["places"][0]["id"] == "country:AAA"
    # an MPA is itself protected: the gap fields are null and say why (kind), never "some protection"
    assert s["kind"] == "protected" and s["is_gap"] is None and s["protected_share"] is None
    assert client.get("/api/sites/wdpa-mpa/wdpa:999").status_code == 404
    # The map's "Inspect site details" asks with the bare WDPA id under the layer (?site=wdpa-mpa:1)
    assert client.get("/api/sites/wdpa-mpa/1").json()["name"] == "Aaa Marine Park"


def test_move_map_site():
    out = chat.validate_move_map({"site": {"dataset": "wdpa-mpa", "id": "wdpa:1"}})
    assert out == {"type": "move_map", "site": {"dataset": "wdpa-mpa", "id": "wdpa:1", "name": "Aaa Marine Park"}}
    with pytest.raises(chat.ActionError, match="search_sites"):
        chat.validate_move_map({"site": {"dataset": "ebsa", "id": "nope"}})
    with pytest.raises(chat.ActionError):
        chat.validate_move_map({"site": "ebsa:e1"})


def test_map_link_gaptypes_site_terr(client):
    q = _qs(client.get("/api/map-link", params={"place_id": "country:AAA", "gaptypes": "ebsa", "terr": "false",
                                                "site": "ebsa:ebsa:e1"}).json()["url"])
    assert q == {"place": "country:AAA", "gaptypes": "ebsa", "terr": "0", "site": "ebsa:ebsa:e1"}
    m = _call(client, "map_link", {"place_ids": ["country:AAA"], "gaptypes": ["ebsa"], "terr": False, "site": "ebsa:ebsa:e1"})
    assert _qs(m["structuredContent"]["url"]) == q
    assert client.get("/api/map-link", params={"gaptypes": "wdpa-mpa"}).status_code == 400
    assert client.get("/api/map-link", params={"site": "ebsa:nope"}).status_code == 404


# -- 4. map camera in the link ---------------------------------------------------------------
def test_map_link_camera(client):
    q = _qs(client.get("/api/map-link", params={"center": "150,-15", "zoom": 4}).json()["url"])
    assert q == {"at": "150.000,-15.000,4.00"}
    m = _call(client, "map_link", {"center": [150, -15], "zoom": 4})
    assert _qs(m["structuredContent"]["url"]) == q
    assert client.get("/api/map-link", params={"center": "150,-15"}).status_code == 400
    assert client.get("/api/map-link", params={"center": "200,0", "zoom": 3}).status_code == 400
    # 2026-12-03: a camera goes with a place too (the UI's ?at= wins over the place's fit).
    r = client.get("/api/map-link", params={"place_id": "country:AAA", "center": "1,1", "zoom": 3})
    assert r.status_code == 200
    assert _qs(r.json()["url"])["at"] == "1.000,1.000,3.00"


def test_system_prompt_says_highly_protected_is_a_share_of_the_whole_place():
    # Live check 2026-12-06: the chat wrote "9.9% protected. Of that, 9.4% is highly protected".
    # Since 2026-12-15 (scientific remediation) the strict share is over the whole place's sea area
    # (the old "assessed area" denominator was a country proxy), and no figure is typed in the prompt.
    p = chat.SYSTEM_PROMPT
    assert "pct_highly_protected is the share of the WHOLE place's sea area" in p
    assert 'Never write "of that, X% is highly protected"' in p
    assert "9.4%" not in p and "29% of the ocean" not in p

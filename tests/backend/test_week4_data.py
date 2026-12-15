"""Week-4 optional items 5-7 (2026-11-21): well protected sites (MPAtlas), where important-area
types overlap, and the "only the overlap" layer mode. Synthetic release: fixtures/make_fixture.py
(E2 is half mpatlas.full, E1 has none; both fully assessed)."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from backend.api import chat
from backend.api.mcp_server import TOOL_NAMES
from ocean_core.release import mpatlas_level

MCP_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


# -- item 5: well protected (MPAtlas fully/highly) ------------------------------------------
def test_mpatlas_level_rules():
    # no MPAtlas columns: not assessed, share null (never 0)
    assert mpatlas_level({"area_km2": 10.0}) == {"highly_protected_share": None, "mpatlas_coverage": None,
                                                 "mpatlas_level": "not_assessed", "well_protected": None}
    out = mpatlas_level({"area_km2": 10.0, "highly_protected_km2": 0.0, "mpatlas_assessed_km2": 0.0})
    assert out["mpatlas_level"] == "not_assessed" and out["highly_protected_share"] is None
    assert out["well_protected"] is None
    # partly assessed and below the threshold: cannot say "not well protected"
    out = mpatlas_level({"area_km2": 10.0, "highly_protected_km2": 1.0, "mpatlas_assessed_km2": 5.0})
    assert out["mpatlas_level"] == "partly_assessed" and out["well_protected"] is None
    assert out["highly_protected_share"] == 0.1 and out["mpatlas_coverage"] == 0.5
    # the whole-site share is a lower bound: >= 30% is well protected even if partly assessed
    out = mpatlas_level({"area_km2": 10.0, "highly_protected_km2": 4.0, "mpatlas_assessed_km2": 4.0})
    assert out["mpatlas_level"] == "well_protected" and out["well_protected"] is True
    # fully assessed, below the threshold
    out = mpatlas_level({"area_km2": 10.0, "highly_protected_km2": 2.9, "mpatlas_assessed_km2": 10.0})
    assert out["mpatlas_level"] == "not_well_protected" and out["well_protected"] is False
    # MPAtlas rated a part outside the countries it covers: coverage is at least that part
    out = mpatlas_level({"area_km2": 10.0, "highly_protected_km2": 1.0, "mpatlas_assessed_km2": 0.0})
    assert out["mpatlas_coverage"] == 0.1 and out["mpatlas_level"] == "partly_assessed"


def test_gaps_carry_mpatlas_level(client):
    b = client.get("/api/gaps", params={"place_id": "country:AAA"}).json()
    by = {s["feature_id"]: s for s in b["sites"]}
    assert by["ebsa:e2"]["mpatlas_level"] == "well_protected" and by["ebsa:e2"]["highly_protected_share"] == 0.5
    assert by["ebsa:e1"]["mpatlas_level"] == "not_well_protected" and by["ebsa:e1"]["well_protected"] is False
    assert b["level_counts"] == {"well_protected": 1, "not_well_protected": 1, "partly_assessed": 0,
                                 "not_assessed": 0}
    assert b["well_min_share"] == 0.3 and "MPAtlas" in b["well_protected_rule"]
    only = client.get("/api/gaps", params={"place_id": "country:AAA", "level": "well_protected"}).json()
    assert only["total"] == 1 and only["sites"][0]["feature_id"] == "ebsa:e2"
    # level= filters the list, not the counts: they still cover the whole scope
    assert only["level_counts"] == b["level_counts"]
    strict = client.get("/api/gaps", params={"place_id": "country:AAA", "well_min_share": 0.6}).json()
    assert strict["level_counts"]["well_protected"] == 0 and strict["level_counts"]["not_well_protected"] == 2
    bad = client.get("/api/gaps", params={"place_id": "country:AAA", "level": "great"})
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "unknown_level"


def test_site_and_well_protected_ids(client):
    s = client.get("/api/sites/ebsa/e2").json()
    assert s["mpatlas_level"] == "well_protected" and s["well_protected"] is True
    assert s["highly_protected_km2"] == 50.0 and s["mpatlas_coverage"] == 1.0
    assert client.get("/api/well-protected").json()["scope"]["place_ids"] == ["world"]  # default scope
    w = client.get("/api/well-protected", params={"place_id": "country:AAA"}).json()
    assert w["feature_ids"]["well_protected"] == ["ebsa:e2"]
    assert w["feature_ids"]["not_assessed"] == [] and w["level_counts"]["well_protected"] == 1
    assert "well_protected_whole_site" in w["caveats"]
    cav = client.get("/api/caveats").json()["caveats"]
    assert "not assessed" in cav["well_protected_whole_site"]


# -- item 6: where important-area types overlap ----------------------------------------------
def test_overlap_default_needs_two_types(client):
    """The fixture has one important dataset (EBSA): nothing to overlap, null not 0."""
    b = client.get("/api/overlap", params={"place_id": "country:AAA"}).json()
    assert b["status"] == "not_assessed" and b["overlap_km2"] is None
    assert "overlap_needs_two_types" in b["caveats"]


def test_overlap_by_dataset_and_category(client):
    # two protected datasets: grouped by dataset; MPA+OECM face of 50 km2 in unit 1
    b = client.get("/api/overlap", params={"place_id": "country:AAA", "layers": "wdpa-mpa,wdpa-oecm"}).json()
    assert b["group_by"] == "dataset" and [g["id"] for g in b["groups"]] == ["wdpa-mpa", "wdpa-oecm"]
    assert b["overlap_km2"] == 50.0 and b["status"] == "ok"
    # MPA (designated + proposed) and EBSA span two categories: grouped by category
    b = client.get("/api/overlap", params={"place_id": "country:AAA", "layers": "wdpa-mpa,ebsa"}).json()
    assert b["group_by"] == "category" and [g["id"] for g in b["groups"]] == ["protected", "important"]
    assert b["overlap_km2"] == 50.0 and b["union_km2"] == 500.0 and b["share_of_union"] == 0.1
    assert b["pairs"] == [{"groups": ["protected", "important"], "area_km2": 50.0}]
    assert "overlap_by_category" in b["caveats"]
    # all three: (MPA or OECM) and EBSA -> still the 50 km2 face (the OECM+MPAtlas face has no EBSA)
    b = client.get("/api/overlap", params={"place_id": "country:AAA", "layers": "wdpa-mpa,wdpa-oecm,ebsa",
                                           "mode": "all"}).json()
    assert b["mode"] == "all" and b["overlap_km2"] == 50.0


def test_overlap_null_when_no_layer_in_scope_and_errors(client):
    b = client.get("/api/overlap", params={"place_id": "eez:102", "layers": "wdpa-oecm,ebsa"}).json()
    assert b["status"] == "not_assessed" and b["overlap_km2"] is None and b["union_km2"] is None
    assert "no_overlap_layers_in_scope" in b["caveats"]
    r = client.get("/api/overlap", params={"place_id": "country:AAA", "layers": "ebsa"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "overlap_needs_two"
    r = client.get("/api/overlap", params={"place_id": "country:AAA", "layers": "ebsa,nope"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "unknown_layer"
    assert client.get("/api/overlap", params={"place_id": "country:AAA", "mode": "some"}).status_code in (400, 422)


# -- item 7 + parity: URL state from REST, MCP and chat -----------------------------------------
def test_map_link_views_and_layer_mode(client):
    u = client.get("/api/map-link", params={"view": "well-protected"}).json()["url"]
    assert "view=well-protected" in u
    u = client.get("/api/map-link", params={"layers": "wdpa-mpa,ebsa", "view": "overlap",
                                            "layer_mode": "overlap"}).json()["url"]
    assert "view=overlap" in u and "layermode=overlap" in u and "layers=wdpa-mpa,ebsa" in u
    assert "layermode" not in client.get("/api/map-link", params={"layer_mode": "stack"}).json()["url"]
    r = client.get("/api/map-link", params={"layer_mode": "mix"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "unknown_layer_mode"


def test_chat_set_filters_layer_mode_and_views(client):
    assert chat.validate_set_filters({"layermode": "overlap"}) == {"type": "set_filters", "layermode": "overlap"}
    assert chat.validate_set_filters({"view": "well-protected"})["view"] == "well-protected"
    assert chat.validate_set_filters({"view": "overlap"})["view"] == "overlap"
    with pytest.raises(chat.ActionError):
        chat.validate_set_filters({"layermode": "blend"})
    spec = next(t for t in chat.ui_tool_specs() if t["toolSpec"]["name"] == "set_filters")
    props = spec["toolSpec"]["inputSchema"]["json"]["properties"]
    assert props["layermode"]["enum"] == ["stack", "overlap"]
    assert {"well-protected", "overlap"} <= set(props["view"]["enum"])


def _rpc(client, method, params=None):
    r = client.post("/mcp", headers=MCP_HEADERS, json={"jsonrpc": "2.0", "id": 1, "method": method,
                                                       "params": params or {}})
    assert r.status_code == 200, r.text
    return r.json()


def test_mcp_overlap_and_levels(client):
    assert "get_overlap" in TOOL_NAMES
    tools = {t["name"] for t in _rpc(client, "tools/list")["result"]["tools"]}
    assert "get_overlap" in tools
    sc = _rpc(client, "tools/call", {"name": "get_overlap", "arguments": {
        "place_ids": ["country:AAA"], "layers": ["wdpa-mpa", "ebsa"]}})["result"]["structuredContent"]
    assert sc["overlap_km2"] == 50.0 and sc["group_by"] == "category"
    sc = _rpc(client, "tools/call", {"name": "get_gaps", "arguments": {
        "place_ids": ["country:AAA"], "level": "well_protected"}})["result"]["structuredContent"]
    assert sc["total"] == 1 and sc["sites"][0]["mpatlas_level"] == "well_protected"
    sc = _rpc(client, "tools/call", {"name": "map_link", "arguments": {
        "view": "overlap", "layer_mode": "overlap"}})["result"]["structuredContent"]
    assert "layermode=overlap" in sc["url"]


def test_llms_txt_names_new_routes(client):
    t = client.get("/llms.txt").text
    assert "/api/overlap" in t and "/api/well-protected" in t and "level=well_protected" in t
    assert "not_assessed" in t and "get_overlap" in t


# -- real release (skipped without it) ---------------------------------------------------------
_REPO_RELEASE = Path(__file__).resolve().parents[2] / "release"


@pytest.mark.skipif(not (_REPO_RELEASE / "tables" / "features_kba.parquet").exists(), reason="no real release")
def test_real_release_levels_and_overlap():
    import pyarrow.parquet as pq
    if "highly_protected_km2" not in pq.read_schema(_REPO_RELEASE / "tables" / "sites.parquet").names:
        pytest.skip("sites.parquet predates the MPAtlas columns")
    from ocean_core import get_release, reset
    from ocean_core.gaps import well_protected
    from ocean_core.overlap import compute_overlap
    prev = os.environ.pop("RELEASE_DIR", None)
    try:
        reset()
        rel = get_release()
        w = well_protected(rel)
        c = w["level_counts"]
        assert c["well_protected"] > 50 and c["not_assessed"] > 100 and sum(c.values()) == w["total"]
        # outside MPAtlas coverage (e.g. high-seas EBSAs) a site is never "not well protected"
        for s in rel.sites:
            if s["mpatlas_level"] == "not_well_protected":
                assert s["mpatlas_coverage"] >= 0.99
        o = compute_overlap(rel, ["world"])
        assert o["status"] == "ok" and o["group_by"] == "dataset"
        assert {g["id"] for g in o["groups"]} >= {"ebsa", "imma", "kba"}
        assert 0 < o["overlap_km2"] < o["union_km2"]
        assert abs(sum(o["by_count"].values()) - o["overlap_km2"]) < 1.0
    finally:
        if prev is not None:
            os.environ["RELEASE_DIR"] = prev
        reset()

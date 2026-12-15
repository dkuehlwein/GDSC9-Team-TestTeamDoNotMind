"""Contract v1 endpoints + the 2026-11-14 review fixes (backend worker).

Covers: the derived `world` place, place-detail territory info and label point, the
`did_you_mean` fuzzy search, STAC derived from datasets, /api/help, /api/caveats groups,
/api/sites, the /.well-known MCP discovery doc, the GET /mcp JSON 405, the compact /
inline_caveats / fields options, caching headers, and a GET of EVERY path advertised in
/llms.txt. The layers-honoured regression runs against the real release when present.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

import pytest


# -- derived world place -----------------------------------------------------
def test_world_place(client):
    d = client.get("/api/places/world").json()
    assert d["kind"] == "world" and d["name"] == "World ocean" and d["unit_count"] >= 3
    r = client.get("/api/indicators", params={"place_id": "world"})
    assert r.status_code == 200 and r.json()["scope"]["place_ids"] == ["world"]
    # a search for "world" / "global" finds it
    assert any(p["place_id"] == "world" for p in client.get("/api/places", params={"q": "world"}).json()["places"])


# -- place detail: territory info + label point ------------------------------
def test_place_detail_territory_info(client):
    d = client.get("/api/places/country:AAA").json()
    # AAA has territory TTT; with territories 1700, without 1200.
    assert d["territories_included"] is True
    assert d["area_km2_with_territories"] == 1700 and d["area_km2_without_territories"] == 1200
    assert d["area_km2"] == d["area_km2_with_territories"]
    assert d["sea_area_count"] >= 1
    assert "label_point" in d  # [lon, lat] or null when no per-unit bbox in this release
    # BBB (no territories) reports them not included
    assert client.get("/api/places/country:BBB").json()["territories_included"] is False


# -- fuzzy search + did_you_mean ---------------------------------------------
def test_search_fuzzy_and_did_you_mean(client):
    # a typo returns no exact places but suggests the closest
    body = client.get("/api/places", params={"q": "Bebelnd"}).json()
    assert body["places"] == []
    assert any(s["place_id"] == "country:BBB" for s in body["did_you_mean"])
    assert set(body["did_you_mean"][0]) == {"place_id", "kind", "name"}
    # an exact hit leaves did_you_mean empty
    hit = client.get("/api/places", params={"q": "Aaaland"}).json()
    assert hit["places"] and hit["did_you_mean"] == []


# -- sites -------------------------------------------------------------------
def test_sites(client):
    s = client.get("/api/sites/ebsa/e1").json()
    assert s["id"] == "ebsa:e1" and s["dataset"] == "ebsa" and s["is_gap"] is True
    assert set(s) >= {"dataset", "id", "name", "area_km2", "bbox", "places", "release"}
    assert s["places"] and set(s["places"][0]) == {"id", "name"}
    # full feature_id also works
    assert client.get("/api/sites/ebsa/ebsa:e2").json()["id"] == "ebsa:e2"
    r = client.get("/api/sites/ebsa/nope")
    assert r.status_code == 404 and r.json()["error"]["code"] == "site_not_found" and r.json()["error"]["hint"]


# -- help + caveats ----------------------------------------------------------
def test_help(client):
    h = client.get("/api/help").json()
    assert h["upload"]["max_bytes"] == 5 * 1024 * 1024 and h["upload"]["max_features"] == 5000
    assert set(h["indicators"]) == {"pct_protected", "pct_highly_protected", "pct_important_protected",
                                    "pressure_level"}
    assert "important" in h["indicators"]["pct_important_protected"].lower()
    assert h["banner"]
    # The important-area definition follows the release (2026-11-21: KBA joined).
    assert h["important_areas"] == [d.upper() for d in h["important_datasets"]]
    assert all(d in h["definitions"]["important_areas"] for d in h["important_areas"])

def test_caveats_groups_and_high_impact(client):
    c = client.get("/api/caveats").json()
    assert "indicative_only" in c["caveats"]
    assert isinstance(c["groups"], dict) and "general" in c["groups"]
    assert "indicative_only" in c["high_impact"]
    # dates inside caveat texts are ISO YYYY-MM-DD, never "Month DD, YYYY"
    for text in c["caveats"].values():
        assert not re.search(r"(January|February|March|April|May|June|July|August|September|"
                             r"October|November|December)\s+\d", text)


# -- compact / inline_caveats / fields ---------------------------------------
def test_indicators_compact_inline_fields(client):
    r = client.get("/api/indicators", params={"place_id": "country:AAA", "compact": "true",
                                              "inline_caveats": "true", "fields": "pct_protected"})
    body = r.json()
    assert list(body) == ["scope", "release", "indicators"]
    assert len(body["indicators"]) == 1 and body["indicators"][0]["indicator"] == "pct_protected"
    assert "scope" not in body["indicators"][0]  # lifted to top level
    cav = body["indicators"][0]["caveats"]
    assert cav and set(cav[0]) == {"code", "text"}


# -- bare ISO3 + dataset-id-as-layer -----------------------------------------
def test_bare_iso3_and_dataset_layer(client):
    assert client.get("/api/indicators", params={"place_id": "AAA"}).status_code == 200
    # a dataset id in `layers` expands to its layers
    r = client.get("/api/indicators", params={"place_id": "country:AAA", "layers": "wdpa-mpa",
                                              "fields": "pct_protected", "compact": "true"})
    assert r.status_code == 200


# -- STAC (derived) ----------------------------------------------------------
def test_stac_derived(client):
    cat = client.get("/stac/catalog.json").json()
    assert cat["type"] == "Catalog" and any(l["rel"] == "child" for l in cat["links"])
    col = client.get("/stac/collections/ebsa.json")
    assert col.status_code == 200 and col.json()["type"] == "Collection" and col.json()["id"] == "ebsa"
    assert client.get("/stac/collections/does-not-exist.json").status_code == 404


# -- MCP discovery + GET /mcp 405 --------------------------------------------
def test_mcp_discovery_and_get_405(client):
    for path in ("/.well-known/mcp.json", "/.well-known/mcp"):
        d = client.get(path).json()
        assert d["name"] == "Ocean Protection Gaps" and d["transport"] == "streamable-http"
        assert "search_places" in d["tools"] and "upload_geojson" in d["tools"]
    r = client.get("/mcp")
    assert r.status_code == 405 and r.json()["error"]["code"] == "method_not_allowed"
    assert "POST" in r.json()["error"]["hint"] and r.headers.get("allow") == "POST"


# -- caching headers ---------------------------------------------------------
def test_api_cache_headers_and_304(client):
    r = client.get("/api/datasets")
    assert r.headers["cache-control"] == "public, max-age=300" and r.headers["etag"]
    etag = r.headers["etag"]
    r2 = client.get("/api/datasets", headers={"If-None-Match": etag})
    assert r2.status_code == 304
    # uploads are private: no shared cache header
    assert "max-age=300" not in client.get("/api/upload").headers.get("cache-control", "")


# -- new MCP tools -----------------------------------------------------------
MCP_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


def _rpc(client, method, params=None):
    r = client.post("/mcp", headers=MCP_HEADERS,
                    json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}})
    assert r.status_code == 200, r.text
    return r.json()


def test_mcp_new_tools(client):
    rep = _rpc(client, "tools/call", {"name": "get_report", "arguments": {"place_ids": ["country:AAA"]}})
    sc = rep["result"]["structuredContent"]
    assert "report" in sc and "csv" in sc and sc["csv"].startswith("# ")
    site = _rpc(client, "tools/call", {"name": "get_site", "arguments": {"dataset": "ebsa", "site_id": "e1"}})
    assert site["result"]["structuredContent"]["id"] == "ebsa:e1"
    fc = {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"name": "X"},
         "geometry": {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]]}}]}
    up = _rpc(client, "tools/call", {"name": "upload_geojson", "arguments": {"geojson": fc}})
    out = up["result"]["structuredContent"]
    assert out["status"] == "ok" and len(out["upload_id"]) == 32 and out["feature_count"] == 1


# -- every llms.txt path answers 200 -----------------------------------------
# Example values for path parameters so a generated path can actually be requested.
_PARAM_EXAMPLES = {
    "place_id": "country:AAA", "indicator": "pct_protected", "dataset_id": "ebsa",
    "dataset": "ebsa", "site_id": "e1", "name": "ebsa", "path": "catalog.json",
    "upload_id": "0" * 32, "iso3": "AAA", "brief_id": "seychelles",
}
# Query params to attach to specific endpoints so a GET is valid (not 422).
_QUERY = {
    "/api/indicators": {"place_id": "country:AAA"}, "/api/compare": {"place_id": "country:AAA"},
    "/api/gaps": {"place_id": "country:AAA"}, "/api/report": {"place_id": "country:AAA", "format": "json"},
    "/api/sites": {"q": "site"},
    "/api/overlap": {"place_id": "country:AAA"},
    "/api/v2/context": {"place_id": "country:AAA"},
    "/api/v2/shortlist": {"site_id": "ebsa:e1", "scope": "country:AAA"},
    "/api/v2/species": {"place_id": "country:AAA"},
    "/api/v2/drivers": {"place_id": "country:AAA"},
    "/api/v2/neighbours": {"place_id": "country:AAA"},
}
# GET paths we do NOT expect to answer 200 (write endpoints, auth-gated, 405-by-design,
# or needing a live id that a made-up example cannot satisfy).
_SKIP_GET = {"/api/upload", "/mcp", "/evidence/mcp", "/api/upload/{upload_id}",
             "/board/me", "/evidence/findings/{finding_id}",
             "/evidence/questions/{question_id}",
             "/countries/{iso3}/summary",
             "/api/v2/choropleth",  # needs a v2 metric id; the fixture release has no release/v2
             "/api/v2/cases/{case_id}"}  # case sites are real sites; tested on the real release in test_cases.py


def _fill(path: str) -> str:
    examples = dict(_PARAM_EXAMPLES)
    if path.startswith("/tiles/"):
        examples["path"] = "ebsa.pmtiles"  # the fixture ships this tile
    return re.sub(r"\{([^}:]+)[^}]*\}", lambda m: examples.get(m.group(1), "x"), path)


def _llms_get_paths(client) -> list[str]:
    out = []
    for line in client.get("/llms.txt").text.splitlines():
        m = re.match(r"- ([A-Z,]+) (/\S+)", line.strip())
        if m and "GET" in m.group(1).split(","):
            out.append(m.group(2))
    return out


def test_every_llms_txt_path_is_reachable(client):
    paths = _llms_get_paths(client)
    assert paths, "llms.txt advertised no endpoints"
    checked = 0
    for raw in paths:
        if raw in _SKIP_GET:
            continue
        r = client.get(_fill(raw), params=_QUERY.get(raw, {}))
        assert r.status_code == 200, f"GET {_fill(raw)} (from llms.txt) -> {r.status_code}: {r.text[:160]}"
        checked += 1
    assert checked >= 15, f"expected to probe many llms.txt GET paths, only did {checked}"


# -- layers honoured: EBSA vs IMMA give different answers (real release) ------
_REPO_RELEASE = Path(__file__).resolve().parents[2] / "release"


@pytest.mark.skipif(not (_REPO_RELEASE / "tables" / "features_imma.parquet").exists(),
                    reason="real release with IMMA not present")
def test_layers_ebsa_vs_imma_differ():
    """The user saw deselecting EBSA change nothing on the map. The map is the frontend's;
    here we lock in that the API honours `layers`: pct_important_protected and /api/gaps
    must differ between layers=ebsa and layers=imma for a scope that has both."""
    os.environ.pop("PUBLIC_BASE_URL", None)
    from ocean_core import get_release, reset
    from ocean_core.gaps import get_gaps
    from ocean_core.indicators import compute_indicators
    # Use the real release directly (the `client` fixture is pinned to the synthetic one).
    prev = os.environ.pop("RELEASE_DIR", None)
    try:
        reset()
        rel = get_release()
        place = ["country:FRA"]
        ev = compute_indicators(rel, place, "ebsa", True, ["pct_important_protected"])["indicators"][0]
        iv = compute_indicators(rel, place, "imma", True, ["pct_important_protected"])["indicators"][0]
        assert ev["value"] is not None and iv["value"] is not None
        assert ev["value"] != iv["value"], "layers=ebsa and layers=imma gave the same share"
        assert ev["scope"]["layers"]["important"] == ["ebsa"]
        assert iv["scope"]["layers"]["important"] == ["imma"]
        ge = get_gaps(rel, place, "ebsa", True, False, 500, 0)
        gi = get_gaps(rel, place, "imma", True, False, 500, 0)
        assert ge["total"] != gi["total"]
    finally:
        if prev is not None:
            os.environ["RELEASE_DIR"] = prev
        reset()


def test_api_etag_carries_release_and_code_version(client):
    from backend.api import main
    from ocean_core import manifest_release_id
    etag = client.get("/api/datasets").headers["etag"]
    assert etag == f'"{manifest_release_id()}.{main.CODE_VERSION}"'
    # an ETag from an older build of the same release is not a match
    old = f'"{manifest_release_id()}.0000000000"'
    assert client.get("/api/datasets", headers={"If-None-Match": old}).status_code == 200


def test_hashed_assets_are_immutable_other_files_not(tmp_path):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from backend.api import static
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "index-abc123.js").write_text("x")
    (tmp_path / "index.html").write_text("<html></html>")
    app = FastAPI()
    app.mount("/", static._FrontendFiles(directory=tmp_path, html=True))
    c = TestClient(app)
    assert c.get("/assets/index-abc123.js").headers["cache-control"] == static.ASSET_CACHE
    assert "cache-control" not in c.get("/").headers
    assert c.get("/assets/missing.js").status_code == 404

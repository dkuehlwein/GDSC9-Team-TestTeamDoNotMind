"""v2 API (docs/wiki/v2-app.md): /api/v2/*, the v2 MCP tools, /v2, and ocean_core.v2.

Two data sources:
- `real`: the committed release/ (v1) + release/v2 (context tables and feature tables, no
  laptop-only tables yet), swapped into the app for this module only;
- a tiny synthetic v2 release in tmp_path on top of the fixture v1 release, with every
  laptop-only table (faces_v2, seamount_stats, vent_stats, bioregions, coral_units, ...), so
  those code paths are tested before the real build has them.
"""
from __future__ import annotations

import json
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

import ocean_core
from ocean_core import release as release_mod
from ocean_core import v2 as core
from ocean_core.release import Release

ROOT = Path(__file__).resolve().parents[2]
REAL = ROOT / "release"
STATUSES = {"available", "not_assessed", "not_applicable", "not_available_yet", "multi_country"}

needs_real = pytest.mark.skipif(not (REAL / "v2" / "tables" / "context_places.parquet").exists(),
                                reason="no committed release/v2")


# -- helpers -----------------------------------------------------------------------------------
def _metrics(ctx: dict) -> list[dict]:
    return [m for card in ctx["cards"].values() for m in card["metrics"]]


def _by_id(ctx: dict) -> dict[str, dict]:
    return {m["metric_id"]: m for m in _metrics(ctx)}


def _assert_never_zero_for_missing(ctx: dict) -> None:
    assert ctx["composite_score"] is None
    assert set(ctx["cards"]) == {"ecological_value", "use_pressure", "governance"}
    for m in _metrics(ctx):
        assert m["status"] in STATUSES, m
        if m["status"] != "available":
            assert m["value"] is None, m
        for pc in m["per_country"] or []:
            if pc["status"] != "available":
                assert pc["value"] is None, pc
    assert "composite" not in json.dumps(ctx).replace('"composite_score": null', "")


@pytest.fixture(scope="module")
def real(client):
    """The app answering from the committed release + release/v2 (restored afterwards)."""
    if not (REAL / "manifest.json").exists() or not (REAL / "v2" / "datasets.json").exists():
        pytest.skip("no committed release")
    old_rel, old_v2 = release_mod._release, core._v2
    rel = Release(REAL)
    v2 = core.V2Release(REAL / "v2")
    release_mod._release, core._v2 = rel, v2
    try:
        yield rel, v2
    finally:
        release_mod._release, core._v2 = old_rel, old_v2


# -- real data over HTTP -----------------------------------------------------------------------
@needs_real
def test_datasets_have_plain_names_and_groups(client, real):
    r = client.get("/api/v2/datasets")
    assert r.status_code == 200 and r.headers["cache-control"].startswith("public")
    body = r.json()
    assert body["release"] == real[0].release_id and body["v2_release"]
    rows = {d["dataset_id"]: d for d in body["datasets"]}
    assert rows["wdpa-mpa"]["origin"] == "official" and rows["seamounts"]["origin"] == "v2"
    assert rows["seamounts"]["plain_name"] == "Underwater mountains (seamounts)"
    assert rows["vents"]["plain_name"] == "Deep-sea hot springs (hydrothermal vents)"
    assert rows["dark-sar"]["plain_name"] == "Unmonitored fishing (satellite radar)"
    assert rows["iuu-index"]["plain_name"] == "Illegal fishing risk (IUU index)"
    for d in body["datasets"]:
        assert d["plain_name"] and d["group"] in {"protection", "ecology", "pressure", "governance", "reference"}
    assert rows["vents"]["permissions"]["tiles"] == "check" and rows["wgi"]["tiles"] is None
    assert rows["wdpa-mpa"]["permissions"]["commercial"] == "no"


@needs_real
def test_metrics_have_plain_labels_and_spatial_definitions(client, real):
    body = client.get("/api/v2/metrics").json()
    assert body["composite_score"] is None
    labels = {m["metric_id"]: m["plain_label"] for m in body["metrics"]}
    assert labels["wgi.rl"] == "Rule of law (World Bank)"
    assert labels["iuu.overall"] == "Illegal fishing risk (IUU index)"
    spatial = {m["metric_id"]: m for m in body["spatial_metrics"]}
    assert {"seamounts.count", "vents.count_active", "coral.km2", "pressure_level"} <= set(spatial)
    assert spatial["seamounts.km2"]["status"] == "available"
    assert spatial["pressure_level"]["status"] == "available"


@needs_real
def test_context_country(client, real):
    r = client.get("/api/v2/context", params={"place_id": "country:FJI"})
    assert r.status_code == 200, r.text
    ctx = r.json()
    _assert_never_zero_for_missing(ctx)
    assert ctx["name"] == "Fiji" and ctx["kind"] == "country" and ctx["countries"] == [{"iso3": "FJI", "name": "Fiji"}]
    assert ctx["cards"]["ecological_value"]["label"] == "Habitats & wildlife"
    m = _by_id(ctx)
    assert m["wgi.rl"]["status"] == "available" and -2.5 < m["wgi.rl"]["value"] < 2.5
    assert m["wgi.rl"]["plain_label"] == "Rule of law (World Bank)" and m["wgi.rl"]["per_country"] is None
    assert m["iuu.overall"]["value"] == pytest.approx(2.225)
    assert ctx["cards"]["governance"]["status"] == "available"
    # spatial metrics from the full v2 build
    assert m["seamounts.km2"]["status"] == "available" and m["seamounts.km2"]["value"] > 0
    assert m["vents.count_active"]["status"] == "available"
    assert m["pressure_level"]["status"] == "available" and m["pressure_level"]["value"] > 0
    # same number as the v1 indicators route
    ind = client.get("/api/indicators", params={"place_id": "country:FJI", "indicator": "pressure_level"}).json()
    assert m["pressure_level"]["value"] == ind["indicators"][0]["value"]


@needs_real
def test_context_eez_has_eez_metrics(client, real):
    rel = real[0]
    eez = next(p for p in rel.places.values() if p.kind == "eez" and p.iso3 == "FJI")
    ctx = client.get("/api/v2/context", params={"place_id": eez.place_id}).json()
    _assert_never_zero_for_missing(ctx)
    assert ctx["kind"] == "eez" and {"iso3": "FJI", "name": "Fiji"} in ctx["countries"]
    assert "dark.dark_fleet_share" in _by_id(ctx)  # EEZ-scope metric only on EEZ places


@needs_real
def test_context_high_seas_governance_not_applicable(client, real):
    ctx = client.get("/api/v2/context", params={"place_id": "highseas:all"}).json()
    _assert_never_zero_for_missing(ctx)
    gov = ctx["cards"]["governance"]
    assert gov["status"] == "not_applicable" and "high seas" in gov["note"]
    assert gov["metrics"] and all(m["status"] == "not_applicable" and m["value"] is None for m in gov["metrics"])
    assert ctx["countries"] == []


@needs_real
def test_context_sea_is_multi_country(client, real):
    ctx = client.get("/api/v2/context", params={"place_id": "iho:north-sea"}).json()
    _assert_never_zero_for_missing(ctx)
    assert ctx["cards"]["governance"]["status"] == "multi_country"
    iso = {c["iso3"] for c in ctx["countries"]}
    assert {"GBR", "NOR", "DNK"} <= iso
    rl = _by_id(ctx)["wgi.rl"]
    assert rl["status"] == "multi_country" and rl["value"] is None
    assert {pc["iso3"] for pc in rl["per_country"]} == iso
    assert any(pc["status"] == "available" and pc["value"] is not None for pc in rl["per_country"])
    assert "dark.dark_fleet_share" not in _by_id(ctx)  # EEZ metrics need an EEZ place


@needs_real
def test_context_world_and_errors(client, real):
    ctx = client.get("/api/v2/context", params={"place_id": "world"}).json()
    _assert_never_zero_for_missing(ctx)
    rl = _by_id(ctx)["wgi.rl"]
    assert rl["status"] == "multi_country" and rl["per_country"] is None and "choropleth" in rl["note"]
    r = client.get("/api/v2/context", params={"place_id": "country:ZZZ"})
    assert r.status_code == 404 and r.json()["error"]["code"] == "place_not_found"
    r = client.get("/api/v2/context", params={"place_id": "bioregion:laptev-sea"})
    assert r.status_code == 200 and r.json()["kind"] == "bioregion"
    assert client.get("/api/v2/context").status_code == 422


@needs_real
def test_choropleth_classes(client, real):
    r = client.get("/api/v2/choropleth", params={"metric_id": "wgi.rl"})
    assert r.status_code == 200
    body = r.json()
    assert body["plain_label"] == "Rule of law (World Bank)" and body["direction"] == "higher_is_better"
    assert len(body["breaks"]) == 4 and body["breaks"] == sorted(body["breaks"]) and body["year"]
    fji = body["values"]["country:FJI"]
    assert fji["status"] == "available" and fji["class"] in range(5)
    classes = {v["class"] for v in body["values"].values() if v["status"] == "available"}
    assert classes == {0, 1, 2, 3, 4}
    for v in body["values"].values():
        if v["status"] != "available":
            assert v["value"] is None and v["class"] is None
    assert any(k.startswith("eez:") for k in body["values"])
    dark = client.get("/api/v2/choropleth", params={"metric_id": "dark.dark_fleet_share"}).json()
    assert dark["values"] and all(k.startswith("eez:") for k in dark["values"])
    r = client.get("/api/v2/choropleth", params={"metric_id": "nope"})
    assert r.status_code == 404 and r.json()["error"]["code"] == "metric_not_found"


@needs_real
def test_deep_sea_full_build(client, real):
    body = client.get("/api/v2/deep-sea", params={"kind": "seamount", "limit": 5}).json()
    assert body["status"] == "available" and body["total"] == 9951 and len(body["rows"]) == 5
    row = body["rows"][0]
    assert row["area_km2"] >= body["rows"][1]["area_km2"]  # default sort: largest first
    assert row["protected_share"] is not None and row["in_mining_claim"] in (True, False) and row["centroid"]
    body = client.get("/api/v2/deep-sea", params={"kind": "seamount", "unprotected": "true", "limit": 5}).json()
    assert body["status"] == "available" and body["total"] > 0 and len(body["rows"]) == 5
    assert all((r["protected_share"] or 0) < 0.001 for r in body["rows"])
    body = client.get("/api/v2/deep-sea", params={"kind": "vent", "place_id": "country:FJI"}).json()
    assert body["total"] > 0 and all("FJI" in r["iso3"] for r in body["rows"])
    assert all(r["active"] in (True, False, None) for r in body["rows"])
    assert client.get("/api/v2/deep-sea", params={"kind": "volcano"}).status_code == 422
    paged = client.get("/api/v2/deep-sea", params={"kind": "vent", "limit": 10, "offset": 10}).json()
    assert paged["offset"] == 10 and paged["next_offset"] == 20 and len(paged["rows"]) == 10


@needs_real
def test_bioregions_full_build(client, real):
    body = client.get("/api/v2/bioregions").json()
    assert body["status"] == "available" and body["summary"]["total"] == 269
    assert isinstance(body["summary"]["meeting_30"], int)
    assert all(r["pct_protected"] is not None and r["status"] == "available" for r in body["rows"])
    kinds = {r["kind"] for r in body["rows"]}
    assert kinds == {"coastal", "open_ocean"}
    meow = client.get("/api/v2/bioregions", params={"kind": "ppow"}).json()
    assert meow["rows"] and all(r["kind"] == "open_ocean" for r in meow["rows"])


@needs_real
def test_v2_tiles_manifest_and_serving(client, real, monkeypatch):
    from backend.api import static
    v2_expected = {"coral-reefs", "isa", "isa-apei", "meow-ppow", "ports", "seamounts", "shipping", "vents"}
    manifest = json.loads((REAL / "v2" / "manifest.json").read_text(encoding="utf-8"))
    assert v2_expected <= set(manifest.get("tiles", []))

    monkeypatch.setattr(static, "release_dir", lambda: REAL)
    static.tiles_base.cache_clear()
    static.tiles_layers.cache_clear()
    try:
        cfg = client.get("/api/tiles.json").json()
        assert v2_expected <= set(cfg.get("layers", []))
        if cfg["base_url"] == "/tiles/":
            for name in sorted(v2_expected):
                r = client.get(f"/tiles/{name}.pmtiles", headers={"Range": "bytes=0-6"})
                assert r.status_code == 206, f"{name}: {r.status_code}"
                assert r.content == b"PMTiles"
    finally:
        static.tiles_base.cache_clear()
        static.tiles_layers.cache_clear()


@needs_real
def test_analyze_area(client, real):
    poly = {"type": "Polygon", "coordinates": [[[-30, 30], [-29, 30], [-29, 31], [-30, 31], [-30, 30]]]}
    r = client.post("/api/v2/analyze-area", json={"geojson": poly})
    assert r.status_code == 200, r.text
    assert "public" not in r.headers.get("cache-control", "")
    body = r.json()
    assert body["status"] in ("not_available_yet", "ok", "available") and body["approximate"] is True
    r = client.post("/api/v2/analyze-area", json={"geojson": {"type": "Point", "coordinates": [0, 0]}})
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_geojson"
    r = client.post("/api/v2/analyze-area", json={"nothing": 1})
    assert r.status_code == 400 and "error" in r.json()
    big = {"type": "Polygon", "coordinates": [[[0, 0]] * 800_000]}
    r = client.post("/api/v2/analyze-area", json={"geojson": big})
    assert r.status_code == 413


@needs_real
def test_shortlist_what_if_route(client, real):
    r = client.get("/api/v2/shortlist", params={"site_id": "ebsa:WC_13", "scope": "world"})
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"].startswith("public")
    body = r.json()
    # exact since release/v2/tables/site_pieces.parquet (2026-12-14; was the approximate 0.1° grid)
    assert body["approximate"] is False and body["method"] == "exact site pieces"
    assert body["target"] == 0.3 and body["v2_release"]
    assert body["scope"]["place_id"] == "world" and 0 < body["scope"]["pct_before"] < 1
    assert body["status"] in ("ok", "not_available_yet")
    if body["status"] == "ok":  # release/v2 has the sea grid
        assert body["scope"]["pct_after"] > body["scope"]["pct_before"]
        assert body["sites"][0]["id"] == "ebsa:WC_13" and body["sites"][0]["places"]
    else:
        assert body["scope"]["pct_after"] is None and body["sites"] == []
    r = client.get("/api/v2/shortlist", params={"site_id": "ebsa:does-not-exist"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "unknown_site"
    r = client.get("/api/v2/shortlist", params={"site_id": ",".join(f"kba:{i}" for i in range(26))})
    assert r.status_code == 400
    r = client.get("/api/v2/shortlist", params={"site_id": "ebsa:WC_13", "scope": "country:NOPE"})
    assert r.status_code == 404


@needs_real
def test_mcp_v2_tools(client, real):
    from backend.api.mcp_server import TOOL_NAMES
    headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}

    def call(name, args):
        r = client.post("/mcp/", headers=headers, json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                                         "params": {"name": name, "arguments": args}})
        assert r.status_code == 200, r.text
        return r.json()["result"]

    v2_tools = {"get_place_context", "search_deep_sea", "compare_bioregions", "analyze_area", "get_choropleth"}
    assert v2_tools <= set(TOOL_NAMES)
    sc = call("get_place_context", {"place_id": "country:FJI"})["structuredContent"]
    assert sc["composite_score"] is None and sc["name"] == "Fiji"
    assert call("search_deep_sea", {"kind": "vent", "limit": 3})["structuredContent"]["total"] == 721
    assert call("compare_bioregions", {})["structuredContent"]["summary"]["total"] == 269
    assert call("get_choropleth", {"metric_id": "wgi.rl"})["structuredContent"]["values"]
    poly = {"type": "Polygon", "coordinates": [[[-30, 30], [-29, 30], [-29, 31], [-30, 30]]]}
    assert call("analyze_area", {"geojson": poly})["structuredContent"]["approximate"] is True
    err = call("get_place_context", {"place_id": "country:ZZZ"})
    assert err["isError"] and "place_not_found" in err["content"][0]["text"]
    llms = client.get("/llms.txt").text
    assert all(t in llms for t in v2_tools) and "/api/v2/context" in llms


# -- real routes (/map, /plan, /research, /data, /play, /v1/) and /v2 redirects ------------------
def test_v2_page(client, tmp_path, monkeypatch):
    from backend.api import static
    monkeypatch.setattr(static, "app_index", lambda: None)
    monkeypatch.setattr(static, "v1_index", lambda: None)
    assert client.get("/map").status_code == 404
    assert client.get("/v1/").status_code == 404

    app_html = tmp_path / "index.html"
    app_html.write_text("<!doctype html><title>Ocean Protection Gaps</title>", encoding="utf-8")
    v1_html = tmp_path / "v1.html"
    v1_html.write_text("<!doctype html><title>Classic v1</title>", encoding="utf-8")
    monkeypatch.setattr(static, "app_index", lambda: app_html)
    monkeypatch.setattr(static, "v1_index", lambda: v1_html)

    for path in ("/map", "/plan", "/research", "/data", "/play"):
        r = client.get(path)
        assert r.status_code == 200 and "text/html" in r.headers["content-type"] and "Ocean Protection Gaps" in r.text
    r1 = client.get("/v1/")
    assert r1.status_code == 200 and "Classic v1" in r1.text
    r1_slash = client.get("/v1?place=country:AAA", follow_redirects=False)
    assert r1_slash.status_code == 301 and r1_slash.headers["location"] == "/v1/?place=country:AAA"

    for old, expected in (
        ("/v2", "/map"),
        ("/v2/?page=priorities&short=ebsa:WC_13", "/plan?short=ebsa:WC_13"),
        ("/v2/?page=agents&view=brief:seychelles", "/research?brief=seychelles"),
        ("/v2/?page=data", "/data"),
        ("/v2/priorities", "/plan"),
    ):
        rd = client.get(old, follow_redirects=False)
        assert rd.status_code == 302 and rd.headers["location"] == expected
    assert client.get("/health").status_code == 200


# -- synthetic v2 release with every laptop-only table -------------------------------------------
def _write(rows: list[dict], path: Path, schema: pa.Schema | None = None) -> None:
    pq.write_table(pa.Table.from_pylist(rows, schema=schema), path)


@pytest.fixture(scope="module")
def synth(rel, tmp_path_factory):
    """On the fixture v1 release (units 1 AAA 1000 km2, 2 TTT/AAA 500, 3 AAA+BBB joint 200)."""
    root = tmp_path_factory.mktemp("v2") / "v2"
    t = root / "tables"
    t.mkdir(parents=True)
    (root / "quality").mkdir()
    (root / "datasets.json").write_text(json.dumps([
        {"dataset_id": "seamounts", "title": "Seamounts", "category": "habitat", "status": "available",
         "permissions": {"tiles": "allowed"}, "licence": "CC BY 4.0", "as_of": "2014"},
        {"dataset_id": "wgi", "title": "WGI", "category": "context", "status": "available",
         "permissions": {"tiles": "n/a"}}]), encoding="utf-8")
    (root / "metrics.json").write_text(json.dumps({"cards": ["ecological_value", "use_pressure", "governance"],
                                                   "composite_score": None, "metrics": [
        {"metric_id": "wgi.rl", "dataset_id": "wgi", "card": "governance", "label": "Rule of Law",
         "unit": "estimate", "direction": "higher_is_better", "scope": "country"},
        {"metric_id": "dark.dark_fleet_share", "dataset_id": "dark-sar", "card": "governance",
         "label": "Dark share", "unit": "share (0-1)", "direction": "higher_is_worse", "scope": "eez"}]}))
    (root / "quality" / "wgi.json").write_text(json.dumps({"dataset_id": "wgi", "generated_at": "2026-12-11T00:00:00"}))
    (root / "layers.json").write_text(json.dumps({"layers": [
        {"layer_id": lid} for lid in ("isa.nodules", "isa.sulfides", "isa.crusts", "isa.apei", "seamounts")]}))
    ctx_schema = pa.schema([("place_id", pa.string()), ("metric_id", pa.string()), ("dataset_id", pa.string()),
                            ("card", pa.string()), ("status", pa.string()), ("value", pa.float64()),
                            ("year", pa.int64()), ("period", pa.string()), ("se", pa.float64()),
                            ("lower", pa.float64()), ("upper", pa.float64()), ("note", pa.string()),
                            ("source_key", pa.string()), ("inherited_from_sovereign", pa.bool_()),
                            ("percentile", pa.float64()), ("n_ranked", pa.int32())])

    def crow(pid, mid, status, value=None, key=None):
        return {"place_id": pid, "metric_id": mid, "dataset_id": mid.split(".")[0], "card": "governance",
                "status": status, "value": value, "year": 2025 if value is not None else None, "period": None,
                "se": None, "lower": None, "upper": None, "note": None, "source_key": key,
                "inherited_from_sovereign": False, "percentile": None, "n_ranked": None}
    _write([crow("country:AAA", "wgi.rl", "available", 0.5, "AAA"),
            crow("country:BBB", "wgi.rl", "available", -0.5, "BBB"),
            crow("eez:101", "wgi.rl", "available", 0.5, "AAA"),
            crow("eez:101", "dark.dark_fleet_share", "available", 0.2, "101"),
            crow("eez:102", "dark.dark_fleet_share", "not_assessed")], t / "context_places.parquet", ctx_schema)
    _write([{"v2_combo_id": 0, "layers": []}, {"v2_combo_id": 1, "layers": ["seamounts"]},
            {"v2_combo_id": 2, "layers": ["isa.crusts", "seamounts"]}, {"v2_combo_id": 3, "layers": ["isa.apei"]}],
           t / "combos_v2.parquet", pa.schema([("v2_combo_id", pa.int32()), ("layers", pa.list_(pa.string()))]))
    # unit 1: 100 km2 seamount unprotected (combo 0), 40 km2 seamount in an MPA (combo 1) and in a crusts claim
    _write([{"unit_id": 1, "combo_id": 0, "v2_combo_id": 1, "area_km2": 100.0},
            {"unit_id": 1, "combo_id": 1, "v2_combo_id": 2, "area_km2": 40.0},
            {"unit_id": 1, "combo_id": 0, "v2_combo_id": 3, "area_km2": 30.0},
            {"unit_id": 1, "combo_id": 0, "v2_combo_id": 0, "area_km2": 420.0}], t / "faces_v2.parquet")
    _write([{"feature_id": "seamounts:S1", "lon": 1.0, "lat": 2.0, "area_km2": 100.0, "height_m": 1500,
             "peak_depth_m": 900, "protected_km2": 0.0, "protected_share": 0.0, "highly_protected_km2": 0.0,
             "important_km2": 0.0, "isa_contract_km2": 0.0, "isa_crusts_km2": 0.0, "apei_km2": 0.0,
             "high_seas_km2": 0.0, "fishing_hours": None, "unit_ids": [1], "iso3": ["AAA"], "is_gap": True},
            {"feature_id": "seamounts:S2", "lon": 3.0, "lat": 4.0, "area_km2": 50.0, "height_m": 2000,
             "peak_depth_m": 300, "protected_km2": 50.0, "protected_share": 1.0, "highly_protected_km2": 0.0,
             "important_km2": 0.0, "isa_contract_km2": 20.0, "isa_crusts_km2": 20.0, "apei_km2": 0.0,
             "high_seas_km2": 0.0, "fishing_hours": None, "unit_ids": [2], "iso3": ["TTT"], "is_gap": False}],
           t / "seamount_stats.parquet",
           pa.schema([("feature_id", pa.string()), ("lon", pa.float64()), ("lat", pa.float64()),
                      ("area_km2", pa.float64()), ("height_m", pa.int64()), ("peak_depth_m", pa.int64()),
                      ("protected_km2", pa.float64()), ("protected_share", pa.float64()),
                      ("highly_protected_km2", pa.float64()), ("important_km2", pa.float64()),
                      ("isa_contract_km2", pa.float64()), ("isa_crusts_km2", pa.float64()),
                      ("apei_km2", pa.float64()), ("high_seas_km2", pa.float64()), ("fishing_hours", pa.float64()),
                      ("unit_ids", pa.list_(pa.int64())), ("iso3", pa.list_(pa.string())), ("is_gap", pa.bool_())]))
    _write([{"feature_id": "vents:v1", "lon": 1.0, "lat": 1.0, "activity": "active, confirmed", "unit_id": 1,
             "is_high_seas": False, "iso3": ["AAA"], "in_protected": True, "in_highly_protected": False,
             "in_important": False, "in_isa_contract": False, "isa_feature_id": None, "isa_dataset_id": None,
             "in_apei": False},
            {"feature_id": "vents:v2", "lon": 2.0, "lat": 2.0, "activity": "inactive", "unit_id": 3,
             "is_high_seas": False, "iso3": ["AAA", "BBB"], "in_protected": False, "in_highly_protected": False,
             "in_important": False, "in_isa_contract": True, "isa_feature_id": "isa-sulfides:7",
             "isa_dataset_id": "isa-sulfides", "in_apei": False}], t / "vent_stats.parquet")
    _write([{"unit_id": 1, "coral_km2": 10.0, "coral_protected_km2": 4.0, "coral_highly_protected_km2": 1.0,
             "coral_important_km2": 0.0, "coral_points": 0, "coral_points_protected": 0}], t / "coral_units.parquet")
    _write([{"bioregion_id": 1, "unit_id": 1, "combo_id": 1, "area_km2": 30.0, "fishing_hours": 3.0},
            {"bioregion_id": 1, "unit_id": 1, "combo_id": 0, "area_km2": 70.0, "fishing_hours": 7.0},
            {"bioregion_id": 2, "unit_id": 2, "combo_id": 0, "area_km2": 500.0, "fishing_hours": None}],
           t / "bioregion_faces.parquet",
           pa.schema([("bioregion_id", pa.int32()), ("unit_id", pa.int32()), ("combo_id", pa.int32()),
                      ("area_km2", pa.float64()), ("fishing_hours", pa.float64())]))
    _write([{"bioregion_id": 1, "feature_id": "meow-ppow:1", "name": "Aaa Shelf", "type": "MEOW", "realm": "North",
             "province": "P1", "biome": None, "area_km2": 100.0, "unit_ids": [1]},
            {"bioregion_id": 2, "feature_id": "meow-ppow:2", "name": "Open Blue", "type": "PPOW", "realm": None,
             "province": "P2", "biome": "pelagic", "area_km2": 500.0, "unit_ids": [2]}], t / "bioregions.parquet",
           pa.schema([("bioregion_id", pa.int32()), ("feature_id", pa.string()), ("name", pa.string()),
                      ("type", pa.string()), ("realm", pa.string()), ("province", pa.string()),
                      ("biome", pa.string()), ("area_km2", pa.float64()), ("unit_ids", pa.list_(pa.int64()))]))
    _write([{"place_id": "bioregion:aaa-shelf", "kind": "bioregion", "name": "Aaa Shelf",
             "aliases": ["Aaa Shelf"], "bbox": [0.0, 0.0, 1.0, 1.0], "bioregion_id": 1},
            {"place_id": "bioregion:open-blue-pelagic", "kind": "bioregion", "name": "Open Blue",
             "aliases": ["Open Blue"], "bbox": [1.0, 1.0, 2.0, 2.0], "bioregion_id": 2}], t / "places_v2.parquet")
    _write([{"unit_id": 1, "combo_id": 0, "ais_positions_per_year": 1000.0},
            {"unit_id": 3, "combo_id": 0, "ais_positions_per_year": 200.0}], t / "shipping_faces.parquet")
    _write([{"unit_id": 1, "combo_id": 0, "area_km2": 1000.0, "dist_area_km3": 100_000.0, "dist_min_km": 1.0,
             "dist_max_km": 200.0},
            {"unit_id": 2, "combo_id": 0, "area_km2": 500.0, "dist_area_km3": 150_000.0, "dist_min_km": 10.0,
             "dist_max_km": 600.0}], t / "port_distance_faces.parquet")
    return rel, core.V2Release(root)


def test_synth_country_context_uses_laptop_tables(synth):
    rel, v2 = synth
    assert v2.release_id == "v2-2026-12-11"
    ctx = core.place_context("country:AAA", rel=rel, v2=v2)
    _assert_never_zero_for_missing(ctx)
    m = _by_id(ctx)
    val = lambda k: m[k]["value"]  # noqa: E731
    assert m["seamounts.count"]["status"] == "available" and val("seamounts.count") == 2
    assert val("seamounts.km2") == 140.0                       # faces_v2: in-place area
    assert val("seamounts.protected_share") == pytest.approx(40 / 140, abs=1e-6)
    assert val("seamounts.mining_share") == pytest.approx(40 / 140, abs=1e-6)
    assert val("isa.claims_km2") == 40.0 and val("isa.apei_km2") == 30.0
    assert val("isa.claims_share") == pytest.approx(40 / 1700, abs=1e-6)
    assert val("vents.count_active") == 1 and val("vents.count_inactive") == 1
    assert val("vents.protected_count") == 1 and val("vents.in_mining_claim") == 1
    assert val("coral.km2") == 10.0 and val("coral.protected_share") == pytest.approx(0.4)
    assert val("bioregions.count") == 2 and val("bioregions.under_10pct") == 1
    assert val("shipping.per_year_median") == pytest.approx(1.0)  # area-weighted median of unit densities
    assert val("ports.distance_km_median") == pytest.approx(100.0)
    assert m["pressure_level"]["status"] == "not_available_yet"  # the fixture v1 release has no GFW tables
    assert val("wgi.rl") == 0.5 and ctx["cards"]["governance"]["status"] == "available"
    assert "dark.dark_fleet_share" not in m                      # EEZ-scope metric: only on EEZ places


def test_synth_not_applicable_and_eez(synth):
    rel, v2 = synth
    ctx = core.place_context("country:BBB", rel=rel, v2=v2)      # unit 3 only: no coral, no seamounts
    _assert_never_zero_for_missing(ctx)
    m = _by_id(ctx)
    assert m["coral.km2"]["value"] == 0.0                        # measured: no reefs mapped
    assert m["coral.protected_share"]["status"] == "not_applicable" and m["coral.protected_share"]["value"] is None
    assert m["seamounts.count"]["value"] == 0
    assert m["seamounts.protected_share"]["status"] == "not_applicable"
    eez = _by_id(core.place_context("eez:102", rel=rel, v2=v2))
    assert eez["dark.dark_fleet_share"]["status"] == "not_assessed" and eez["dark.dark_fleet_share"]["value"] is None
    assert eez["wgi.rl"]["status"] == "not_assessed"            # no row: not_assessed, never 0


def test_synth_multi_country_and_bioregion_place(synth):
    rel, v2 = synth
    ctx = core.place_context("iho:north-sea", rel=rel, v2=v2)
    _assert_never_zero_for_missing(ctx)
    rl = _by_id(ctx)["wgi.rl"]
    assert rl["status"] == "multi_country"
    assert {(p["iso3"], p["value"]) for p in rl["per_country"]} == {("AAA", 0.5), ("BBB", -0.5)}
    bio = core.place_context("bioregion:aaa-shelf", rel=rel, v2=v2)
    _assert_never_zero_for_missing(bio)
    assert bio["kind"] == "bioregion" and bio["cards"]["governance"]["status"] == "multi_country"
    assert _by_id(bio)["pressure_level"]["value"] == pytest.approx(0.1)  # 10 fishing hours / 100 km2


def test_synth_deep_sea_filters(synth):
    rel, v2 = synth
    res = core.search_deep_sea("seamount", rel=rel, v2=v2)
    assert res["status"] == "available" and [r["feature_id"] for r in res["rows"]] == ["seamounts:S1", "seamounts:S2"]
    assert all("_units" not in r for r in res["rows"])
    gaps = core.search_deep_sea("seamount", unprotected=True, rel=rel, v2=v2)
    assert [r["feature_id"] for r in gaps["rows"]] == ["seamounts:S1"] and gaps["rows"][0]["is_gap"] is True
    mine = core.search_deep_sea("seamount", mining=True, rel=rel, v2=v2)
    assert [r["feature_id"] for r in mine["rows"]] == ["seamounts:S2"]
    assert mine["rows"][0]["mining_types"] == ["cobalt-rich crusts"]
    assert core.search_deep_sea("seamount", high_seas=True, rel=rel, v2=v2)["total"] == 0
    terr = core.search_deep_sea("seamount", place_id="country:AAA", include_territories=False, rel=rel, v2=v2)
    assert [r["feature_id"] for r in terr["rows"]] == ["seamounts:S1"]
    by_depth = core.search_deep_sea("seamount", sort="depth", rel=rel, v2=v2)
    assert by_depth["rows"][0]["peak_depth_m"] == 300
    vents = core.search_deep_sea("vent", place_id="country:BBB", rel=rel, v2=v2)
    assert [r["feature_id"] for r in vents["rows"]] == ["vents:v2"]
    v = vents["rows"][0]
    assert v["active"] is False and v["in_mining_claim"] is True and v["mining_types"] == ["polymetallic sulphides"]
    assert v["protected_share"] == 0.0 and v["is_gap"] is True and v["high_seas"] is False


def test_synth_bioregions(synth):
    rel, v2 = synth
    res = core.bioregions(rel=rel, v2=v2)
    assert res["status"] == "available"
    assert res["summary"] == {"total": 2, "meeting_30": 1, "under_5": 1, "open_ocean_meeting_30": 0}
    rows = {r["name"]: r for r in res["rows"]}
    assert rows["Aaa Shelf"]["pct_protected"] == pytest.approx(0.3) and rows["Aaa Shelf"]["kind"] == "coastal"
    assert rows["Open Blue"]["pct_protected"] == 0.0 and rows["Open Blue"]["kind"] == "open_ocean"
    assert rows["Aaa Shelf"]["place_id"] == "bioregion:aaa-shelf" and rows["Aaa Shelf"]["bbox"] == [0.0, 0.0, 1.0, 1.0]
    assert [r["name"] for r in res["rows"]] == ["Open Blue", "Aaa Shelf"]  # least protected first
    assert [r["name"] for r in core.bioregions(max_pct=0.1, rel=rel, v2=v2)["rows"]] == ["Open Blue"]
    assert [r["name"] for r in core.bioregions(kind="meow", rel=rel, v2=v2)["rows"]] == ["Aaa Shelf"]


def test_synth_choropleth_and_metrics(synth):
    rel, v2 = synth
    ch = core.choropleth("wgi.rl", rel=rel, v2=v2)
    assert set(ch["values"]) == {"country:AAA", "country:BBB", "eez:101"}
    assert ch["values"]["country:AAA"]["class"] > ch["values"]["country:BBB"]["class"]
    dark = core.choropleth("dark.dark_fleet_share", rel=rel, v2=v2)
    assert dark["values"]["eez:102"] == {"value": None, "status": "not_assessed", "class": None}
    spatial = {m["metric_id"]: m["status"] for m in core.v2_metrics(rel=rel, v2=v2)["spatial_metrics"]}
    assert spatial["seamounts.count"] == spatial["coral.km2"] == spatial["shipping.per_year_median"] == "available"


def test_no_v2_release_degrades_to_not_available_yet(rel, tmp_path):
    v2 = core.V2Release(tmp_path / "missing")
    assert v2.release_id is None
    ctx = core.place_context("country:AAA", rel=rel, v2=v2)
    _assert_never_zero_for_missing(ctx)
    assert ctx["v2_release"] is None and ctx["cards"]["governance"]["status"] == "not_available_yet"
    assert all(m["status"] == "not_available_yet" for m in _metrics(ctx) if m["metric_id"] != "pressure_level")
    assert core.search_deep_sea("vent", rel=rel, v2=v2)["status"] == "not_available_yet"
    assert core.bioregions(rel=rel, v2=v2)["rows"] == []
    assert {d["origin"] for d in core.v2_datasets(rel=rel, v2=v2)["datasets"]} == {"official"}


def test_analyze_area_without_area_module(monkeypatch):
    import sys
    from ocean_core.errors import OceanError
    monkeypatch.setitem(sys.modules, "ocean_core.area", None)  # import -> ModuleNotFoundError
    poly = {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 0]]]}
    res = core.analyze_area(poly)
    assert res["status"] == "not_available_yet" and res["sea_km2"] is None and res["approximate"] is True
    with pytest.raises(OceanError):
        core.analyze_area({"type": "LineString", "coordinates": [[0, 0], [1, 1]]})


def test_synth_priorities_scopes_presets_and_governance(synth):
    from ocean_core.priorities import HIGH_SEAS_GOV_LABEL, rank_priorities
    rel, v2 = synth

    # Sites scope: check missing-data re-normalization & rank cues
    sites = rank_priorities(scope="sites", strategy="balanced", rel=rel, v2=v2)
    assert sites["scope"] == "sites" and sites["governance_in_ranking"] is True
    assert sites["total"] == len(rel.sites)
    if sites["rows"]:
        r0 = sites["rows"][0]
        assert r0["shortlistable"] is True
        assert "wildlife" in r0["pillars"] and "human" in r0["pillars"] and "governance" in r0["pillars"]
        # Fixture release lacks GFW pressure -> human pillar has 0 used of 2 datasets
        assert r0["pillars"]["human"]["datasets_used"] == 0 and r0["pillars"]["human"]["score"] is None

    # Ecosystems scope: governance excluded from ranking
    eco = rank_priorities(scope="ecosystems", strategy="balanced", rel=rel, v2=v2)
    assert eco["governance_in_ranking"] is False and eco["total"] == 2
    assert all(row["pillars"]["governance"]["score"] is None for row in eco["rows"])
    assert all(row["shortlistable"] is False for row in eco["rows"])
    # Open Blue (0% protected) ranks #1 ahead of Aaa Shelf (30% protected)
    assert eco["rows"][0]["name"] == "Open Blue"

    # Deep-sea scope: mining filter + multi-country weakest-link governance (vents:v2 touches AAA=0.5, BBB=-0.5)
    ds = rank_priorities(scope="deep_sea", mining=True, rel=rel, v2=v2)
    assert ds["total"] == 2
    v2_row = next(r for r in ds["rows"] if r["id"] == "vents:v2")
    assert v2_row["governance"]["scope"] == "multi_country"
    assert v2_row["governance"]["wgi_rl"] == -0.5  # weakest-link, never averaged 0.0
    assert "lowest national band" in (v2_row["governance"]["note"] or "")

    # Dataset weight disabling
    ds_off = rank_priorities(scope="ecosystems", dataset_weights="coral_km2:0,seamount_count:0", rel=rel, v2=v2)
    assert ds_off["dataset_weights"]["coral_km2"] == 0.0
    assert HIGH_SEAS_GOV_LABEL.startswith("International waters")


@needs_real
def test_real_priorities_endpoint_and_mcp(client, real):
    r = client.get("/api/v2/priorities", params={"scope": "sites", "strategy": "urgent_threats", "limit": 5})
    assert r.status_code == 200
    body = r.json()
    assert body["total"] > 1000 and len(body["rows"]) == 5
    assert body["top_pick_threshold"] > 0
    assert "rank_delta_vs_balanced" in body["rows"][0]

    bal = client.get("/api/v2/priorities", params={"scope": "sites", "strategy": "balanced", "unprotected": True, "limit": 20}).json()
    assert any(row["top_pick_across_strategies"] for row in bal["rows"])

    # Sargasso Sea spans 4 EEZs + International waters: weakest-link governance + brief link
    sarg_res = client.get("/api/v2/priorities", params={"scope": "sites", "q": "Sargasso", "limit": 10}).json()
    sarg = next(row for row in sarg_res["rows"] if row["id"] == "ebsa:WC_13")
    assert sarg["governance"]["scope"] == "multi_country"
    assert sarg["governance"]["includes_high_seas"] is True
    assert "International waters" in sarg["governance"]["label"]
    assert sarg["governance"]["wgi_rl"] < 0
    assert "sargasso-sea" in sarg["brief_ids"]

    # Pure High Seas site (Arabian Basin): ranked on Wildlife value + Human use only
    hs = client.get("/api/v2/priorities", params={"scope": "sites", "q": "Arabian Basin", "limit": 10}).json()
    arabian = next(row for row in hs["rows"] if row["id"] == "ebsa:NWIO_27")
    assert arabian["governance"]["scope"] == "high_seas"
    assert "UN High Seas Treaty" in arabian["governance"]["label"]
    assert arabian["pillars"]["governance"]["score"] is None

    # MCP rank_priorities tool works; in the chat with at most CHAT_LIMITS rows (package 8, 2026-12-14)
    from backend.api import chat
    assert "rank_priorities" not in chat.EXCLUDED_TOOLS and chat.CHAT_LIMITS["rank_priorities"] == 10
    headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
    rpc = client.post(
        "/mcp/",
        headers=headers,
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
              "params": {"name": "rank_priorities", "arguments": {"scope": "ecosystems", "limit": 3}}},
    )
    assert rpc.status_code == 200
    sc = rpc.json()["result"]["structuredContent"]
    assert sc["governance_in_ranking"] is False and len(sc["rows"]) == 3


def test_isra_tiles_are_for_the_challenge_only():
    """ISRA's licence bars public web maps; the organizers asked for the layer, so /data says
    "for this challenge only" instead of a plain "Allowed" next to that licence (persona review 2026-12-12)."""
    from ocean_core.v2 import _v1_permissions
    isra = {"licence": "ISRA Data User Agreement (February 2026): no redistribution or republishing; "
                       "ISRA spatial data may not be shown on external web maps, dashboards or APIs"}
    assert _v1_permissions(isra)["tiles"] == "gdsc_only"
    assert _v1_permissions({"licence": "CC BY 4.0"})["tiles"] == "allowed"

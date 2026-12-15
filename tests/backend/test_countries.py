"""Partner theme 3, comparing and prioritizing countries (docs/wiki/partner-themes.md PT-3):
distance to 30% (target_30), neighbours from the 0.1 degree grid, "what holds this country back"
(GET /api/v2/drivers, MCP country_drivers) and /api/compare?with_neighbours=true.

Fixture release (no unit_neighbours table) for the not_available_yet and missing-value rules;
the committed release for real neighbours (France, Senegal) and the endpoints."""
from __future__ import annotations

from pathlib import Path

import pytest

from ocean_core import release as release_mod
from ocean_core import v2 as v2core
from ocean_core.countries import TARGET_SHARE, country_drivers, neighbours, target_30
from ocean_core.errors import InvalidParameter
from ocean_core.indicators import compare_places
from ocean_core.release import Release

ROOT = Path(__file__).resolve().parents[2]
REAL = ROOT / "release"
needs_real = pytest.mark.skipif(not (REAL / "v2" / "tables" / "unit_neighbours.parquet").exists(),
                                reason="no committed unit_neighbours table")


# -- pure rules ------------------------------------------------------------------------------
def test_target_30_gap_and_met():
    t = target_30({"value": 0.1, "numerator_km2": 100.0, "denominator_km2": 1000.0, "status": "ok"})
    assert t["gap_share"] == pytest.approx(0.2) and t["gap_km2"] == pytest.approx(200.0) and t["met"] is False
    t = target_30({"value": 0.45, "numerator_km2": 450.0, "denominator_km2": 1000.0, "status": "ok"})
    assert t["gap_share"] == 0 and t["gap_km2"] == 0 and t["met"] is True
    assert t["target_share"] == TARGET_SHARE


def test_target_30_missing_is_null_with_status_never_0():
    t = target_30({"value": None, "numerator_km2": None, "denominator_km2": None, "status": "not_assessed"})
    assert t["gap_share"] is None and t["gap_km2"] is None and t["met"] is None
    assert t["status"] == "not_assessed"


# -- fixture release ---------------------------------------------------------------------------
def test_compare_rows_carry_target_30_for_protection_shares_only(rel):
    c = compare_places(rel, ["country:AAA", "eez:102"], "pct_highly_protected")
    for r in c["rows"]:
        assert "target_30" in r
        if r["value"] is None:
            assert r["target_30"]["gap_share"] is None
    p = compare_places(rel, ["country:AAA"], "pct_important_protected")
    assert "target_30" not in p["rows"][0]
    assert "neighbours" not in p


def test_neighbours_not_available_without_the_table(rel):
    res = neighbours(rel, "country:AAA")
    assert res["status"] == "not_available_yet" and res["neighbours"] == []
    c = compare_places(rel, ["country:AAA"], with_neighbours=True)
    assert c["neighbours"]["status"] == "not_available_yet" and c["neighbours"]["added"] == []
    assert [r["place_id"] for r in c["rows"]] == ["country:AAA"]


def test_neighbours_only_for_countries_territories_and_eezs(rel):
    with pytest.raises(InvalidParameter) as e:
        neighbours(rel, "iho:north-sea")
    assert e.value.code == "neighbours_not_applicable"


def test_drivers_shape_no_score_and_missing_is_not_measured(rel):
    d = country_drivers(rel, "country:AAA")
    assert d["composite_score"] is None
    ids = [f["id"] for f in d["factors"]]
    assert ids == ["protection_below_30", "little_strict_protection", "wildlife_areas_unprotected",
                   "fishing_pressure", "weak_rule_of_law", "illegal_fishing_risk"]
    for f in d["factors"]:
        assert f["rule"]
        if f["value"] is None:
            assert f["holds_back"] is None and f["sentence"] is None and f["status"] != "ok"
        else:
            assert isinstance(f["holds_back"], bool) and f["sentence"]
    assert set(d["holds_back"]) == {f["id"] for f in d["factors"] if f["holds_back"]}
    assert d["target"]["share"] == TARGET_SHARE and d["target"]["year"] == 2030


# -- committed release -------------------------------------------------------------------------
@pytest.fixture(scope="module")
def real(client):
    if not (REAL / "manifest.json").exists() or not (REAL / "v2" / "datasets.json").exists():
        pytest.skip("no committed release")
    old_rel, old_v2 = release_mod._release, v2core._v2
    rel = Release(REAL)
    release_mod._release, v2core._v2 = rel, v2core.V2Release(REAL / "v2")
    try:
        yield rel
    finally:
        release_mod._release, v2core._v2 = old_rel, old_v2


@needs_real
def test_real_neighbours_home_waters_first(real):
    fra = neighbours(real, "country:FRA", limit=50)
    rows = fra["neighbours"]
    assert fra["status"] == "ok"
    home = [r["place_id"] for r in rows if r["via"] == "home_waters"]
    assert {"country:GBR", "country:ESP", "country:ITA"} <= set(home)
    first_overseas = next(i for i, r in enumerate(rows) if r["via"] == "overseas")
    assert all(r["via"] == "home_waters" for r in rows[:first_overseas])  # home waters first
    assert "country:BRA" in [r["place_id"] for r in rows]  # via French Guiana
    assert "country:FRA" not in [r["place_id"] for r in rows]
    sen = [r["place_id"] for r in neighbours(real, "country:SEN")["neighbours"]]
    assert {"country:GNB", "country:GMB", "country:MRT"} <= set(sen)
    # A territory keeps the neighbours of a zone it shares (Aruba - Venezuela), not its sovereign.
    abw = [r["place_id"] for r in neighbours(real, "country:ABW")["neighbours"]]
    assert "country:VEN" in abw and "country:NLD" not in abw


@needs_real
def test_real_compare_with_neighbours_endpoint(client, real):
    r = client.get("/api/compare", params={"place_id": "country:SEN", "with_neighbours": "true"})
    assert r.status_code == 200
    body = r.json()
    assert body["neighbours"]["of"] == "country:SEN" and body["neighbours"]["status"] == "ok"
    ids = {row["place_id"] for row in body["rows"]}
    assert {"country:SEN", "country:GNB", "country:GMB"} <= ids
    for row in body["rows"]:
        t = row["target_30"]
        assert t["target_share"] == 0.3
        if row["value"] is not None:
            assert t["gap_share"] == pytest.approx(max(0.0, 0.3 - row["value"]), abs=1e-5)


@needs_real
def test_real_drivers_endpoint_and_mcp(client, real):
    d = client.get("/api/v2/drivers", params={"place_id": "country:SEN"}).json()
    by = {f["id"]: f for f in d["factors"]}
    assert by["protection_below_30"]["holds_back"] is True  # Senegal is far below 30%
    assert by["weak_rule_of_law"]["value"] is not None  # governance comes from the v2 context
    assert d["summary"].startswith("What holds Senegal back:")
    assert client.get("/api/v2/neighbours", params={"place_id": "iho:north-sea"}).status_code == 400

    headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
    r = client.post("/mcp/", headers=headers, json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                                     "params": {"name": "country_drivers",
                                                                "arguments": {"place_id": "country:SEN"}}})
    assert r.status_code == 200, r.text
    sc = r.json()["result"]["structuredContent"]
    assert sc["composite_score"] is None and sc["holds_back"] == d["holds_back"]

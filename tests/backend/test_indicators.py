"""Indicator maths against hand-computed values (see fixtures/make_fixture.py docstring)."""
from __future__ import annotations

import pytest

from ocean_core import InvalidParameter, NotFound
from ocean_core.indicators import compare_places, compute_indicators, explain_indicator


def ind(rel, place_ids, **kw):
    res = compute_indicators(rel, place_ids, **kw)
    return res, {i["indicator"]: i for i in res["indicators"]}


def test_country_with_territories(rel):
    res, i = ind(rel, ["country:AAA"])
    assert res["scope"]["unit_count"] == 3 and res["scope"]["area_km2"] == 1700
    # protected = unit1 (100+50+50+50) + unit2 100 + unit3 50 = 400; MPA+OECM overlap counted once
    p = i["pct_protected"]
    assert p["numerator_km2"] == 400 and p["denominator_km2"] == 1700
    assert p["value"] == pytest.approx(400 / 1700, abs=1e-6) and p["status"] == "ok"
    # highly (face model, 2026-12-15): S = 50 (unit 1) + 50 (unit 3) over the whole scope (1700 km2).
    # Recorded protection = WDPA 400 (unit 1 250, unit 2 100, unit 3 50); only the 100 km2 under
    # MPAtlas full/high has a known level -> data_coverage 100/400, partial.
    h = i["pct_highly_protected"]
    assert h["status"] == "partial" and h["numerator_km2"] == 100 and h["denominator_km2"] == 1700
    assert h["value"] == pytest.approx(100 / 1700, abs=1e-6)
    assert h["data_coverage"] == pytest.approx(100 / 400, abs=1e-6)
    assert sum(h["breakdown"].values()) == pytest.approx(1700, abs=1e-6)
    assert h["breakdown"]["wdpa_s"] == 100 and h["breakdown"]["wdpa_n"] == 300 and h["breakdown"]["other_n"] == 1300
    # important: EBSA 150 + 50 = 200; protected part 50
    imp = i["pct_important_protected"]
    assert (imp["numerator_km2"], imp["denominator_km2"], imp["value"]) == (50, 200, 0.25)
    pr = i["pressure_level"]
    assert pr["value"] is None and pr["status"] == "not_available_yet"


def test_country_without_territories(rel):
    _, i = ind(rel, ["country:AAA"], include_territories=False)
    assert i["pct_protected"]["denominator_km2"] == 1200
    assert i["pct_protected"]["value"] == 0.25
    # unit 1 has 200 km2 of WDPA protection with no MPAtlas record: its level is unknown, so the
    # strict share (100 / 1200) is partial with 100 of 300 km2 of recorded protection resolved.
    h = i["pct_highly_protected"]
    assert h["status"] == "partial" and h["value"] == pytest.approx(100 / 1200, abs=1e-6)
    assert h["data_coverage"] == pytest.approx(100 / 300, abs=1e-6)


def test_joint_zone_country(rel):
    _, i = ind(rel, ["country:BBB"])
    assert i["pct_protected"]["value"] == 0.25          # 50 / 200
    assert i["pct_highly_protected"]["value"] == 0.25   # 50 / 200
    assert "joint_zones_included" in i["pct_protected"]["caveats"]
    # no EBSA in the joint zone: null with a status, never 0
    imp = i["pct_important_protected"]
    assert imp["value"] is None and imp["status"] == "not_assessed"


def test_union_is_deduplicated(rel):
    _, i = ind(rel, ["country:AAA", "country:BBB"])
    # unit 3 belongs to both; counted once -> same as AAA alone, not (400+50)/(1700+200)
    assert i["pct_protected"]["numerator_km2"] == 400 and i["pct_protected"]["denominator_km2"] == 1700
    _, j = ind(rel, ["eez:101,eez:102"])
    assert j["pct_protected"]["numerator_km2"] == 350 and j["pct_protected"]["denominator_km2"] == 1500


def test_not_assessed_is_null_not_zero(rel):
    _, i = ind(rel, ["eez:102"])
    h = i["pct_highly_protected"]
    assert h["value"] is None and h["status"] == "not_assessed" and h["numerator_km2"] is None
    assert i["pct_protected"]["value"] == 0.2


def test_layer_selection_includes_proposed(rel):
    _, i = ind(rel, ["country:AAA"], include_territories=False,
               layers="wdpa.mpa.designated,wdpa.mpa.proposed")
    # designated faces 100+50+50 + proposed 50 = 250 over 1200
    assert i["pct_protected"]["numerator_km2"] == 250
    assert "proposed_excluded" not in i["pct_protected"]["caveats"]
    assert i["pct_protected"]["scope"]["layers"]["protected"] == ["wdpa.mpa.designated", "wdpa.mpa.proposed"]


def test_oecm_only_layer(rel):
    _, i = ind(rel, ["iho:north-sea"], layers=["wdpa.oecm"])
    # units 1+3: oecm 50+50 + 50 = 150 over 1200
    assert i["pct_protected"]["numerator_km2"] == 150 and i["pct_protected"]["denominator_km2"] == 1200


def test_result_shape(rel):
    _, i = ind(rel, ["country:AAA"])
    for r in i.values():
        extra = {"share_mpa", "share_oecm", "share_mpa_and_oecm"} if r["indicator"] == "pct_protected" else set()
        if r["indicator"] == "pct_highly_protected":  # additive fields (2026-12-13, 2026-12-15)
            extra = {"share_less_protected", "share_unassessed", "share_unresolved", "unresolved_km2",
                     "unresolved_records", "breakdown"}
        assert set(r) == {"indicator", "value", "numerator_km2", "denominator_km2", "data_coverage", "status",
                          "scope", "datasets", "release", "method", "caveats"} | extra
        assert r["release"] == "fixture-2026-11-13.1" and "indicative_only" in r["caveats"]
    assert i["pct_protected"]["datasets"] == ["wdpa-mpa-2026-11", "wdpa-oecm-2026-11"]


def test_mpa_and_oecm_reported_apart(rel):
    # WWF office hours 2026-11-12: MPAs, OECMs, totals and overlaps separately.
    _, i = ind(rel, ["country:AAA"])
    p = i["pct_protected"]
    assert p["share_mpa"] > 0 and p["share_oecm"] > 0 and p["share_mpa_and_oecm"] > 0
    assert p["share_mpa"] + p["share_oecm"] - p["share_mpa_and_oecm"] == pytest.approx(p["value"], abs=2e-6)
    # MPAs only: no split to report
    _, j = ind(rel, ["country:AAA"], layers="wdpa.mpa.designated")
    assert "share_mpa" not in j["pct_protected"]


def test_errors(rel):
    with pytest.raises(NotFound):
        compute_indicators(rel, ["country:ZZZ"])
    with pytest.raises(InvalidParameter) as e:
        compute_indicators(rel, ["country:AAA"], layers="nope.layer")
    assert e.value.code == "unknown_layer"
    with pytest.raises(InvalidParameter):
        compute_indicators(rel, [])


def test_compare_and_explain(rel):
    c = compare_places(rel, ["eez:102", "country:BBB", "eez:101"], "pct_highly_protected")
    assert [r["place_id"] for r in c["rows"]] == ["country:BBB", "eez:101", "eez:102"]
    assert c["rows"][-1]["value"] is None and c["rows"][-1]["rank"] is None
    assert c["rows"][1]["value"] == 0.05  # 50 / 1000
    e = explain_indicator(rel, "pct_protected")
    assert "formula" in e and "not_assessed" in e["statuses"]


# -- pressure (ADR 0006) -----------------------------------------------------------------
@pytest.fixture(scope="module")
def prel(tmp_path_factory, rel):
    """The fixture release plus GFW pressure tables: hours per face, hand-picked."""
    import json
    import shutil

    import pyarrow as pa
    import pyarrow.parquet as pq

    from ocean_core.release import Release

    root = tmp_path_factory.mktemp("prel") / "release"
    shutil.copytree(rel.root, root)
    # unit 1: 100 h unprotected (combo 0), 60 h in MPA (combo 1), 40 h in EBSA+MPAtlas full+MPA (combo 5)
    # unit 2: 0 h; unit 3: 50 h in MPAtlas high + OECM (combo 7)
    rows = [(1, 0, "trawlers", 100.0), (1, 1, "trawlers", 60.0), (1, 5, "set_longlines", 40.0), (3, 7, "trawlers", 50.0)]
    pq.write_table(pa.table({"unit_id": pa.array([r[0] for r in rows], pa.int32()),
                             "combo_id": pa.array([r[1] for r in rows], pa.int32()),
                             "geartype": [r[2] for r in rows], "fishing_hours": [r[3] for r in rows]}),
                   root / "tables" / "pressure_faces.parquet")
    (root / "tables" / "pressure_meta.json").write_text(json.dumps(
        {"window": [2020, 2024], "level_thresholds": {"medium": 0.1, "high": 0.2, "very_high": 0.5}}))
    ds = json.loads((root / "datasets.json").read_text(encoding="utf-8"))
    ds = [d for d in ds if d.get("dataset_id") != "gfw"] + [
        {"dataset_id": "gfw", "category": "pressure", "version": "3.0.0", "status": "available",
         "caveats": ["gfw_ais_coverage", "licence_restricted_raw"]}]
    (root / "datasets.json").write_text(json.dumps(ds))
    return Release(root)


def test_pressure_not_available_without_tables(rel):
    _, i = ind(rel, ["country:AAA"])
    assert i["pressure_level"]["status"] == "not_available_yet" and i["pressure_level"]["value"] is None


def test_pressure_level_values(prel):
    _, i = ind(prel, ["eez:101"])  # unit 1: 1000 km2, 200 h
    p = i["pressure_level"]
    assert p["status"] == "ok" and p["value"] == pytest.approx(0.2) and p["level"] == "high"
    assert p["fishing_hours_per_year"] == 200.0 and p["denominator_km2"] == 1000
    assert p["share_in_protected"] == pytest.approx(0.5)          # combos 1 and 5 carry wdpa.mpa.designated
    assert p["share_in_highly_protected"] == pytest.approx(0.2)   # combo 5 carries mpatlas.full
    assert p["datasets"] == ["gfw-3.0.0"] and "gfw_ais_coverage" in p["caveats"]
    assert "licence_restricted_raw" not in p["caveats"] and p["unit"] == "hours/km2/year"


def test_pressure_no_fishing_is_zero_not_null(prel):
    _, i = ind(prel, ["eez:102"])  # unit 2 has AIS coverage but no recorded fishing
    p = i["pressure_level"]
    assert p["status"] == "ok" and p["value"] == 0.0 and p["level"] == "low"
    assert p["share_in_protected"] is None and "gfw_no_fishing_recorded" in p["caveats"]


def test_pressure_compare_ranks_by_intensity(prel):
    rows = compare_places(prel, ["eez:101", "eez:102", "eez:103"], indicator="pressure_level")["rows"]
    assert [r["place_id"] for r in rows] == ["eez:103", "eez:101", "eez:102"]  # 0.25, 0.2, 0


def test_strict_breakdown_levels_each_spot_once():
    # WWF office hours 2026-11-12 + remediation 2026-12-15: each spot once at its best level,
    # s (full/high) > r (unresolved) > l (less) > u (no level) > n, and inside/outside WDPA.
    # Bits: full 1, high 2, other (less) 4, unassessed 8, unresolved 16, wdpa 32.
    # (Replaces the _mpatlas_groups test: same shares 0.25 / 0.2, now over the scope area.)
    from types import SimpleNamespace

    from ocean_core.indicators import strict_breakdown
    bits = {"mpatlas.full": 1, "mpatlas.high": 2, "mpatlas.other": 4, "mpatlas.unassessed": 8,
            "mpatlas.unresolved": 16, "wdpa.mpa.designated": 32}
    rel = SimpleNamespace(layers=bits, mask_of=lambda ids: sum(bits[i] for i in ids if i in bits))
    by_mask = ((0, 400.0), (1, 100.0), (1 | 4, 50.0), (4, 200.0), (4 | 8, 50.0), (8, 200.0),
               (16 | 4 | 32, 30.0), (16 | 1, 20.0), (32, 10.0))
    c = strict_breakdown(rel, by_mask, 32, 1 | 2)
    assert c["other_s"] == 170 and c["wdpa_r"] == 30 and c["other_l"] == 250 and c["other_u"] == 200
    assert c["other_n"] == 400 and c["wdpa_n"] == 10 and sum(c.values()) == 1060


def test_strict_cases_no_record_unresolved_and_outside_wdpa():
    """not_assessed / no_protection_recorded / unresolved rules of strict_result (fixture masks)."""
    from types import SimpleNamespace

    from ocean_core.indicators import strict_result
    bits = {"mpatlas.full": 1, "mpatlas.high": 2, "mpatlas.other": 4, "mpatlas.unassessed": 8,
            "mpatlas.unresolved": 16, "wdpa.mpa.designated": 32}
    rel = SimpleNamespace(layers={}, mask_of=lambda ids: sum(bits[i] for i in ids if i in bits),
                          datasets_by_id={}, release_id="t", unresolved_units=(("mpatlas:1", frozenset({7})),))
    # nothing recorded in either source: 0, ok, caveat (absence of a record, not of protection)
    r = strict_result(rel, ((0, 100.0),), 100.0, 32, 3, {}, [], [], [7])
    assert r["value"] == 0 and r["status"] == "ok" and "no_protection_recorded" in r["caveats"]
    # WDPA protection with no MPAtlas level: null, not_assessed, never 0
    r = strict_result(rel, ((0, 90.0), (32, 10.0)), 100.0, 32, 3, {}, [], [], [7])
    assert r["value"] is None and r["status"] == "not_assessed"
    # unresolved only: not counted as strict, reported apart, never an unqualified 0
    r = strict_result(rel, ((0, 90.0), (16 | 32, 10.0)), 100.0, 32, 3, {}, [], [], [7])
    assert r["value"] is None and r["unresolved_km2"] == 10 and r["unresolved_records"] == 1
    assert "mpatlas_unresolved_shared_geometry" in r["caveats"]
    # MPAtlas strict outside WDPA (Portugal's Azores network): counted, flagged, not capped
    r = strict_result(rel, ((0, 80.0), (1, 15.0), (32, 5.0)), 100.0, 32, 3, {}, [], [], [7])
    assert r["value"] == 0.15 and r["status"] == "partial" and r["data_coverage"] == 0.75
    assert "mpatlas_strict_outside_wdpa" in r["caveats"]

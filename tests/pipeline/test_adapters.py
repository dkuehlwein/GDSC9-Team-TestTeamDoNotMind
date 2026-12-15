"""Tests for pipeline/adapters. Run from solution/:

    uv run --project pipeline pytest tests/pipeline -q

Synthetic tests use the organizers' DefectSeeder to plant defects; the "real" tests read
small samples of resources/Datasets and are skipped when the raw data is absent.
"""
from __future__ import annotations

import importlib.util
import json
import math
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
import shapely
from shapely.geometry import MultiPoint, MultiPolygon, Point, Polygon, box

from pipeline.adapters import common as C
from pipeline.adapters import ebsa, eez, mpatlas, wdpa

REPO = Path(__file__).resolve().parents[2]
LAYER_IDS = {"wdpa.mpa.designated", "wdpa.mpa.proposed", "wdpa.oecm", "mpatlas.full", "mpatlas.high",
             "mpatlas.other", "mpatlas.unassessed", "mpatlas.unresolved", "ebsa"}
RAW = C.raw_dir()
needs_raw = pytest.mark.skipif(not wdpa.find_gdbs(RAW), reason="raw datasets not available")


def _seeder():
    p = REPO / "tests" / "organizer" / "defect_seeder.py"
    spec = importlib.util.spec_from_file_location("defect_seeder", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.DefectSeeder


@pytest.fixture(autouse=True)
def _dirs(tmp_path, monkeypatch):
    monkeypatch.setenv("GDSC_BUILD_DIR", str(tmp_path / "build"))
    monkeypatch.setenv("GDSC_RELEASE_DIR", str(tmp_path / "release"))


def geod_area(g):
    return abs(C.GEOD.geometry_area_perimeter(g)[0]) / 1e6


# ---------------------------------------------------------------------------------------
# common
# ---------------------------------------------------------------------------------------
def test_iso3_list_and_parsing():
    assert len(C.ISO3_CODES) == 249
    assert C.parse_iso3_list("FRA;ITA;MCO") == (["FRA", "ITA", "MCO"], [], [])
    assert C.parse_iso3_list("ABNJ") == ([], ["ABNJ"], [])
    assert C.parse_iso3_list("ZZZ") == ([], [], ["ZZZ"])
    assert C.parse_iso3_list(None) == ([], [], [])
    assert C.is_blank("None") and C.is_blank(float("nan")) and not C.is_blank("Nonesuch")


def test_geodesic_circle_area_and_antimeridian():
    c = C.geodesic_circle(10.0, 45.0, 1000.0)
    assert abs(geod_area(c) - 1000.0) / 1000.0 < 0.01
    c = C.geodesic_circle(179.97, -16.0, 5000.0)  # crosses 180
    assert c.geom_type == "MultiPolygon" and c.is_valid
    minx, _, maxx, _ = c.bounds
    assert minx >= -180 and maxx <= 180
    assert abs(geod_area(c) - 5000.0) / 5000.0 < 0.01
    assert C.bbox_antimeridian(c)[0] > C.bbox_antimeridian(c)[2]  # minx > maxx across 180


def test_split_antimeridian():
    p = Polygon([(170, -10), (-170, -10), (-170, 10), (170, 10)])  # drawn across 180
    assert C.crosses_antimeridian(p)
    s = C.split_antimeridian(p)
    assert len(shapely.get_parts(s)) == 2 and not C.crosses_antimeridian(s)
    expected = geod_area(box(170, -10, 180, 10)) + geod_area(box(-180, -10, -170, 10))
    assert abs(geod_area(s) - expected) < 1.0


def _std(n=6):
    rows = []
    for i in range(n):
        rows.append({"feature_id": f"t:{i}", "dataset_id": "t", "source_id": str(i), "name": f"Site {i}",
                     "category": "protected", "status": "Designated", "designation": "Park", "iso3": ["FRA"],
                     "protection_level": None, "valid_from": "2000", "layer_id": "wdpa.mpa.designated",
                     "geometry_kind": "polygon", "attrs": "{}",
                     "geometry": box(i * 2, 0, i * 2 + 1, 1)})
    return gpd.GeoDataFrame(pd.DataFrame(rows), geometry="geometry", crs="EPSG:4326")


def test_clean_geometries_fix_and_quarantine():
    g = _std()
    g.loc[0, "geometry"] = Polygon([(0, 0), (1, 1), (0, 1), (1, 0), (0, 0)])  # bowtie
    g.loc[1, "geometry"] = shapely.affinity.translate(g.loc[1, "geometry"], xoff=200)  # out of range
    g.loc[2, "geometry"] = None
    q = C.Quality()
    kept, quar = C.clean_geometries(g, q)
    assert set(quar["feature_id"]) == {"t:1", "t:2"}
    assert kept.geometry.is_valid.all() and (kept.geom_type == "MultiPolygon").all()
    rep = q.report("t", len(g))
    assert rep["categories"]["outliers"]["fixed"] == 1
    assert rep["categories"]["outliers"]["quarantined"] == 1
    assert rep["categories"]["completeness"]["quarantined"] == 1


def test_float_noise_clamped():
    g = _std(1)
    g.loc[0, "geometry"] = box(179.0, 89.0, 180.0000000000002, 90.00000000000001)
    q = C.Quality()
    kept, quar = C.clean_geometries(g, q)
    assert len(quar) == 0 and kept.total_bounds[2] <= 180 and kept.total_bounds[3] <= 90


def test_distinct_site_duplicates_flagged_not_quarantined():
    g = _std(2)
    g["site_key"] = ["A", "B"]
    twin = g.iloc[[0]].copy()
    twin["feature_id"], twin["site_key"] = "t:twin", "C"  # same everything, other site
    other_desig = g.iloc[[1]].copy()
    other_desig["feature_id"], other_desig["site_key"], other_desig["designation"] = "t:ramsar", "D", "Ramsar"
    g = gpd.GeoDataFrame(pd.concat([g, twin, other_desig], ignore_index=True), crs="EPSG:4326")
    q = C.Quality()
    kept, quar = C.dedupe(g, q, ["dataset_id"], site_col="site_key")
    assert len(quar) == 0 and len(kept) == 4
    types = q.report("t", 4)["categories"]["uniqueness"]["by_type"]
    assert types["possible_duplicate_distinct_site"]["flagged"] == 1  # only the twin


def test_dedupe_rules():
    g = _std()
    dup = g.iloc[[3]].copy()
    dup["feature_id"] = "t:3_DUPE"
    near = g.iloc[[4]].copy()
    near["feature_id"] = "t:4_NEAR"
    near["name"] = "Site 4 (copy)"
    near["geometry"] = [shapely.affinity.translate(near.geometry.iloc[0], 0.0005, 0.0005)]
    shared = g.iloc[[5]].copy()
    shared["feature_id"] = "t:other"
    shared["name"] = "Another record"
    g = pd.concat([g, dup, near, shared, g.iloc[[0]]], ignore_index=True)  # last: same id again
    q = C.Quality()
    kept, quar = C.dedupe(gpd.GeoDataFrame(g, crs="EPSG:4326"), q, ["dataset_id", "designation"])
    assert set(quar["feature_id"]) == {"t:3_DUPE", "t:4_NEAR", "t:0"}
    assert kept["feature_id"].is_unique and "t:other" in set(kept["feature_id"])
    types = q.report("t", len(g))["categories"]["uniqueness"]["by_type"]
    assert types["duplicate_feature_id"]["quarantined"] == 1
    assert types["exact_duplicate"]["quarantined"] == 1
    assert types["near_duplicate"]["quarantined"] == 1
    assert types["shared_geometry"]["flagged"] == 2


# ---------------------------------------------------------------------------------------
# WDPA (synthetic, organizers' seeder)
# ---------------------------------------------------------------------------------------
def _wdpa_frames(n=30):
    base = {c: None for c in wdpa.READ_COLUMNS}
    rows = []
    for i in range(n):
        r = dict(base, SITE_ID=1000 + i, SITE_PID=str(1000 + i), SITE_TYPE="OECM" if i % 10 == 9 else "PA",
                 NAME=f"Reserve {i}", NAME_ENG=f"Reserve {i}", DESIG="Parc", DESIG_ENG="Park",
                 DESIG_TYPE="National", STATUS="Proposed" if i % 10 == 8 else "Designated", STATUS_YR=2001,
                 ISO3="FRA;ITA;MCO" if i == 0 else ("ABNJ" if i == 1 else "FRA"), PRNT_ISO3="FRA",
                 REP_AREA=10.0, GIS_AREA=10.0, GIS_M_AREA=9.0, OECM_ASMT="Not Applicable",
                 geometry=MultiPolygon([box(i, 40, i + 0.5, 40.5)]))
        rows.append(r)
    poly = gpd.GeoDataFrame(pd.DataFrame(rows), geometry="geometry", crs="EPSG:4326")
    pts = [dict(base, SITE_ID=5000, SITE_PID="5000", SITE_TYPE="PA", NAME="Point site", DESIG_ENG="Park",
                STATUS="Designated", STATUS_YR=0, ISO3="FJI", REP_AREA=100.0, OECM_ASMT="Not Applicable",
                geometry=MultiPoint([(179.99, -17.0), (179.5, -17.2)])),
           dict(base, SITE_ID=5001, SITE_PID="5001", SITE_TYPE="PA", NAME="No area", DESIG_ENG="Park",
                STATUS="Designated", STATUS_YR=1990, ISO3="FJI", REP_AREA=0.0, OECM_ASMT="Not Applicable",
                geometry=MultiPoint([(178.0, -18.0)]))]
    pt = gpd.GeoDataFrame(pd.DataFrame(pts), geometry="geometry", crs="EPSG:4326")
    return poly, pt


def test_wdpa_rules():
    poly, pt = _wdpa_frames()
    q = C.Quality()
    out, raw_counts = wdpa.curate(poly, pt, q)
    mpa, _ = out["wdpa-mpa"]
    oecm, _ = out["wdpa-oecm"]
    assert raw_counts == {"wdpa-mpa": 29, "wdpa-oecm": 3}
    assert set(oecm["layer_id"]) == {"wdpa.oecm"}
    assert set(mpa["layer_id"]) == {"wdpa.mpa.designated", "wdpa.mpa.proposed"}
    m = mpa.set_index("feature_id")
    assert m.loc["wdpa:1000", "iso3"] == ["FRA", "ITA", "MCO"]
    assert m.loc["wdpa:1001", "iso3"] == [] and json.loads(m.loc["wdpa:1001", "attrs"])["jurisdiction"] == "ABNJ"
    assert m.loc["wdpa:1008", "layer_id"] == "wdpa.mpa.proposed"
    buf = m.loc["wdpa:5000"]
    assert buf["geometry_kind"] == "polygon" and json.loads(buf["attrs"])["geometry_source"] == "point_buffer"
    assert abs(geod_area(buf["geometry"]) - 100.0) < 1.5  # two 50 km2 circles, one across 180
    assert m.loc["wdpa:5001", "geometry_kind"] == "point"
    assert pd.isna(m.loc["wdpa:5000", "valid_from"]) and m.loc["wdpa:1000", "valid_from"] == "2001"


@pytest.mark.parametrize("seed", [7, 11, 42, 2026])
def test_wdpa_handles_organizer_seeded_defects(seed):
    DefectSeeder = _seeder()
    poly, pt = _wdpa_frames(40)
    poly["id"] = poly["SITE_PID"]
    s = (DefectSeeder(poly, seed=seed).seed_exact_duplicates(3).seed_near_duplicates(3)
         .seed_missing_field("NAME", 3).seed_invalid_country_code("ISO3", 3)
         .seed_invalid_geometry(3).seed_out_of_range_coordinates(3))
    seeded = s.gdf
    # the seeder writes new ids into `id`; the WDPA key is SITE_PID, so carry it over
    seeded["SITE_PID"] = seeded["id"]
    manifest = s.get_manifest()
    q = C.Quality()
    out, _ = wdpa.curate(seeded.drop(columns="id"), pt, q)
    kept = pd.concat([out["wdpa-mpa"][0], out["wdpa-oecm"][0]])
    kept_ids = {f.split(":", 1)[1] for f in kept["feature_id"]}
    byid = kept.assign(pid=[f.split(":", 1)[1] for f in kept["feature_id"]]).set_index("pid")
    for d in manifest.to_dict("records"):
        fid = d["feature_id"]
        if d["category"] == "uniqueness":
            # a copy can only be recognised while its original is intact; the seeder may
            # later corrupt the original's geometry
            orig_touched = ((manifest["feature_id"] == d["original_id"])
                            & (manifest["category"] == "outlier_handling")).any()
            if not orig_touched:
                assert fid not in kept_ids, d
        elif d["category"] == "completeness" and fid in kept_ids:
            assert not C.is_blank(byid.loc[fid, "name"])
        elif d["category"] == "referential_consistency" and fid in kept_ids:
            assert "ZZZ" not in byid.loc[fid, "iso3"] and byid.loc[fid, "iso3"]
        elif d["category"] == "outlier_handling" and fid in kept_ids:
            g = byid.loc[fid, "geometry"]
            assert g.is_valid and -180 <= g.bounds[0] and g.bounds[2] <= 180
    rep = q.report("wdpa-mpa", len(seeded))
    assert rep["categories"]["uniqueness"]["quarantined"] >= 1
    assert rep["categories"]["referential_consistency"]["count"] >= 1


# ---------------------------------------------------------------------------------------
# MPAtlas / EBSA / EEZ (synthetic)
# ---------------------------------------------------------------------------------------
def test_mpatlas_level_mapping():
    rows = []
    for i, lvl in enumerate(["full", "high", "light", "unknown", None, "Full"]):
        rows.append({"zone_id": float(10 + i), "assessment_id": i, "site_id": 1.0, "name": f"Zone {i}",
                     "site_name": "S", "designation": "Marine Park", "country": "USA", "sovereign": "USA",
                     "protection_mpaguide_level": lvl, "establishment_stage": "actively managed",
                     "implemented_date": "2008-12", "designated_date": "2006", "wdpa_pid": "None",
                     "geometry": box(i, 0, i + 0.5, 0.5)})
    q = C.Quality()
    gdf, _ = mpatlas.curate(gpd.GeoDataFrame(pd.DataFrame(rows), crs="EPSG:4326"), q, wdpa_pids=set())
    lay = dict(zip(gdf["feature_id"], gdf["layer_id"]))
    assert lay == {"mpatlas:10": "mpatlas.full", "mpatlas:11": "mpatlas.high", "mpatlas:12": "mpatlas.other",
                   "mpatlas:13": "mpatlas.unassessed", "mpatlas:14": "mpatlas.unassessed",
                   "mpatlas:15": "mpatlas.full"}
    assert gdf.set_index("feature_id").loc["mpatlas:10", "valid_from"] == "2008-12"
    # literal "None" wdpa_pid is treated as missing, not as a broken link
    assert "wdpa_pid_not_in_wdpa" not in q.report("mpatlas", 6)["categories"]["referential_consistency"]["by_type"]


def test_mpatlas_shared_geometry_conflicting_levels_unresolved():
    """Scientific remediation 2026-12-15: zones with one identical polygon but conflicting level
    classes (full/high vs lower/none; e.g. S-H Wadden Sea 3859 full, 3860/3861 incompatible) go to
    mpatlas.unresolved with their levels kept; same-class identical shapes stay as they are."""
    wadden = box(8.0, 54.0, 9.0, 55.0)
    same = box(0.0, 0.0, 1.0, 1.0)
    rows = []
    for zid, lvl, geom, name in [(3859, "full", wadden, "No Take Zone"), (3860, "incompatible", wadden, "Zone 2"),
                                 (3861, "incompatible", shapely.Polygon(list(wadden.exterior.coords)[::-1]), "Zone 3"),
                                 (1, "light", same, "A"), (2, "light", same, "B"),
                                 (3, "full", box(2.0, 0.0, 3.0, 1.0), "Alone")]:
        rows.append({"zone_id": float(zid), "assessment_id": zid, "site_id": float(zid), "name": name,
                     "site_name": "S", "designation": "Zone", "country": "DEU", "sovereign": "DEU",
                     "protection_mpaguide_level": lvl, "establishment_stage": "actively managed",
                     "implemented_date": "2008", "designated_date": "2006", "wdpa_pid": "None", "geometry": geom})
    q = C.Quality()
    gdf, _ = mpatlas.curate(gpd.GeoDataFrame(pd.DataFrame(rows), crs="EPSG:4326"), q, wdpa_pids=set())
    g = gdf.set_index("feature_id")
    for fid, lvl in (("mpatlas:3859", "full"), ("mpatlas:3860", "incompatible"), ("mpatlas:3861", "incompatible")):
        assert g.loc[fid, "layer_id"] == "mpatlas.unresolved" and g.loc[fid, "protection_level"] == lvl
        attrs = json.loads(g.loc[fid, "attrs"])
        assert attrs["level_resolution"] == "unresolved_shared_geometry" and attrs["zone_id"] is not None
    assert g.loc["mpatlas:1", "layer_id"] == g.loc["mpatlas:2", "layer_id"] == "mpatlas.other"
    assert g.loc["mpatlas:3", "layer_id"] == "mpatlas.full"
    rep = q.report("mpatlas", len(rows))
    assert rep["categories"]["referential_consistency"]["by_check"]["unresolved_shared_geometry"] == 3
    st = rep["stats"]["unresolved_shared_geometry"]
    assert st["records"] == 3 and st["groups"] == 1 and st["km2"] > 7000  # one 1x1 degree polygon, counted once


def test_eez_units():
    base = {k: None for k in ("ISO_SOV1", "ISO_SOV2", "ISO_SOV3", "ISO_TER1", "ISO_TER2", "ISO_TER3",
                              "TERRITORY1", "TERRITORY2", "TERRITORY3", "EEZ")}
    rows = [
        dict(base, MRGID=1, MarRegion="French part of X", ISO_SOV1="FRA", ISO_TER1="REU", TERRITORY1="Réunion",
             EEZ="French EEZ", EEZ_MRGID=5, IHO_Sea="X", IHO_MRGID=9, AREA_KM2=1.0, geometry=box(55, -21, 56, -20)),
        dict(base, MRGID=2, MarRegion="United States part of Y (Alaska)", ISO_SOV1="USA", TERRITORY1="Alaska",
             EEZ="US EEZ", EEZ_MRGID=6, IHO_Sea="Y", IHO_MRGID=8, AREA_KM2=1.0, geometry=box(-170, 55, -169, 56)),
        dict(base, MRGID=3, MarRegion="High Seas of Z", EEZ=None, EEZ_MRGID=0, IHO_Sea="Z", IHO_MRGID=7,
             AREA_KM2=1.0, geometry=box(-30, 0, -29, 1)),
        dict(base, MRGID=4, MarRegion="Joint regime area: A / B", ISO_SOV1="BRB", ISO_SOV2="GUY",
             ISO_TER1="BRB", ISO_TER2="GUY", EEZ="Joint regime area Barbados / Guyana", EEZ_MRGID=11,
             IHO_Sea="W", IHO_MRGID=6, AREA_KM2=1.0, geometry=box(-58, 9, -57, 10)),
    ]
    m49 = pd.DataFrame({"alpha-3": ["REU", "USA", "BRB", "GUY"], "region": ["Africa", "Americas", "Americas", "Americas"],
                        "sub-region": ["Sub-Saharan Africa", "Northern America", "Latin America and the Caribbean",
                                       "Latin America and the Caribbean"],
                        "intermediate-region": ["Eastern Africa", "", "Caribbean", "South America"]}).set_index("alpha-3")
    q = C.Quality()
    gdf, _ = eez.curate(gpd.GeoDataFrame(pd.DataFrame(rows), crs="EPSG:4326"), q, m49)
    u = gdf.set_index("unit_id")
    assert u.loc[1, "territories"] == ["REU"] and u.loc[1, "un_region"] == "Africa"
    assert u.loc[2, "territories"] == ["USA"] and u.loc[2, "un_subregion"] == "Northern America"
    assert bool(u.loc[3, "is_high_seas"]) and u.loc[3, "sovereigns"] == [] and pd.isna(u.loc[3, "eez_mrgid"])
    assert u.loc[4, "sovereigns"] == ["BRB", "GUY"] and u.loc[4, "designation"] == "Joint regime"
    assert (gdf["area_km2"] > 5000).all()
    assert gdf["unit_id"].dtype == "int32"


def test_eez_units_are_a_partition():
    # 2026-12-15: Marine Regions draws each joint regime ON TOP of the national EEZ pieces it
    # is shared from (227,946 km2 in v5), so that water was counted twice in world, region and
    # even single-country totals. The joint piece keeps the shared water; the national piece
    # loses exactly the overlap; a claim piece wins over an EEZ piece; untouched pieces keep
    # their geometry object (same area, same faces).
    base = {k: None for k in ("ISO_SOV2", "ISO_SOV3", "ISO_TER1", "ISO_TER2", "ISO_TER3",
                              "TERRITORY1", "TERRITORY2", "TERRITORY3")}
    rows = [
        dict(base, MRGID=10, MarRegion="Senegalese part of X", ISO_SOV1="SEN", EEZ="Senegalese EEZ", EEZ_MRGID=1,
             IHO_Sea="X", IHO_MRGID=9, AREA_KM2=1.0, geometry=box(-20, 12, -17, 15)),
        dict(base, MRGID=11, MarRegion="Bissau-Guinean part of X", ISO_SOV1="GNB", EEZ="Bissau-Guinean EEZ",
             EEZ_MRGID=2, IHO_Sea="X", IHO_MRGID=9, AREA_KM2=1.0, geometry=box(-20, 10, -17, 12)),
        dict(base, MRGID=5, MarRegion="Joint regime area: Senegal / Guinea-Bissau part of X", ISO_SOV1="SEN",
             ISO_SOV2="GNB", EEZ="Joint regime area: Senegal / Guinea-Bissau", EEZ_MRGID=3, IHO_Sea="X",
             IHO_MRGID=9, AREA_KM2=1.0, geometry=box(-20, 11, -18, 13)),
        dict(base, MRGID=20, MarRegion="Greek part of Y", ISO_SOV1="GRC", EEZ="Greek EEZ", EEZ_MRGID=4,
             IHO_Sea="Y", IHO_MRGID=8, AREA_KM2=1.0, geometry=box(25, 33, 27, 35)),
        dict(base, MRGID=21, MarRegion="Overlapping claim: Egypt / Libya part of Y", ISO_SOV1="EGY",
             ISO_SOV2="LBY", EEZ="Overlapping claim: Egypt / Libya", EEZ_MRGID=7, IHO_Sea="Y", IHO_MRGID=8,
             AREA_KM2=1.0, geometry=box(26, 32, 28, 34)),
        dict(base, MRGID=30, MarRegion="Lonely part of Z", ISO_SOV1="FRA", EEZ="French EEZ", EEZ_MRGID=6,
             IHO_Sea="Z", IHO_MRGID=7, AREA_KM2=1.0, geometry=box(55, -21, 56, -20)),
    ]
    raw = gpd.GeoDataFrame(pd.DataFrame(rows), crs="EPSG:4326")
    full = {int(r["MRGID"]): C.geodesic_area_km2(r["geometry"]) for r in rows}
    q = C.Quality()
    gdf, _ = eez.curate(raw, q, None)
    u = gdf.set_index("unit_id")
    cut = lambda a, b: C.geodesic_area_km2(a.difference(b))  # same vertices as the unit
    assert u.loc[5, "area_km2"] == pytest.approx(full[5], rel=1e-9)  # the joint piece keeps all
    assert u.loc[10, "area_km2"] == pytest.approx(cut(rows[0]["geometry"], rows[2]["geometry"]), rel=1e-9)
    assert u.loc[11, "area_km2"] == pytest.approx(cut(rows[1]["geometry"], rows[2]["geometry"]), rel=1e-9)
    assert u.loc[21, "area_km2"] == pytest.approx(full[21], rel=1e-9)
    assert u.loc[20, "area_km2"] == pytest.approx(cut(rows[3]["geometry"], rows[4]["geometry"]), rel=1e-9)
    # Senegal loses about the joint overlap (1 x 2 degrees, ~1/3 of its piece)
    assert full[10] - u.loc[10, "area_km2"] == pytest.approx(C.geodesic_area_km2(box(-20, 12, -18, 13)), rel=5e-3)
    assert u.loc[30, "geometry"] is not None and u.loc[30, "area_km2"] == pytest.approx(full[30], rel=1e-12)
    # no two units share water any more
    g = gdf.geometry.values
    for i in range(len(g)):
        for j in range(i + 1, len(g)):
            assert C.geodesic_area_km2(g[i].intersection(g[j])) < eez.MIN_OVERLAP_KM2
    fixed = [e for e in q.entries if e["defect_type"] == "unit_overlap_removed"]
    assert sorted(e["feature_id"] for e in fixed) == ["unit:10", "unit:11", "unit:20"]
    # an untouched piece is returned as the very same geometry object
    new, cuts = eez.partition(raw.geometry.values, ["EEZ"] * 2 + ["Joint regime", "EEZ", "Overlapping claim", "EEZ"],
                              raw["MRGID"].values)
    assert new[5] is raw.geometry.values[5] and new[2] is raw.geometry.values[2]
    assert sorted(cuts) == [(10, 5), (11, 5), (20, 21)]


# ---------------------------------------------------------------------------------------
# Real data samples
# ---------------------------------------------------------------------------------------
def _contract(gdf, prefix):
    assert gdf["feature_id"].is_unique
    assert gdf["feature_id"].str.startswith(prefix).all()
    assert set(gdf["layer_id"]) <= LAYER_IDS
    assert set(gdf["geometry_kind"]) <= {"polygon", "point"}
    poly = gdf[gdf["geometry_kind"] == "polygon"]
    assert poly.geometry.is_valid.all()
    b = poly.geometry.bounds
    assert (b.minx >= -180).all() and (b.maxx <= 180).all() and (b.miny >= -90).all() and (b.maxy <= 90).all()
    assert gdf["iso3"].map(lambda v: isinstance(v, list) and all(x in C.ISO3_CODES for x in v)).all()
    gdf["attrs"].map(json.loads)


@needs_raw
def test_wdpa_real_sample():
    poly, pt = wdpa.read_raw(max_features=300)
    q = C.Quality()
    out, _ = wdpa.curate(poly, pt, q)
    for ds, (kept, _) in out.items():
        _contract(kept, "wdpa:")
    assert len(out["wdpa-mpa"][0]) + len(out["wdpa-oecm"][0]) >= 0.98 * (len(poly) + len(pt))


@needs_raw
def test_mpatlas_real_sample():
    raw = mpatlas.read_raw(max_features=300)
    gdf, _ = mpatlas.curate(raw, C.Quality())
    _contract(gdf, "mpatlas:")


@needs_raw
def test_ebsa_real_full():
    raw = ebsa.read_raw()
    assert len(raw) == 336
    gdf, quar = ebsa.curate(raw, C.Quality())
    _contract(gdf, "ebsa:")
    assert len(gdf) == 336 and len(quar) == 0


@needs_raw
def test_eez_real_sample():
    raw = eez.read_raw(max_features=25)
    gdf, _ = eez.curate(raw, C.Quality(), eez.load_m49())
    assert gdf["unit_id"].is_unique and gdf.geometry.is_valid.all()
    assert gdf["sovereigns"].map(lambda v: all(x in C.ISO3_CODES for x in v)).all()


def test_write_dataset_outputs(tmp_path):
    g = _std(3)
    q = C.Quality()
    kept, quar = C.clean_geometries(g, q)
    res = C.write_dataset("t", kept, quar, q, raw_count=3)
    cur = gpd.read_parquet(res.paths["curated"])
    assert cur.crs.to_epsg() == 4326
    assert {"feature_id", "dataset_id", "name", "iso3", "layer_id", "geometry_kind", "geometry"} <= set(cur.columns)
    rep = json.loads(Path(res.paths["quality"]).read_text())
    assert set(rep["categories"]) == set(C.QUALITY_CATEGORIES)
    for v in rep["categories"].values():
        assert {"count", "fixed", "flagged", "quarantined", "examples"} <= set(v) and len(v["examples"]) <= 5
    feats = pd.read_parquet(res.paths["features"])
    assert "geometry" not in feats.columns and len(feats["bbox"].iloc[0]) == 4


def test_places_build(tmp_path):
    from pipeline.build import places

    base = {k: None for k in ("ISO_SOV2", "ISO_SOV3", "ISO_TER2", "ISO_TER3", "TERRITORY2", "TERRITORY3")}
    rows = [
        dict(base, MRGID=1, MarRegion="French part of the Caribbean Sea (Martinique)", ISO_SOV1="FRA", SOVEREIGN1="France",
             ISO_TER1="MTQ", TERRITORY1="Martinique", EEZ="Martinique EEZ", EEZ_MRGID=5, IHO_Sea="Caribbean Sea",
             IHO_MRGID=9, AREA_KM2=1.0, geometry=box(-62, 14, -61, 15)),
        dict(base, MRGID=2, MarRegion="Fijian part of the South Pacific Ocean", ISO_SOV1="FJI", SOVEREIGN1="Fiji",
             ISO_TER1="FJI", TERRITORY1="Fiji", EEZ="Fiji EEZ", EEZ_MRGID=6, IHO_Sea="South Pacific Ocean",
             IHO_MRGID=8, AREA_KM2=1.0, geometry=MultiPolygon([box(178, -18, 180, -16), box(-180, -18, -179, -16)])),
        dict(base, MRGID=3, MarRegion="High Seas of the Arctic Ocean", ISO_SOV1=None, SOVEREIGN1=None, ISO_TER1=None,
             TERRITORY1=None, EEZ=None, EEZ_MRGID=0, IHO_Sea="Arctic Ocean", IHO_MRGID=7, AREA_KM2=1.0,
             geometry=box(0, 85, 10, 89)),
    ]
    m49 = tmp_path / "m49.csv"
    pd.DataFrame({"name": ["Martinique", "Fiji", "France"], "alpha-3": ["MTQ", "FJI", "FRA"],
                  "region": ["Americas", "Oceania", "Europe"],
                  "sub-region": ["Latin America and the Caribbean", "Melanesia", "Western Europe"],
                  "intermediate-region": ["Caribbean", "", ""]}).to_csv(m49, index=False)
    gdf, _ = eez.curate(gpd.GeoDataFrame(pd.DataFrame(rows), crs="EPSG:4326"), C.Quality(), eez.load_m49(m49))
    cur = tmp_path / "curated"
    cur.mkdir()
    gdf.to_parquet(cur / "eez.parquet")
    _, pl = places.build(cur, tmp_path / "release", m49)
    p = pl.set_index("place_id")
    assert list(p.loc["country:FRA", "unit_ids"]) == [1] and p.loc["country:MTQ", "kind"] == "territory"
    assert "country:FRA" in list(p.loc["country:MTQ", "parent_ids"])
    assert "Latin America" in list(p.loc["region:latin-america-and-the-caribbean", "aliases"])
    assert list(p.loc["region:arctic", "unit_ids"]) == [3] and list(p.loc["highseas:all", "unit_ids"]) == [3]
    bb = p.loc["country:FJI", "bbox"]
    assert bb[0] > bb[2]  # crosses the antimeridian
    assert (tmp_path / "release" / "tables" / "units.parquet").exists()


def test_pole_area_is_finite():
    g = shapely.segmentize(box(-180, 80, 180, 90), 1.0)  # ring runs along the North Pole
    a = C.geodesic_area_km2(g)
    assert math.isfinite(a) and abs(a - 3_900_000) / 3_900_000 < 0.02


def test_wdpa_layers_discovered_from_renamed_drop(tmp_path):
    """REQ-56: the 12-05 refresh renames layers; nothing may be hard-coded."""
    poly, pt = _wdpa_frames(3)
    gdb = tmp_path / "WDPA_WDOECM_Dec2026_Public_marine" / "WDPA_WDOECM_Dec2026_Public_marine.gdb"
    gdb.parent.mkdir()
    import pyogrio
    pyogrio.write_dataframe(poly, str(gdb), layer="WDPA_WDOECM_poly_Dec2026_marine", driver="OpenFileGDB")
    pyogrio.write_dataframe(pt, str(gdb), layer="WDPA_WDOECM_point_Dec2026_marine", driver="OpenFileGDB",
                            append=True)
    src = wdpa.locate(tmp_path)
    assert (src.poly_layer, src.point_layer, src.version, src.release_date) == (
        "WDPA_WDOECM_poly_Dec2026_marine", "WDPA_WDOECM_point_Dec2026_marine", "Dec2026", "2026-12")
    p2, t2 = wdpa.read_raw(tmp_path)
    assert len(p2) == 3 and len(t2) == 2


def _units_index(tmp_path):
    rows = [{"territories": ["FRA"], "sovereigns": ["FRA"], "is_high_seas": False, "geometry": box(0, 40, 10, 50)},
            {"territories": [], "sovereigns": [], "is_high_seas": True, "geometry": box(-40, 0, -20, 20)}]
    p = tmp_path / "eez.parquet"
    gpd.GeoDataFrame(pd.DataFrame(rows), crs="EPSG:4326").to_parquet(p)
    return C.load_units_index(p)


def test_unrecoverable_iso3_from_location_or_quarantine(tmp_path):
    poly, pt = _wdpa_frames(4)
    poly.loc[2, ["ISO3", "PRNT_ISO3"]] = ["ZZZ", "ZZZ"]                     # inside the FRA unit
    poly.loc[3, ["ISO3", "PRNT_ISO3"]] = [None, None]
    poly.loc[3, "geometry"] = MultiPolygon([box(-30, 10, -29, 11)])        # high seas
    q = C.Quality()
    out, _ = wdpa.curate(poly, pt, q, units=_units_index(tmp_path))
    m = out["wdpa-mpa"][0].set_index("feature_id")
    assert m.loc["wdpa:1002", "iso3"] == ["FRA"]
    assert m.loc["wdpa:1003", "iso3"] == [] and json.loads(m.loc["wdpa:1003", "attrs"])["jurisdiction"] == "ABNJ"
    rep = q.report("wdpa-mpa", 6)["categories"]
    assert rep["referential_consistency"]["by_type"]["invalid_iso3"]["fixed"] == 1
    assert rep["completeness"]["by_type"]["missing_iso3"]["fixed"] == 1
    # no unit index: quarantined, never kept with a bad code
    q2 = C.Quality()
    out2, _ = wdpa.curate(poly, pt, q2, units=None) if C.load_units_index() is None else (None, None)
    if out2 is not None:
        kept, quar = out2["wdpa-mpa"]
        assert {"wdpa:1002", "wdpa:1003"} <= set(quar["feature_id"]) and "wdpa:1002" not in set(kept["feature_id"])


def test_report_by_check_and_features_area(tmp_path):
    g = _std(2)
    g.loc[0, "geometry"] = Polygon([(0, 0), (1, 1), (0, 1), (1, 0), (0, 0)])
    q = C.Quality()
    kept, quar = C.clean_geometries(g, q)
    res = C.write_dataset("t", kept, quar, q, raw_count=2)
    rep = json.loads(Path(res.paths["quality"]).read_text())
    assert rep["categories"]["outliers"]["by_check"]["invalid_geometry"] == 1
    assert rep["categories"]["uniqueness"]["by_check"]["exact_duplicate"] == 0
    feats = pd.read_parquet(res.paths["features"])
    assert feats["area_km2"].dtype == "float64" and (feats["area_km2"] > 1000).all()


def test_kba_marine_scope(tmp_path, monkeypatch):
    """KBA: high-seas '---' code, case-normalised status, and the sea clip + threshold."""
    import geopandas as gpd
    import pandas as pd
    from shapely.geometry import Point, box
    from pipeline.adapters import common as C, kba

    # Sea = x in [0, 10]; land = x < 0.
    monkeypatch.setenv("GDSC_BUILD_DIR", str(tmp_path))
    C._UNITS_CACHE.clear()
    (tmp_path / "curated").mkdir()
    gpd.GeoDataFrame({"territories": [["FRA"]], "sovereigns": [["FRA"]], "is_high_seas": [False]},
                     geometry=[box(0, 0, 10, 10)], crs="EPSG:4326").to_parquet(tmp_path / "curated" / "eez.parquet")
    base = {"Region": "Europe", "Country": "France", "NatName": None, "KbaStatus": "Confirmed",
            "KbaClass": "Global", "SitAreaKM2": 1.0, "RepAreaKM2": None}
    raw = gpd.GeoDataFrame(pd.DataFrame([
        {**base, "SitRecID": 1, "IntName": "Marine", "ISO3": "FRA", "_kind": "polygon", "_file": "POL"},
        {**base, "SitRecID": 2, "IntName": "Inland", "ISO3": "FRA", "_kind": "polygon", "_file": "POL"},
        {**base, "SitRecID": 3, "IntName": "Coast sliver", "ISO3": "FRA", "_kind": "polygon", "_file": "POL"},
        {**base, "SitRecID": 4, "IntName": "Half at sea", "ISO3": "---", "_kind": "polygon", "_file": "POL",
         "KbaStatus": "confirmed"},
        {**base, "SitRecID": 5, "IntName": "Point at sea", "ISO3": "FRA", "_kind": "point", "_file": "PNT"},
    ]), geometry=[box(1, 1, 2, 2), box(-3, 1, -2, 2), box(-5, 1, 0.1, 2), box(-1, 3, 1, 4), Point(5, 5)],
        crs="EPSG:4326")
    q = C.Quality()
    gdf, _ = kba.curate(raw, q)
    marine, out = kba.marine_scope(gdf, workers=1)
    kept = dict(zip(marine.feature_id, marine.geometry))
    assert set(kept) == {"kba:1", "kba:4", "kba:5"}
    assert set(out.feature_id) == {"kba:2", "kba:3"}  # no sea; sea part < 5% of the site
    assert kept["kba:4"].bounds[0] >= 0  # clipped to the sea
    half = marine.set_index("feature_id").loc["kba:4"]
    assert list(half.iso3) == [] and '"jurisdiction": "ABNJ"' in half["attrs"]
    assert abs(__import__("json").loads(half["attrs"])["marine_share"] - 0.5) < 0.01
    assert not [e for e in q.entries if e["defect_type"] == "invalid_iso3"]
    # lower-case "confirmed" is a spelling normalisation (a note), not a fixed defect
    assert not [e for e in q.entries if e["defect_type"] == "status_case_normalised"]
    assert any("KbaStatus normalised: 1 " in n for n in q.notes["kba"])
    C._UNITS_CACHE.clear()


def test_upcoming_caveats_name_the_upcoming_date():
    """A caveat an upcoming dataset carries must not name another date than its release_date
    (the GFW caveat said 2026-12-05 after GFW moved to 2026-11-29)."""
    import re

    from pipeline.adapters.__main__ import CAVEATS, UPCOMING
    for d in UPCOMING:
        for code in d["caveats"]:
            dates = re.findall(r"\d{4}-\d{2}-\d{2}", CAVEATS.get(code, ""))
            assert all(x == d["release_date"] for x in dates), (code, dates, d["release_date"])


# --- ISRA (2026-12-05) ---------------------------------------------------------------

def test_isra_region_labels_get_their_number():
    from pipeline.adapters import isra
    m = isra.region_map(["Region 01 – Polar Waters", "Polar Waters",
                         "Region 03 – Mediterranean & Black Seas", "Mediterranean and Black Seas"])
    assert m["Polar Waters"] == "Region 01 – Polar Waters"
    assert m["Mediterranean and Black Seas"] == "Region 03 – Mediterranean & Black Seas"


def test_isra_buffers_and_misnamed_buffers():
    from pipeline.adapters import isra
    inner, outer = box(0, 0, 1, 1), box(-1, -1, 2, 2).difference(box(0, 0, 1, 1))
    shp = gpd.GeoDataFrame({
        "isra_code": ["ISRA1AAA0001", "ISRA1AAA0001", "ISRA1BBB0002", "ISRA1BBB0002"],
        "Name": ["A ISRA", "recommended buffer", "B ISRA", "B ISRA"],  # B: buffer carries the ISRA name
    }, geometry=[inner, outer, inner, outer], crs="EPSG:4326")
    q = C.Quality()
    out = isra.label_rows(shp, q)
    assert list(out["_role"]) == ["isra", "buffer", "isra", "buffer"]
    assert any(e["defect_type"] == "buffer_named_as_isra" for e in q.entries)

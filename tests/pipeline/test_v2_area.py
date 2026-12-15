"""Draw-area analysis (ocean_core.area) on the synthetic world of v2_world.py. Run from solution/:

    uv run --project pipeline pytest tests/pipeline/test_v2_area.py -q

The pipeline builds the grid tables (pipeline/v2/build/grid.py area_tables) into a temporary
release; analyze_area reads them with pyarrow and shapely only, as on the server.
"""
from __future__ import annotations

import json
import time

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
from shapely.geometry import MultiPolygon, box, mapping, Polygon

from pipeline.adapters import common as C
from ocean_core import area as AREA
from ocean_core import indicators as IND
from ocean_core.release import Release


def _release_tables(release, units: list[dict], places: list[dict]) -> None:
    """The v1 tables a Release needs besides faces/combos (built by faces.build)."""
    t = release / "tables"
    (release / "manifest.json").write_text(json.dumps({"release": "test.1"}), encoding="utf-8")
    base = {"eez_mrgid": None, "eez_name": None, "iho_sea": None, "iho_mrgid": None, "un_region": None,
            "un_subregion": None}
    pd.DataFrame([{**base, **u} for u in units]).to_parquet(t / "units.parquet", index=False)
    pd.DataFrame([{"iso3": None, "bbox": None, "parent_ids": [], "aliases": [], **p} for p in places]).to_parquet(
        t / "places.parquet", index=False)


@pytest.fixture
def world(tmp_path, monkeypatch):
    from tests.pipeline.v2_world import make_world
    from pipeline.build import faces
    from pipeline.build import pressure as P
    from pipeline.v2.build import grid
    w = make_world(tmp_path, monkeypatch)
    rel = w["release"]
    _release_tables(rel, [
        {"unit_id": 1, "eez_mrgid": 8325, "eez_name": "Fiji EEZ", "sovereigns": ["FJI"], "territories": ["FJI"],
         "is_high_seas": False, "area_km2": C.geodesic_area_km2(box(0, 0, 2, 2))},
        {"unit_id": 2, "sovereigns": [], "territories": [], "is_high_seas": True,
         "area_km2": C.geodesic_area_km2(box(2, 0, 4, 2))}],
        [{"place_id": "country:FJI", "kind": "country", "name": "Fiji", "iso3": "FJI", "unit_ids": [1]},
         {"place_id": "eez:8325", "kind": "eez", "name": "Fiji EEZ", "iso3": "FJI", "unit_ids": [1]},
         {"place_id": "highseas:pacific", "kind": "highseas", "name": "High seas (Pacific)", "unit_ids": [2]}])
    site = box(0.5, 0.5, 3, 1.5)
    area, prot = C.geodesic_area_km2(site), C.geodesic_area_km2(box(0.5, 0.5, 1, 1))
    pd.DataFrame({"feature_id": ["ebsa:0"], "dataset_id": ["ebsa"], "layer_id": ["ebsa"], "name": ["Test EBSA"],
                  "iso3": [[]], "area_km2": [area], "protected_km2": [prot], "protected_share": [prot / area],
                  "is_gap": [False], "bbox": [[0.5, 0.5, 3, 1.5]], "unit_ids": [[1, 2]]}).to_parquet(
        rel / "tables" / "sites.parquet", index=False)
    # GFW: 100 h/yr in two cells of unit 1, 50 h/yr in one high-seas cell
    cp = P.cells_path()
    cp.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame({"ix": np.array([1800, 1801, 1830], "int16"), "iy": np.array([900, 900, 905], "int16"),
                  "fishing_hours": [100.0, 100.0, 50.0], "sea_km2": [123.6, 123.6, 123.6]}).to_parquet(cp)
    pd.DataFrame({"unit_id": [1], "combo_id": [0], "geartype": ["x"], "fishing_hours": [200.0]}).to_parquet(
        rel / "tables" / "pressure_faces.parquet", index=False)
    (rel / "tables" / "pressure_meta.json").write_text(json.dumps(
        {"window": [2020, 2024], "level_thresholds": {"medium": 0.001, "high": 0.003, "very_high": 1.0}}))
    faces.add_layers(w["v2_curated"], rel / "v2", w["work"], 1, "t.1", ["seamounts", "isa.crusts", "isa.apei"])
    grid.build(w["work"], 1)
    AREA.reset()
    w["rel"] = Release(rel)
    return w


def _poly(coords) -> dict:
    return {"type": "Feature", "properties": {}, "geometry": {"type": "Polygon", "coordinates": [coords]}}


def test_tables_are_written_sorted_and_compact(world):
    t = world["release"] / "v2" / "tables"
    gc = pd.read_parquet(t / "grid_cells.parquet")
    assert str(gc.ix.dtype) == "int16" and str(gc.iy.dtype) == "int16" and str(gc.area_km2.dtype) == "float32"
    assert (np.diff(gc.iy.to_numpy().astype(int) * 3600 + gc.ix.to_numpy()) >= 0).all()
    sc = pd.read_parquet(t / "site_cells.parquet")
    assert set(sc.feature_id) == {"ebsa:0"}
    gv = pd.read_parquet(t / "grid_values.parquet")
    assert gv.fishing_hours.sum() == pytest.approx(250.0)
    assert gv.shipping_per_year.isna().all()  # shipping not built: null, never 0
    assert gv.port_km.notna().any() and gv.coral_km2.sum() > 0 and gv.meow_id.notna().any()
    meta = json.loads((t / "grid_meta.json").read_text())
    assert meta["area_tables"]["values_built"]["fishing_hours"] and not meta["area_tables"]["values_built"]["shipping_per_year"]
    assert (t / "grid_cells_v2.parquet").exists() and (t / "grid_points.parquet").exists()


def test_polygon_equal_to_a_unit_matches_its_indicators(world):
    res = AREA.analyze_area(_poly([[0, 0], [2, 0], [2, 2], [0, 2], [0, 0]]), release=world["release"])
    ref = {r["indicator"]: r for r in IND.compute_indicators(world["rel"], ["country:FJI"])["indicators"]}
    assert res["status"] == "ok" and res["approximate"] is True
    assert res["sea_km2"] == pytest.approx(world["rel"].units[1].area_km2, rel=0.005)
    assert res["land_km2"] < 0.005 * res["sea_km2"]
    ind = res["indicators"]
    for name in ("pct_protected", "pct_highly_protected", "pct_important_protected"):
        assert ind[name]["value"] == pytest.approx(ref[name]["value"], abs=0.005), name
        assert ind[name]["status"] == ref[name]["status"]
    assert ind["pct_protected"]["value"] == pytest.approx(0.25, abs=0.005)
    assert ind["fishing_hours_per_year"]["value"] == pytest.approx(200.0)
    assert ind["fishing_level"]["value"] == "high"  # 200 h / ~49,400 km2 = 0.004 h/km2/yr
    ids = [p["place_id"] for p in res["places"]]
    assert ids[0] == "country:FJI" and "eez:8325" in ids and "highseas:pacific" not in ids
    s = res["sites"][0]
    assert s["id"] == "ebsa:0" and s["share_of_site_inside"] == pytest.approx(0.6, abs=0.01) and s["is_gap"] is False
    wi = res["what_if"]
    assert wi["scope_place_ids"] == ["country:FJI"] and wi["scope_pct_after"] == pytest.approx(1.0, abs=0.005)
    assert wi["gain_km2"] == pytest.approx(0.75 * res["sea_km2"], rel=0.01)
    ctx = res["context"]
    assert ctx["vents"]["count"] == 2 and ctx["seamounts"]["count"] == 1
    assert ctx["coral_km2"]["value"] > 0 and ctx["bioregions"][0]["bioregion_id"] == 1  # MEOW "Fiji Islands"
    assert ctx["shipping"]["status"] == "not_available_yet" and ctx["shipping"]["positions_per_year"] is None
    assert ctx["port_distance_km"]["min"] is not None
    assert ctx["isa_claims_km2"]["value"] == pytest.approx(0.0)


def test_high_seas_triangle(world):
    tri = [[2.5, 0.2], [3.9, 0.2], [3.2, 1.9], [2.5, 0.2]]
    res = AREA.analyze_area({"type": "Polygon", "coordinates": [tri]}, release=world["release"])
    exact = C.geodesic_area_km2(Polygon(tri))
    assert res["sea_km2"] == pytest.approx(exact, rel=0.005) and res["area_km2"] == pytest.approx(exact, rel=0.005)
    assert [p["place_id"] for p in res["places"]] == ["highseas:pacific"]
    ind = res["indicators"]
    assert ind["pct_protected"]["value"] == 0.0 and ind["pct_protected"]["status"] == "ok"
    # No protection recorded in either source: 0 with status ok and a caveat (no record, not proof
    # of absence). Before 2026-12-15 the country proxy made every high-seas piece "not_assessed".
    h = ind["pct_highly_protected"]
    assert h["value"] == 0.0 and h["status"] == "ok" and "no_protection_recorded" in h["caveats"]
    assert res["context"]["isa_claims_km2"]["value"] > 0 and res["context"]["isa_claims_km2"]["by_mineral_km2"]["crusts"] > 0
    assert res["what_if"]["scope_place_ids"] == ["highseas:pacific"]


def test_all_land_polygon_has_no_fake_percentages(world):
    res = AREA.analyze_area(_poly([[10, 10], [11, 10], [11, 11], [10, 11], [10, 10]]), release=world["release"])
    assert res["status"] == "not_assessed" and res["sea_km2"] == 0.0 and res["land_km2"] > 12000
    for name in ("pct_protected", "pct_highly_protected", "pct_important", "pct_important_protected",
                 "fishing_hours_per_year"):
        assert res["indicators"][name]["value"] is None, name
    assert "no_sea" in [w["code"] for w in res["warnings"]]
    assert res["places"] == [] and res["sites"] == [] and res["what_if"] is None


def test_small_area_and_land_warnings(world):
    res = AREA.analyze_area(_poly([[1.93, 1.0], [2.07, 1.0], [2.07, 1.05], [1.93, 1.05], [1.93, 1.0]]),
                            release=world["release"])
    assert "small_area" in [w["code"] for w in res["warnings"]]
    res = AREA.analyze_area(_poly([[3, 1], [5, 1], [5, 1.5], [3, 1.5], [3, 1]]), release=world["release"])
    codes = [w["code"] for w in res["warnings"]]
    assert "land_left_out" in codes and res["land_km2"] == pytest.approx(res["sea_km2"], rel=0.01)


def test_not_available_yet_without_grid_tables(tmp_path):
    AREA.reset()
    poly = _poly([[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]])
    res = AREA.analyze_area(poly, release=tmp_path)
    assert res["status"] == "not_available_yet"
    assert res["area_km2"] == pytest.approx(C.geodesic_area_km2(box(0, 0, 1, 1)), rel=0.005)
    assert res["sea_km2"] is None and res["indicators"]["pct_protected"]["value"] is None
    assert res["indicators"]["pct_protected"]["status"] == "not_available_yet"


def test_rejects_non_polygons_and_bad_coordinates():
    from ocean_core.errors import InvalidParameter
    with pytest.raises(InvalidParameter):
        AREA.analyze_area({"type": "Point", "coordinates": [0, 0]})
    with pytest.raises(InvalidParameter):
        AREA.analyze_area(_poly([[0, 0], [1, 0], [1, 95], [0, 0]]))
    with pytest.raises(InvalidParameter):
        AREA.analyze_area("not json")


# -- the cell cut itself -----------------------------------------------------------------
def test_cell_weights_add_up_to_the_polygon():
    outer = [(-10.03, -5.01), (7.77, -4.2), (3.1, 3.33), (0.05, -1.0), (-6.66, 6.12), (-10.03, -5.01)]
    hole = [(-3, -2), (-1, -2), (-1, -0.5), (-3, -2)]
    g = Polygon(outer, [hole])
    keys, w = AREA.cut_cells(AREA.normalise([g])[0])
    assert (w > 0).all() and (w <= 1).all() and len(np.unique(keys)) == len(keys)
    assert w.sum() * 0.01 == pytest.approx(g.area, rel=1e-9)
    # a cell inside the hole has no weight
    hole_cell = int((-1.2 + 90) * 10) * 3600 + int((-1.4 + 180) * 10)
    assert hole_cell not in set(keys.tolist())


def test_antimeridian_split_both_notations():
    unwrapped = Polygon([(178, -1), (182, -1), (182, 1), (178, 1)])
    jumping = Polygon([(178, -1), (-178, -1), (-178, 1), (178, 1)])
    for p in (unwrapped, jumping):
        g, crossed = AREA.normalise([p])
        assert crossed and g.bounds[0] == -180 and g.bounds[2] == 180
        keys, w = AREA.cut_cells(g)
        ix = keys % 3600
        assert set(ix.tolist()) == set(range(3580, 3600)) | set(range(0, 20))
        km2 = float((w * AREA.cell_km2(keys // 3600)).sum())
        assert km2 == pytest.approx(C.geodesic_area_km2(box(178, -1, 180, 1)) * 2, rel=0.005)


def test_basin_sized_polygon_is_fast():
    g = Polygon([(-70, -55), (20, -55), (20, 65), (-10, 70), (-70, 60), (-70, -55)])
    t0 = time.perf_counter()
    keys, w = AREA.cut_cells(AREA.normalise([g])[0])
    assert time.perf_counter() - t0 < 5
    assert w.sum() * 0.01 == pytest.approx(g.area, rel=1e-9)


@pytest.fixture
def dateline(tmp_path, monkeypatch):
    """One EEZ unit across the antimeridian (178E..178W), half of it in an MPA."""
    from tests.pipeline.v2_world import _curated
    from pipeline.build import faces
    from pipeline.v2.build import grid
    build, release = tmp_path / "build", tmp_path / "release"
    monkeypatch.setenv("GDSC_BUILD_DIR", str(build))
    monkeypatch.setenv("GDSC_RELEASE_DIR", str(release))
    cur, work = build / "curated", build / "faces-work"
    cur.mkdir(parents=True)
    unit = MultiPolygon([box(178, -1, 180, 1), box(-180, -1, -178, 1)])
    gpd.GeoDataFrame({"unit_id": [7], "eez_mrgid": [1], "territories": [["FJI"]], "sovereigns": [["FJI"]],
                      "is_high_seas": [False], "area_km2": [C.geodesic_area_km2(unit)]},
                     geometry=[unit], crs="EPSG:4326").to_parquet(cur / "eez.parquet")
    _curated(cur / "wdpa-mpa.parquet", "wdpa-mpa", [
        {"geometry": MultiPolygon([box(179, -1, 180, 1), box(-180, -1, -179, 1)]), "layer_id": "wdpa.mpa.designated"}])
    faces.build(cur, release, work, workers=1, release_id="t.1")
    _release_tables(release, [{"unit_id": 7, "sovereigns": ["FJI"], "territories": ["FJI"], "is_high_seas": False,
                               "area_km2": C.geodesic_area_km2(unit)}],
                    [{"place_id": "country:FJI", "kind": "country", "name": "Fiji", "iso3": "FJI", "unit_ids": [7]}])
    grid.build(work, 1)
    AREA.reset()
    return release


def test_polygon_across_the_antimeridian(dateline):
    for coords in ([[178, -1], [182, -1], [182, 1], [178, 1], [178, -1]],
                   [[178, -1], [-178, -1], [-178, 1], [178, 1], [178, -1]]):
        res = AREA.analyze_area(_poly(coords), release=dateline)
        assert res["status"] == "ok" and "crosses_antimeridian" in [w["code"] for w in res["warnings"]]
        assert res["indicators"]["pct_protected"]["value"] == pytest.approx(0.5, abs=0.005)
        assert res["sea_km2"] == pytest.approx(C.geodesic_area_km2(box(178, -1, 180, 1)) * 2, rel=0.005)
        assert res["indicators"]["fishing_hours_per_year"]["status"] == "not_available_yet"
        assert res["context"]["vents"]["status"] == "not_available_yet"


def test_shortlist_what_if_counts_the_unprotected_site_area(world):
    # ebsa:0 = box(0.5, 0.5, 3, 1.5): 1.5 x 1 degrees in Fiji (unit 1), 1 x 1 on the high seas
    res = AREA.shortlist_what_if(["ebsa:0"], "country:FJI", release=world["release"])
    assert res["status"] == "ok" and res["approximate"] is True and res["target"] == 0.3
    site = res["sites"][0]
    # places come from the site's units (unit 1 = Fiji), not from its empty iso3 (was [] before 2026-12-14)
    assert site["id"] == "ebsa:0" and site["name"] == "Test EBSA"
    assert [p["place_id"] for p in site["places"]] == ["country:FJI"] and site["iso3"] == ["FJI"]
    assert site["places"][0]["gain_km2"] == pytest.approx(site["scope_gain_km2"], rel=1e-6)
    assert site["sea_km2"] == pytest.approx(site["area_km2"], rel=0.01)
    sc = res["scope"]
    assert sc["place_id"] == "country:FJI" and sc["pct_before"] == pytest.approx(0.25, abs=0.005)
    # the site's unprotected part inside Fiji, as a polygon drawn over it would give
    drawn = AREA.analyze_area(_poly([[0.5, 0.5], [2, 0.5], [2, 1.5], [0.5, 1.5], [0.5, 0.5]]),
                              release=world["release"])["what_if"]
    assert sc["gain_km2"] == pytest.approx(drawn["scope_gain_km2"], rel=0.01)
    assert sc["pct_after"] == pytest.approx(drawn["scope_pct_after"], abs=0.002)
    assert res["gain_km2"] > sc["gain_km2"]  # the high-seas part counts in the total, not toward Fiji
    assert any(w["code"] == "outside_scope" for w in res["warnings"])
    # a repeated id counts once; an unknown id is a 400, not a silent zero
    assert AREA.shortlist_what_if(["ebsa:0", "ebsa:0"], "country:FJI", release=world["release"])["gain_km2"] == res["gain_km2"]
    with pytest.raises(Exception) as e:
        AREA.shortlist_what_if(["ebsa:nope"], "country:FJI", release=world["release"])
    assert getattr(e.value, "code", "") == "unknown_site"


def test_shortlist_exact_site_pieces(world):
    """With site_pieces.parquet the gain is the site's exact unprotected sea in the scope."""
    from pipeline.v2.build import site_pieces
    meta = site_pieces.build(world["release"], world["build"], 1)
    AREA.reset()
    t = world["release"] / "v2" / "tables"
    assert (t / "site_pieces.parquet").exists() and (t / "site_piece_index.parquet").exists()
    assert set(pd.read_parquet(t / "site_pieces.parquet").columns) == {"piece_id", "unit_id", "protected", "area_km2"}
    assert meta["sites_gain_off_by_over_1pct_of_area"] == 0
    res = AREA.shortlist_what_if(["ebsa:0"], "country:FJI", release=world["release"])
    assert res["approximate"] is False and res["method"] == "exact site pieces" and res["warnings"][0]["code"] == "outside_scope"
    in_fiji = C.geodesic_area_km2(box(0.5, 0.5, 2, 1.5)) - C.geodesic_area_km2(box(0.5, 0.5, 1, 1))
    assert res["scope"]["gain_km2"] == pytest.approx(in_fiji, rel=1e-4)
    assert res["gain_km2"] == pytest.approx(in_fiji + C.geodesic_area_km2(box(2, 0.5, 3, 1.5)), rel=1e-4)
    site = res["sites"][0]
    assert [p["place_id"] for p in site["places"]] == ["country:FJI"] and site["in_scope"] is True
    assert site["places"][0]["sea_km2"] == pytest.approx(C.geodesic_area_km2(box(0.5, 0.5, 2, 1.5)), rel=1e-4)


@pytest.fixture
def overlap(tmp_path, monkeypatch):
    """One 0.1 x 0.1 degree Fiji unit (one grid cell), two unprotected EBSAs A = 30% and B = 30% of it
    that share 20%: designating both adds 40%, not 60% (the capped grid said 60)."""
    from tests.pipeline.v2_world import _curated
    from pipeline.build import faces
    build, release = tmp_path / "build", tmp_path / "release"
    monkeypatch.setenv("GDSC_BUILD_DIR", str(build))
    monkeypatch.setenv("GDSC_RELEASE_DIR", str(release))
    cur, work = build / "curated", build / "faces-work"
    cur.mkdir(parents=True)
    unit = box(0, 0, 0.1, 0.1)
    gpd.GeoDataFrame({"unit_id": [1], "eez_mrgid": [8325], "territories": [["FJI"]], "sovereigns": [["FJI"]],
                      "is_high_seas": [False], "area_km2": [C.geodesic_area_km2(unit)]},
                     geometry=[unit], crs="EPSG:4326").to_parquet(cur / "eez.parquet")
    _curated(cur / "wdpa-mpa.parquet", "wdpa-mpa", [{"geometry": box(0.08, 0.08, 0.1, 0.1), "layer_id": "wdpa.mpa.designated"}])
    a, b = box(0, 0, 0.03, 0.07), box(0.01, 0, 0.04, 0.07)
    _curated(cur / "ebsa.parquet", "ebsa", [{"geometry": a, "layer_id": "ebsa", "feature_id": "ebsa:A"},
                                            {"geometry": b, "layer_id": "ebsa", "feature_id": "ebsa:B"}])
    faces.build(cur, release, work, workers=1, release_id="test.1")
    _release_tables(release, [{"unit_id": 1, "eez_mrgid": 8325, "eez_name": "Fiji EEZ", "sovereigns": ["FJI"],
                               "territories": ["FJI"], "is_high_seas": False, "area_km2": C.geodesic_area_km2(unit)}],
                    [{"place_id": "country:FJI", "kind": "country", "name": "Fiji", "iso3": "FJI", "unit_ids": [1]}])
    ar = [C.geodesic_area_km2(g) for g in (a, b)]
    pd.DataFrame({"feature_id": ["ebsa:A", "ebsa:B"], "dataset_id": ["ebsa"] * 2, "layer_id": ["ebsa"] * 2,
                  "name": ["A", "B"], "iso3": [[], []], "area_km2": ar, "protected_km2": [0.0, 0.0],
                  "protected_share": [0.0, 0.0], "is_gap": [True, True], "bbox": [list(a.bounds), list(b.bounds)],
                  "unit_ids": [[1], [1]]}).to_parquet(release / "tables" / "sites.parquet", index=False)
    from pipeline.v2.build import site_pieces
    site_pieces.build(release, build, 1)
    AREA.reset()
    return {"release": release, "a": a, "b": b}


def test_shortlist_overlapping_sites_count_once(overlap):
    res = AREA.shortlist_what_if(["ebsa:A", "ebsa:B"], "country:FJI", release=overlap["release"])
    one = C.geodesic_area_km2(box(0, 0, 0.01, 0.07))  # 10% of the cell
    assert res["approximate"] is False
    assert res["scope"]["gain_km2"] == pytest.approx(4 * one, rel=1e-4)   # 40, not 60
    assert res["gain_km2"] == pytest.approx(C.geodesic_area_km2(box(0, 0, 0.04, 0.07)), rel=1e-4)
    assert [s["gain_km2"] for s in res["sites"]] == pytest.approx([3 * one, 3 * one], rel=1e-4)
    pieces = pd.read_parquet(overlap["release"] / "v2" / "tables" / "site_piece_index.parquet")
    assert pieces.groupby("piece_id").site_id.nunique().max() == 2  # the shared piece is stored once


def test_species_site_cells_keys_polygons_and_points(tmp_path, monkeypatch):
    """MPAs/OECMs/seamounts/vents for the species build: site keys like the API, polygons by
    the cells they touch, points by the one cell they fall in. (Pipeline suite: needs geopandas,
    which the backend test env does not have.)"""
    import pyarrow.parquet as pq
    from shapely.geometry import Point

    from pipeline.v2.build import grid

    v1c, v2c, gdir = tmp_path / "v1" / "curated", tmp_path / "v2curated", tmp_path / "grid"
    for d in (v1c, v2c, gdir):
        d.mkdir(parents=True)
    gpd.GeoDataFrame({"feature_id": ["wdpa:1", "wdpa:2_3"]},
                     geometry=[box(0.01, 0.01, 0.19, 0.09), Point(5.05, 5.05)], crs="EPSG:4326"
                     ).to_parquet(v1c / "wdpa-mpa.parquet")
    gpd.GeoDataFrame({"feature_id": ["vents:x"]}, geometry=[Point(-10.05, 20.05)], crs="EPSG:4326"
                     ).to_parquet(v2c / "vents.parquet")
    monkeypatch.setattr(grid.C, "build_dir", lambda: tmp_path / "v1")
    monkeypatch.setattr(grid.V, "curated_dir", lambda: v2c)
    monkeypatch.setattr(grid, "grid_dir", lambda: gdir)

    meta = grid.species_site_cells(workers=1)
    assert meta["status"] == "built" and meta["wdpa-oecm"]["status"] == "not_built"
    rows = pq.read_table(gdir / "species_site_cells.parquet").to_pylist()
    cells = {(r["feature_id"], r["ix"], r["iy"]) for r in rows}
    assert {("wdpa-mpa:1", 1800, 900), ("wdpa-mpa:1", 1801, 900)} <= cells
    assert ("wdpa-mpa:2_3", 1850, 950) in cells
    assert ("vents:x", 1699, 1100) in cells
    assert all(not r["feature_id"].startswith("wdpa:") for r in rows)

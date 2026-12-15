"""GFW adapter and pressure build step (ADR 0006), on small synthetic zips and faces.

    uv run --project pipeline pytest tests/pipeline/test_gfw.py -q
"""
from __future__ import annotations

import json
import zipfile

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
from shapely.geometry import box

from pipeline.adapters import gfw
from pipeline.build import pressure

HEADER = "date,year,month,cell_ll_lat,cell_ll_lon,flag,geartype,hours,fishing_hours,mmsi_present\n"


def _zip(d, year, months: dict[int, list[str]]):
    p = d / f"fleet-monthly-csvs-10-v3-{year}.zip"
    with zipfile.ZipFile(p, "w") as zf:
        for m, rows in months.items():
            zf.writestr(f"fleet-monthly-csvs-10-v3-{year}-{m:02d}-01.csv", HEADER + "".join(r + "\n" for r in rows))
    return p


@pytest.fixture
def env(tmp_path, monkeypatch):
    raw = tmp_path / "gfw"
    raw.mkdir()
    monkeypatch.setenv("GDSC_GFW_DIR", str(raw))
    monkeypatch.setenv("GDSC_BUILD_DIR", str(tmp_path / "build"))
    monkeypatch.setenv("GDSC_RELEASE_DIR", str(tmp_path / "release"))
    return tmp_path, raw


def test_adapter_sums_cells_and_drops_bad_rows(env):
    tmp, raw = env
    _zip(raw, 2023, {
        1: ["2023-01-01,2023,1,0.0,0.0,ESP,trawlers,10,8,1",
            "2023-01-01,2023,1,0.0,0.0,FRA,trawlers,5,2,1",        # same cell+gear, other flag: summed
            "2023-01-01,2023,1,0.0,0.0,FRA,trawlers,5,2,1",        # exact duplicate: dropped
            "2023-01-01,2023,1,0.0,0.0,ITA,trawlers,5,2,1",        # same but other flag: kept, summed
            "2023-01-01,2023,1,-0.1,179.9,ESP,set_longlines,4,4,1",
            "2023-01-01,2023,1,95.0,0.0,ESP,trawlers,1,1,1",       # off the grid: dropped
            "2023-01-01,2023,1,0.1,0.0,ESP,trawlers,1,-3,1"],      # negative hours: dropped
        2: ["2023-02-01,2023,2,0.0,0.0,ESP,,3,3,1"],                # empty gear -> unknown
    })
    out = gfw.run()
    res = out["results"][0]
    assert (res.raw_count, res.kept_count, res.quarantined_count) == (8, 5, 3)
    cells = gfw.load_cells()
    jan = cells[(cells.month == 1) & (cells.geartype == "trawlers")]
    assert len(jan) == 1 and jan.fishing_hours.iloc[0] == 12 and (jan.ix.iloc[0], jan.iy.iloc[0]) == (1800, 900)
    ll = cells[cells.geartype == "set_longlines"].iloc[0]
    assert (ll.ix, ll.iy) == (3599, 899)  # lon 179.9, lat -0.1
    assert set(cells.geartype) == {"trawlers", "set_longlines", "unknown"}
    q = json.loads((tmp / "release" / "quality" / "gfw.json").read_text())
    by = {c: q["categories"][c]["by_check"] for c in q["categories"]}
    assert by["uniqueness"]["exact_duplicate"] == 1
    assert by["outliers"]["coordinates_out_of_range"] == 1 and by["outliers"]["invalid_fishing_hours"] == 1
    # second run reuses the cache (same files), same counts
    again = gfw.run()["results"][0]
    assert again.kept_count == 5
    assert out["meta"]["licence"].startswith("CC BY-NC 4.0")


def test_window_mean_per_year():
    cells = pd.DataFrame({"year": [2019, 2020, 2021, 2021], "ix": [1, 1, 1, 2], "iy": [1, 1, 1, 2],
                          "geartype": ["a", "a", "a", "b"], "fishing_hours": [100.0, 10.0, 30.0, 4.0]})
    g, years = pressure.window_cells(cells, (2020, 2021))
    assert years == [2020, 2021]
    got = {(r.ix, r.geartype): r.fishing_hours for r in g.itertuples()}
    assert got == {(1, "a"): 20.0, (2, "b"): 2.0}


@pytest.mark.parametrize("workers", [1, 2])
def test_pressure_spreads_cell_hours_over_faces(env, workers):
    tmp, raw = env
    # cell A (0..0.1, 0..0.1): 100 h/yr; cell B (0.1..0.2, 0..0.1): 40 h/yr; cell C on land: 7 h/yr
    _zip(raw, 2020, {1: ["2020-01-01,2020,1,0.0,0.0,ESP,trawlers,100,100,1",
                         "2020-01-01,2020,1,0.0,0.1,ESP,trawlers,40,40,1",
                         "2020-01-01,2020,1,5.0,5.0,ESP,trawlers,7,7,1"]})
    gfw.run()
    work = tmp / "build" / "faces-work"
    work.mkdir(parents=True)
    # unit 1 covers cell A and the left half of cell B; the face over the left half of
    # cell A is protected (combo 1), the rest is combo 0. Unit 2 covers the right half of B.
    gpd.GeoDataFrame({"unit_id": [1, 1, 2], "combo_id": [1, 0, 0]},
                     geometry=[box(0, 0, 0.05, 0.1), box(0.05, 0, 0.15, 0.1), box(0.15, 0, 0.2, 0.1)],
                     crs="EPSG:4326").to_parquet(work / "faces_geom.parquet")
    tables = tmp / "release" / "tables"
    tables.mkdir(parents=True, exist_ok=True)
    pd.DataFrame({"unit_id": [1, 2], "area_km2": [180.0, 60.0]}).to_parquet(tables / "units.parquet")
    curated = tmp / "build" / "curated"
    curated.mkdir(parents=True)
    gpd.GeoDataFrame({"feature_id": ["ebsa:1"], "layer_id": ["ebsa"]}, geometry=[box(0, 0, 0.1, 0.1)],
                     crs="EPSG:4326").to_parquet(curated / "ebsa.parquet")
    pd.DataFrame({"feature_id": ["ebsa:1"], "area_km2": [120.0]}).to_parquet(tables / "sites.parquet")

    meta = pressure.build(curated, tmp / "release", work, workers=workers, window=(2020, 2024))
    pf = pd.read_parquet(tables / "pressure_faces.parquet")
    got = {(r.unit_id, r.combo_id): round(r.fishing_hours, 6) for r in pf.itertuples()}
    assert got == {(1, 1): 50.0, (1, 0): 70.0, (2, 0): 20.0}
    assert meta["fishing_hours_per_year_source"] == 147.0
    assert meta["fishing_hours_per_year_assigned"] == 140.0  # cell C has no sea in our units
    assert meta["years"] == [2020]
    th = meta["level_thresholds"]
    assert set(th) == {"medium", "high", "very_high"} and th["medium"] <= th["high"] <= th["very_high"]
    pc = pd.read_parquet(pressure.cells_path()).set_index(["ix", "iy"])
    assert set(pc.index) == {(1800, 900), (1801, 900)}  # the land cell C has no sea
    assert pc.loc[(1800, 900), "fishing_hours"] == pytest.approx(100.0)
    assert pc.loc[(1801, 900), "sea_km2"] == pytest.approx(pressure.KM_PER_DEG ** 2 * 0.01 * np.cos(np.radians(0.05)))
    ps = pd.read_parquet(tables / "pressure_sites.parquet")
    assert ps.fishing_hours.iloc[0] == pytest.approx(100.0)
    assert ps.fishing_intensity.iloc[0] == pytest.approx(100.0 / 120.0)


def test_level_thresholds_area_weighted():
    hours = pd.Series({1: 0.0, 2: 10.0, 3: 1000.0})
    area = pd.Series({1: 80.0, 2: 10.0, 3: 10.0})
    th = pressure.level_thresholds(hours, area)
    # cumulative area by intensity: 0 -> 80%, 1 h/km2 -> 90%, 100 h/km2 -> 100%
    assert th["medium"] == 0.0 and th["high"] == 0.0 and th["very_high"] == 1.0


def test_cell_boxes_are_lower_left():
    b = pressure.cell_boxes(np.array([1800]), np.array([899]))[0]
    assert np.allclose(b.bounds, (0.0, -0.1, 0.1, 0.0))

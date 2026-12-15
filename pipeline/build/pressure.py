"""Fishing pressure per face and per important site, from the GFW cells (ADR 0006).

Input : $GDSC_BUILD_DIR/gfw/cells_monthly.parquet (pipeline.adapters gfw),
        $GDSC_BUILD_DIR/faces-work/faces_geom.parquet (pipeline.build.faces),
        release/tables/units.parquet, release/tables/sites.parquet (optional) and the
        curated geometries of the important-area sites.
Output: release/tables/pressure_faces.parquet  unit_id, combo_id, geartype, fishing_hours (per year)
        release/tables/pressure_sites.parquet  feature_id, fishing_hours, fishing_intensity (h/km2/yr)
        release/tables/pressure_meta.json      window, totals, level thresholds
        $GDSC_BUILD_DIR/gfw/pressure_cells.parquet  ix, iy, fishing_hours (per year), sea_km2:
                                               the input of the gfw map tiles (pipeline/tiles)

Method: mean fishing hours per year over WINDOW for each 0.1 degree cell, spread evenly over
the cell's sea area. The sea part of a cell is its overlap with the faces (the EEZ x IHO
units split by layers), so hours on cells with no sea in our units are lost and reported.
Weights inside a cell use planar area in degrees: a 0.1 degree cell is small enough that
the cos(latitude) factor is constant across it, and only shares within a cell matter.
Because the output is keyed by (unit_id, combo_id) like faces.parquet, the server answers
"fishing inside protected / important areas" with the same layer masks as the area stats.
"""
from __future__ import annotations

import argparse
import json
import os
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely

from pipeline.adapters import common as C
from pipeline.adapters import gfw
from pipeline.build.faces import LAYER_META

WINDOW = (2020, 2024)  # inclusive; mean hours per year over these years
# Pressure levels: area-weighted quantiles of per-unit intensity, i.e. "very high" = the most
# intensely fished 10% of the ocean area. Written to pressure_meta.json so every place uses
# the same thresholds.
LEVEL_QUANTILES = {"medium": 0.5, "high": 0.75, "very_high": 0.9}
CELL = gfw.CELL_DEG
KM_PER_DEG = 6371.0088 * np.pi / 180  # mean Earth radius; same scale as km2 elsewhere to <0.5%

_CELLS: dict = {}


def cell_boxes(ix: np.ndarray, iy: np.ndarray) -> np.ndarray:
    x0 = ix.astype(float) * CELL - 180
    y0 = iy.astype(float) * CELL - 90
    return shapely.box(x0, y0, x0 + CELL, y0 + CELL)


def _init_cells(ix: np.ndarray, iy: np.ndarray) -> None:
    boxes = cell_boxes(ix, iy)
    _CELLS["boxes"] = boxes
    _CELLS["tree"] = shapely.STRtree(boxes)


def _overlap_chunk(args: tuple[list[int], list[bytes]]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(geometry index, cell index, overlap area in degrees^2) for one chunk of geometries."""
    gidx, wkbs = args
    out_g, out_c, out_a = [], [], []
    boxes, tree = _CELLS["boxes"], _CELLS["tree"]
    for gi, w in zip(gidx, wkbs):
        g = shapely.from_wkb(w)
        if g is None or g.is_empty:
            continue
        for piece in C._katana(g, max_vertices=500):
            cand = tree.query(piece, predicate="intersects")
            if len(cand) == 0:
                continue
            shapely.prepare(piece)
            inside = shapely.contains_properly(piece, boxes[cand])
            a = np.full(len(cand), CELL * CELL)
            edge = ~inside
            if edge.any():
                a[edge] = shapely.area(shapely.intersection(piece, boxes[cand[edge]]))
            keep = a > 0
            out_g.append(np.full(int(keep.sum()), gi, dtype="int64"))
            out_c.append(cand[keep].astype("int64"))
            out_a.append(a[keep])
    if not out_g:
        return np.empty(0, "int64"), np.empty(0, "int64"), np.empty(0, "float64")
    return np.concatenate(out_g), np.concatenate(out_c), np.concatenate(out_a)


def overlaps(geoms, ix: np.ndarray, iy: np.ndarray, workers: int, chunk: int = 64) -> pd.DataFrame:
    """Overlap of each geometry with each fishing cell: columns g, cell, area_deg2 (summed)."""
    wkbs = [shapely.to_wkb(g) for g in geoms]
    # Big geometries first so the pool stays busy.
    order = np.argsort([-len(w) for w in wkbs], kind="stable")
    jobs = [([int(i) for i in order[s:s + chunk]], [wkbs[i] for i in order[s:s + chunk]])
            for s in range(0, len(order), chunk)]
    gs, cs, as_ = [], [], []
    if workers <= 1:
        _init_cells(ix, iy)
        results = map(_overlap_chunk, jobs)
    else:
        ex = ProcessPoolExecutor(max_workers=workers, initializer=_init_cells, initargs=(ix, iy))
        results = ex.map(_overlap_chunk, jobs, chunksize=1)
    for g, c, a in results:
        gs.append(g), cs.append(c), as_.append(a)
    if workers > 1:
        ex.shutdown()
    df = pd.DataFrame({"g": np.concatenate(gs) if gs else np.empty(0, "int64"),
                       "cell": np.concatenate(cs) if cs else np.empty(0, "int64"),
                       "area_deg2": np.concatenate(as_) if as_ else np.empty(0, "float64")})
    return df.groupby(["g", "cell"], as_index=False)["area_deg2"].sum()


def window_cells(cells: pd.DataFrame, window=WINDOW) -> tuple[pd.DataFrame, list[int]]:
    """Mean fishing hours per year per (ix, iy, geartype) over the window years present."""
    sub = cells[(cells.year >= window[0]) & (cells.year <= window[1])]
    years = sorted(int(y) for y in sub.year.unique())
    if not years:
        raise SystemExit(f"no GFW data in the window {window[0]}-{window[1]}")
    g = sub.groupby(["ix", "iy", "geartype"], as_index=False, observed=True)["fishing_hours"].sum()
    g["fishing_hours"] = g["fishing_hours"].astype("float64") / len(years)
    return g[g.fishing_hours > 0].reset_index(drop=True), years


def distribute(pairs: pd.DataFrame, cell_sea: pd.Series, cell_gear: pd.DataFrame) -> pd.DataFrame:
    """Hours per (g, geartype): each cell's hours split by the g's share of the cell's sea area."""
    p = pairs.merge(cell_sea.rename("sea_deg2"), left_on="cell", right_index=True)
    p["frac"] = p["area_deg2"] / p["sea_deg2"]
    p = p.merge(cell_gear, on="cell")
    p["fishing_hours"] = p["frac"] * p["fishing_hours"]
    return p.groupby(["g", "geartype"], as_index=False, observed=True)["fishing_hours"].sum()


def level_thresholds(unit_hours: pd.Series, unit_area: pd.Series) -> dict[str, float]:
    """Area-weighted quantiles of per-unit intensity (hours per km2 per year)."""
    area = unit_area[unit_area > 0]
    inten = (unit_hours.reindex(area.index).fillna(0.0) / area).to_numpy()
    w = area.to_numpy()
    order = np.argsort(inten)
    cum = np.cumsum(w[order]) / w.sum()
    return {lvl: float(inten[order][np.searchsorted(cum, q)]) for lvl, q in LEVEL_QUANTILES.items()}


def _site_geoms(curated: Path, feature_ids: set[str]) -> dict[str, object]:
    important = [lid for lid, m in LAYER_META.items() if m[1] == "important"]
    geoms: dict[str, object] = {}
    for f in sorted(curated.glob("*.parquet")):
        if f.stem == "eez":
            continue
        df = gpd.read_parquet(f, columns=["feature_id", "layer_id", "geometry"])
        df = df[df.layer_id.isin(important) & df.feature_id.astype(str).isin(feature_ids)]
        for fid, g in zip(df.feature_id.astype(str), shapely.make_valid(df.geometry.values)):
            geoms.setdefault(fid, g)
    return geoms


def cells_path() -> Path:
    return C.build_dir() / "gfw" / "pressure_cells.parquet"


def write_cells(cell_keys: pd.DataFrame, cell_sea: pd.Series, cg: pd.DataFrame, out: Path) -> None:
    """Per fished cell with sea in our units: hours per year and the sea area (km2) they are
    spread over, so the map colours cells with the same intensity the numbers use."""
    hours = cg.groupby("cell")["fishing_hours"].sum()
    k = cell_keys.set_index("cell").loc[cell_sea.index]
    lat = (k.iy.to_numpy(float) + 0.5) * CELL - 90
    sea_km2 = cell_sea.to_numpy(float) * KM_PER_DEG ** 2 * np.cos(np.radians(lat))
    out.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame({"ix": k.ix.to_numpy("int16"), "iy": k.iy.to_numpy("int16"),
                  "fishing_hours": hours.reindex(cell_sea.index).fillna(0.0).to_numpy("float64"),
                  "sea_km2": sea_km2}).to_parquet(out, index=False)


def build(curated: Path, release: Path, work: Path, workers: int, window=WINDOW) -> dict:
    cells_all = gfw.load_cells(["year", "ix", "iy", "geartype", "fishing_hours"])
    cg, years = window_cells(cells_all, window)
    raw_total = float(cg.fishing_hours.sum())
    cell_keys = cg[["ix", "iy"]].drop_duplicates().reset_index(drop=True)
    cell_keys["cell"] = np.arange(len(cell_keys))
    cg = cg.merge(cell_keys, on=["ix", "iy"])[["cell", "geartype", "fishing_hours"]]
    ix, iy = cell_keys.ix.to_numpy("int32"), cell_keys.iy.to_numpy("int32")
    print(f"window {years[0]}-{years[-1]}: {len(cell_keys)} fished cells, {raw_total:,.0f} fishing hours/year",
          flush=True)

    faces = gpd.read_parquet(work / "faces_geom.parquet")
    fpairs = overlaps(faces.geometry.values, ix, iy, workers)
    cell_sea = fpairs.groupby("cell")["area_deg2"].sum()
    by_face = distribute(fpairs, cell_sea, cg)
    by_face["unit_id"] = faces.unit_id.to_numpy("int32")[by_face.g]
    by_face["combo_id"] = faces.combo_id.to_numpy("int32")[by_face.g]
    pf = by_face.groupby(["unit_id", "combo_id", "geartype"], as_index=False, observed=True)["fishing_hours"].sum()
    pf["geartype"] = pf["geartype"].astype(str)
    tables = release / "tables"
    tables.mkdir(parents=True, exist_ok=True)
    write_cells(cell_keys, cell_sea, cg, cells_path())
    pf.to_parquet(tables / "pressure_faces.parquet", index=False)
    assigned = float(pf.fishing_hours.sum())

    units = pd.read_parquet(tables / "units.parquet", columns=["unit_id", "area_km2"]).set_index("unit_id")["area_km2"]
    unit_hours = pf.groupby("unit_id")["fishing_hours"].sum()
    thresholds = level_thresholds(unit_hours, units)

    n_sites = 0
    sp = tables / "sites.parquet"
    if sp.exists():
        sites = pd.read_parquet(sp, columns=["feature_id", "area_km2"])
        geoms = _site_geoms(curated, set(sites.feature_id.astype(str)))
        sites = sites[sites.feature_id.isin(geoms)].reset_index(drop=True)
        spairs = overlaps([geoms[f] for f in sites.feature_id], ix, iy, workers)
        spairs = spairs[spairs.cell.isin(cell_sea.index)]
        by_site = distribute(spairs, cell_sea, cg).groupby("g")["fishing_hours"].sum()
        hours = by_site.reindex(range(len(sites))).fillna(0.0).to_numpy()
        area = sites.area_km2.to_numpy(float)
        pd.DataFrame({"feature_id": sites.feature_id.astype(str), "fishing_hours": hours,
                      "fishing_intensity": np.where(area > 0, hours / np.maximum(area, 1e-12), np.nan)}).to_parquet(
            tables / "pressure_sites.parquet", index=False)
        n_sites = len(sites)

    meta = {
        "dataset_id": "gfw", "source_version": gfw.COMMON_META["version"],
        "window": [int(window[0]), int(window[1])], "years": years,
        "metric": "fishing_hours_per_km2_per_year",
        "cell_deg": CELL, "fished_cells": int(len(cell_keys)),
        "fishing_hours_per_year_source": round(raw_total, 1),
        "fishing_hours_per_year_assigned": round(assigned, 1),
        "share_assigned": round(assigned / raw_total, 6) if raw_total > 0 else None,
        "level_quantiles": LEVEL_QUANTILES, "level_thresholds": thresholds,
        "levels": ["low", "medium", "high", "very_high"], "sites": n_sites,
        "generated_at": C.now_iso(),
    }
    (tables / "pressure_meta.json").write_text(json.dumps(meta, indent=2) + "\n")
    print(f"assigned {assigned:,.0f} of {raw_total:,.0f} h/yr ({meta['share_assigned']:.4%}) to {len(pf)} rows; "
          f"thresholds {thresholds}; {n_sites} sites", flush=True)
    return meta


def main() -> None:
    scratch = C.build_dir()
    ap = argparse.ArgumentParser()
    ap.add_argument("--curated", type=Path, default=scratch / "curated")
    ap.add_argument("--release", type=Path, default=C.release_dir())
    ap.add_argument("--work", type=Path, default=scratch / "faces-work")
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 2))
    ap.add_argument("--window", default=f"{WINDOW[0]}-{WINDOW[1]}", help="years, e.g. 2020-2024")
    a = ap.parse_args()
    y0, y1 = (int(x) for x in a.window.split("-"))
    build(a.curated, a.release, a.work, a.workers, (y0, y1))


if __name__ == "__main__":
    main()

"""Shared 0.1 degree all-sea-cells grid (ADR 0014, v2.3): commercial shipping and port distance.

Input : $GDSC_BUILD_DIR/faces-work/faces_geom.parquet (pipeline.build.faces),
        $GDSC_BUILD_DIR/v2/shipping/shipping_cells.parquet (python -m pipeline.v2 adapters shipping),
        $GDSC_BUILD_DIR/v2/curated/ports.parquet (python -m pipeline.v2 adapters ports).
Output: $GDSC_BUILD_DIR/v2/grid/sea_cells.parquet   ix, iy, unit_id, combo_id, area_km2: every
                                                    0.1 degree cell x face overlap (the shared grid)
        release/v2/tables/shipping_faces.parquet    unit_id, combo_id, ais_positions_per_year
        release/v2/tables/port_distance_faces.parquet  unit_id, combo_id, area_km2, dist_area_km3
                                                    (sum of area x distance), dist_min_km, dist_max_km
        release/v2/tables/grid_meta.json            windows, totals, unassigned shares, unreachable cells
        $GDSC_BUILD_DIR/v2/grid/{shipping,port_distance}_cells.parquet (inputs of v2 map tiles)
        release/v2/tables/{grid_cells,site_cells,grid_values,grid_cells_v2,grid_points}.parquet:
                                                    query-time tables of ocean_core.area.analyze_area
                                                    (see area_tables; `--only area` rebuilds just these)
        release/v2/tables/unit_neighbours.parquet   which units touch (pipeline/v2/build/neighbours.py,
                                                    written with the area tables)
        (release/v2/tables/progress_units.parquet is pipeline/v2/build/progress.py, run after this step)

Cells use the GFW convention (ix = floor((lon + 180) / 0.1), iy = floor((lat + 90) / 0.1)), so
the grid lines up with the fishing cells. The sea part of a cell is its overlap with the faces;
values of a cell are spread evenly over that sea area, as for fishing (ADR 0006).
Port distance: multi-source Dijkstra over the sea cells (8 neighbours, great-circle steps between
cell centres, the antimeridian wraps; a diagonal step needs one of its two side cells to be sea,
so paths do not cut land corners). Ports are snapped to the nearest sea cell within
SNAP_CELLS. Label: "distance to nearest port" (commercial ports, not patrol bases).
The area-weighted mean distance of a place is sum(dist_area_km3) / sum(area_km2).
"""
from __future__ import annotations

import argparse
import json
import math
import os
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely

from pipeline.adapters import common as C
from pipeline.v2 import common as V
from pipeline.v2.adapters import shipping as S

CELL = 0.1
NX, NY = 3600, 1800
R_KM = 6371.0088
KM_PER_DEG = R_KM * math.pi / 180
SNAP_CELLS = 3  # ~33 km at the equator


def grid_dir() -> Path:
    d = V.build_root() / "grid"
    d.mkdir(parents=True, exist_ok=True)
    return d


def cell_km2(iy: np.ndarray) -> np.ndarray:
    lat = (np.asarray(iy, float) + 0.5) * CELL - 90
    return (CELL * KM_PER_DEG) ** 2 * np.cos(np.radians(lat))


def _face_cells(args) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """(face index, ix, iy, overlap km2) for a chunk of faces; every cell the face touches."""
    out_f, out_x, out_y, out_a = [], [], [], []
    for fi, wkb in args:
        g = shapely.from_wkb(wkb)
        for piece in C._katana(g, max_vertices=500):
            x0, y0, x1, y1 = piece.bounds
            ix0, ix1 = int(math.floor((x0 + 180) / CELL)), int(math.ceil((x1 + 180) / CELL))
            iy0, iy1 = int(math.floor((y0 + 90) / CELL)), int(math.ceil((y1 + 90) / CELL))
            xs, ys = np.meshgrid(np.arange(max(ix0, 0), min(ix1, NX)), np.arange(max(iy0, 0), min(iy1, NY)))
            xs, ys = xs.ravel(), ys.ravel()
            if not len(xs):
                continue
            boxes = shapely.box(xs * CELL - 180, ys * CELL - 90, (xs + 1) * CELL - 180, (ys + 1) * CELL - 90)
            shapely.prepare(piece)
            inside = shapely.contains_properly(piece, boxes)
            a = np.where(inside, CELL * CELL, 0.0)
            edge = ~inside & shapely.intersects(piece, boxes)
            if edge.any():
                a[edge] = shapely.area(shapely.intersection(piece, boxes[edge]))
            keep = a > 0
            if keep.any():
                lat = (ys[keep] + 0.5) * CELL - 90
                out_f.append(np.full(int(keep.sum()), fi, "int64"))
                out_x.append(xs[keep].astype("int16"))
                out_y.append(ys[keep].astype("int16"))
                # planar degrees^2 -> km2 with the cell-centre latitude (constant within 0.1 degree)
                out_a.append(a[keep] * KM_PER_DEG ** 2 * np.cos(np.radians(lat)))
    if not out_f:
        return (np.empty(0, "int64"), np.empty(0, "int16"), np.empty(0, "int16"), np.empty(0, "float64"))
    return np.concatenate(out_f), np.concatenate(out_x), np.concatenate(out_y), np.concatenate(out_a)


def overlay_cells(geoms, workers: int, chunk: int = 32, label: str = "geometry"):
    """(geometry index, ix, iy, overlap km2) of every 0.1 degree cell each geometry touches."""
    wkbs = [shapely.to_wkb(g) for g in geoms]
    order = np.argsort([-len(w) for w in wkbs], kind="stable")
    jobs = [[(int(i), wkbs[i]) for i in order[s:s + chunk]] for s in range(0, len(order), chunk)]
    parts = []
    if workers <= 1:
        results = map(_face_cells, jobs)
    else:
        ex = ProcessPoolExecutor(max_workers=workers)
        results = ex.map(_face_cells, jobs, chunksize=1)
    for i, r in enumerate(results):
        parts.append(r)
        if (i + 1) % 50 == 0:
            print(f"{label} chunks done: {i + 1}/{len(jobs)}", flush=True)
    if workers > 1:
        ex.shutdown()
    if not parts:
        return (np.empty(0, "int64"), np.empty(0, "int16"), np.empty(0, "int16"), np.empty(0, "float64"))
    return tuple(np.concatenate([p[k] for p in parts]) for k in range(4))


def sea_cells(work: Path, workers: int, chunk: int = 32) -> pd.DataFrame:
    path = grid_dir() / "sea_cells.parquet"
    faces_p = work / "faces_geom.parquet"
    if path.exists() and path.stat().st_mtime > faces_p.stat().st_mtime:
        return pd.read_parquet(path)
    faces = gpd.read_parquet(faces_p)
    f, ix, iy, km2 = overlay_cells(faces.geometry.values, workers, chunk, label="face")
    df = pd.DataFrame({"ix": ix, "iy": iy,
                       "unit_id": faces.unit_id.to_numpy("int32")[f], "combo_id": faces.combo_id.to_numpy("int32")[f],
                       "area_km2": km2})
    df = df.groupby(["ix", "iy", "unit_id", "combo_id"], as_index=False)["area_km2"].sum()
    df.to_parquet(path, index=False)
    print(f"sea grid: {df[['ix', 'iy']].drop_duplicates().shape[0]:,} sea cells, {len(df):,} cell x face rows", flush=True)
    return df


def shipping(sea: pd.DataFrame) -> dict:
    cp = S.cells_path()
    if not cp.exists():
        print("no shipping cells: skipped (python -m pipeline.v2 adapters shipping)")
        return {"status": "not_built"}
    ship = pd.read_parquet(cp)
    ship["per_year"] = ship["ais_positions"] / S.YEARS
    cell_sea = sea.groupby(["ix", "iy"], as_index=False)["area_km2"].sum().rename(columns={"area_km2": "sea_km2"})
    p = sea.merge(cell_sea, on=["ix", "iy"]).merge(ship[["ix", "iy", "per_year"]], on=["ix", "iy"])
    p["ais_positions_per_year"] = p["per_year"] * p["area_km2"] / p["sea_km2"]
    sf = p.groupby(["unit_id", "combo_id"], as_index=False)["ais_positions_per_year"].sum()
    sf.to_parquet(V.tables_dir() / "shipping_faces.parquet", index=False)
    cells = ship.merge(cell_sea, on=["ix", "iy"], how="inner")
    cells[["ix", "iy", "per_year", "sea_km2"]].to_parquet(grid_dir() / "shipping_cells.parquet", index=False)
    total, assigned = float(ship.per_year.sum()), float(sf.ais_positions_per_year.sum())
    print(f"shipping: {assigned:,.0f} of {total:,.0f} AIS positions/year assigned ({assigned / total:.2%})")
    return {"status": "built", "window": list(S.WINDOW), "years": round(S.YEARS, 4),
            "metric": "commercial AIS positions per km2 per year (about vessel-hours)",
            "positions_per_year_source": round(total, 1), "positions_per_year_assigned": round(assigned, 1),
            "share_assigned": round(assigned / total, 6) if total else None}


def _haversine(lon1, lat1, lon2, lat2):
    p1, p2 = np.radians(lat1), np.radians(lat2)
    dl = np.radians(lon2 - lon1)
    a = np.sin((p2 - p1) / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
    return 2 * R_KM * np.arcsin(np.sqrt(np.clip(a, 0, 1)))


def sea_graph(ix: np.ndarray, iy: np.ndarray):
    """CSR graph over the sea cells (node i = (ix[i], iy[i])), 8 neighbours, km weights."""
    from scipy.sparse import csr_matrix
    node = np.full(NX * NY, -1, dtype="int64")
    node[iy.astype("int64") * NX + ix] = np.arange(len(ix))
    lon = (ix + 0.5) * CELL - 180
    lat = (iy + 0.5) * CELL - 90
    src, dst, w = [], [], []
    for dx, dy in ((1, 0), (0, 1), (1, 1), (1, -1)):
        nx_ = (ix + dx) % NX
        ny_ = iy + dy
        ok = (ny_ >= 0) & (ny_ < NY)
        j = np.full(len(ix), -1, dtype="int64")
        j[ok] = node[ny_[ok].astype("int64") * NX + nx_[ok]]
        ok &= j >= 0
        if dx and dy:  # diagonal: one of the two side cells must be sea
            side1 = node[iy.astype("int64") * NX + nx_] >= 0
            yy = np.clip(ny_, 0, NY - 1).astype("int64")
            side2 = node[yy * NX + ix] >= 0
            ok &= side1 | side2
        i = np.nonzero(ok)[0]
        d = _haversine(lon[i], lat[i], lon[j[i]], lat[j[i]])
        src += [i, j[i]]
        dst += [j[i], i]
        w += [d, d]
    src, dst, w = np.concatenate(src), np.concatenate(dst), np.concatenate(w)
    return csr_matrix((w, (src, dst)), shape=(len(ix), len(ix))), node


def snap_ports(ports: gpd.GeoDataFrame, node: np.ndarray) -> tuple[np.ndarray, int]:
    """Node index of the nearest sea cell (within SNAP_CELLS) of each port; -1 if none."""
    x, y = shapely.get_x(ports.geometry.values), shapely.get_y(ports.geometry.values)
    pix = np.floor((x + 180) / CELL).astype(int)
    piy = np.floor((y + 90) / CELL).astype(int)
    out = np.full(len(ports), -1, dtype="int64")
    for k in range(len(ports)):
        best, bd = -1, np.inf
        for r in range(SNAP_CELLS + 1):
            for dy in range(-r, r + 1):
                for dx in range(-r, r + 1):
                    if max(abs(dx), abs(dy)) != r:
                        continue
                    cy = piy[k] + dy
                    if not 0 <= cy < NY:
                        continue
                    n = node[cy * NX + (pix[k] + dx) % NX]
                    if n < 0:
                        continue
                    d = _haversine(x[k], y[k], ((pix[k] + dx) % NX + 0.5) * CELL - 180, (cy + 0.5) * CELL - 90)
                    if d < bd:
                        best, bd = n, d
            if best >= 0:
                break
        out[k] = best
    return out, int((out < 0).sum())


def port_distance(sea: pd.DataFrame) -> dict:
    from scipy.sparse.csgraph import dijkstra
    pp = V.curated_dir() / "ports.parquet"
    if not pp.exists():
        print("no curated ports: skipped (python -m pipeline.v2 adapters ports)")
        return {"status": "not_built"}
    cells = sea[["ix", "iy"]].drop_duplicates().reset_index(drop=True)
    ix, iy = cells.ix.to_numpy("int64"), cells.iy.to_numpy("int64")
    graph, node = sea_graph(ix, iy)
    ports = gpd.read_parquet(pp)
    snapped, unsnapped = snap_ports(ports, node)
    sources = np.unique(snapped[snapped >= 0])
    print(f"port distance: {len(cells):,} sea cells, {len(sources)} port cells, {unsnapped} ports not near sea", flush=True)
    dist = dijkstra(graph, directed=False, indices=sources, min_only=True)
    dist = np.asarray(dist, dtype="float64")
    unreachable = int(np.isinf(dist).sum())
    dist[np.isinf(dist)] = np.nan
    cells["dist_km"] = dist
    cells.to_parquet(grid_dir() / "port_distance_cells.parquet", index=False)
    p = sea.merge(cells, on=["ix", "iy"])
    p = p[p.dist_km.notna()]
    p["dist_area_km3"] = p["dist_km"] * p["area_km2"]
    pf = p.groupby(["unit_id", "combo_id"], as_index=False).agg(
        area_km2=("area_km2", "sum"), dist_area_km3=("dist_area_km3", "sum"), dist_min_km=("dist_km", "min"),
        dist_max_km=("dist_km", "max"))
    pf.to_parquet(V.tables_dir() / "port_distance_faces.parquet", index=False)
    print(f"port distance: median {np.nanmedian(dist):,.0f} km, max {np.nanmax(dist):,.0f} km, "
          f"{unreachable} unreachable cells")
    return {"status": "built", "label": "distance to nearest port", "method": "over-water Dijkstra on 0.1 degree "
            "sea cells, 8 neighbours", "ports": int(len(ports)), "ports_not_near_sea": unsnapped,
            "port_cells": int(len(sources)), "sea_cells": int(len(cells)), "unreachable_cells": unreachable,
            "median_km": round(float(np.nanmedian(dist)), 1), "max_km": round(float(np.nanmax(dist)), 1)}


# --------------------------------------------------------------------------------------
# Query-time tables for ocean_core.area.analyze_area (plan.md "Draw-area analysis (v2)")
# --------------------------------------------------------------------------------------
# All sorted by (iy, ix) in row groups of AREA_ROW_GROUP rows: the server reads only the row
# groups of the latitude band a polygon touches (row-group statistics), never a whole table.
AREA_ROW_GROUP = 50_000


def _write_cells(df: pd.DataFrame, name: str) -> dict:
    import pyarrow as pa
    import pyarrow.parquet as pq
    df = df.sort_values(["iy", "ix"], kind="stable").reset_index(drop=True)
    path = V.tables_dir() / name
    pq.write_table(pa.Table.from_pandas(df, preserve_index=False), path, row_group_size=AREA_ROW_GROUP,
                   compression="zstd")
    size = path.stat().st_size
    print(f"{name}: {len(df):,} rows, {size / 1e6:.1f} MB", flush=True)
    return {"rows": int(len(df)), "bytes": int(size)}


def _site_cells(workers: int) -> pd.DataFrame | None:
    """Every 0.1 degree cell x important site overlap (km2), from the v1 curated geometries."""
    from pipeline.build.pressure import _site_geoms
    sp = C.release_dir() / "tables" / "sites.parquet"
    if not sp.exists():
        print("no release/tables/sites.parquet: site_cells skipped")
        return None
    fids = pd.read_parquet(sp, columns=["feature_id"]).feature_id.astype(str)
    geoms = _site_geoms(C.build_dir() / "curated", set(fids))
    fids = [f for f in fids if f in geoms]
    g, ix, iy, km2 = overlay_cells([geoms[f] for f in fids], workers, 8, label="site")
    df = pd.DataFrame({"ix": ix, "iy": iy, "feature_id": np.asarray(fids, dtype=object)[g], "area_km2": km2})
    df = df.groupby(["ix", "iy", "feature_id"], as_index=False)["area_km2"].sum()
    df["area_km2"] = df["area_km2"].astype("float32")
    return df


# Extra sites the species build counts (2026-12-13): protected areas, seamounts and vent
# fields, besides the important sites in site_cells. Build-only (not in the release), so
# site_cells and analyze_area keep counting important sites only. Keys are the site keys of
# docs/wiki/architecture.md: "wdpa-mpa:<pid>" (the tiles say "wdpa:<pid>"), "seamounts:S1",
# "vents:<slug>".
SPECIES_SITE_SOURCES = (("wdpa-mpa", "v1"), ("wdpa-oecm", "v1"), ("seamounts", "v2"), ("vents", "v2"))


def species_site_cells_path() -> Path:
    return grid_dir() / "species_site_cells.parquet"


def _site_key(dataset: str, fid: str) -> str:
    return f"{dataset}:{fid.split(':', 1)[1]}" if fid.startswith("wdpa:") else fid


def species_site_cells(workers: int) -> dict:
    """ix, iy, feature_id (site key) of every 0.1 degree cell an MPA, OECM, seamount or vent field
    touches. Polygons by overlap (like site_cells); points (vent fields, MPAs reported only as a
    point) by the one cell they fall in, so a vent gets the species of its ~11 km cell."""
    parts = []
    stats: dict = {}
    for ds, side in SPECIES_SITE_SOURCES:
        path = (C.build_dir() / "curated" if side == "v1" else V.curated_dir()) / f"{ds}.parquet"
        if not path.exists():
            stats[ds] = {"status": "not_built", "missing": str(path)}
            continue
        df = gpd.read_parquet(path, columns=["feature_id", "geometry"])
        df = df[df.geometry.notna()].reset_index(drop=True)
        keys = np.asarray([_site_key(ds, str(f)) for f in df.feature_id], dtype=object)
        geoms = shapely.make_valid(df.geometry.values)
        is_pt = np.isin(shapely.get_type_id(geoms), (0, 4))  # Point, MultiPoint
        if (~is_pt).any():
            g, ix, iy, _ = overlay_cells(geoms[~is_pt], workers, 16, label=f"{ds} site")
            parts.append(pd.DataFrame({"ix": ix, "iy": iy, "feature_id": keys[~is_pt][g]}))
        if is_pt.any():
            pts = shapely.point_on_surface(geoms[is_pt])
            ix = np.clip(np.floor((shapely.get_x(pts) + 180) / CELL), 0, NX - 1).astype("int16")
            iy = np.clip(np.floor((shapely.get_y(pts) + 90) / CELL), 0, NY - 1).astype("int16")
            parts.append(pd.DataFrame({"ix": ix, "iy": iy, "feature_id": keys[is_pt]}))
        stats[ds] = {"sites": int(len(df)), "polygons": int((~is_pt).sum()), "points": int(is_pt.sum())}
    if not parts:
        return {"status": "not_built", **stats}
    out = pd.concat(parts, ignore_index=True).drop_duplicates(["ix", "iy", "feature_id"])
    out = out.sort_values(["iy", "ix"], kind="stable").reset_index(drop=True)
    out.to_parquet(species_site_cells_path(), index=False, compression="zstd")
    print(f"species_site_cells: {len(out):,} rows, {out.feature_id.nunique():,} sites", flush=True)
    return {"status": "built", "rows": int(len(out)), "sites": int(out.feature_id.nunique()), **stats}


def _bioregion_cells(cells: pd.DataFrame) -> dict[str, np.ndarray] | None:
    """MEOW and PPOW id of each sea cell, by the cell centre (null if the centre is in neither)."""
    p = V.curated_dir() / "meow-ppow.parquet"
    if not p.exists():
        return None
    meow = gpd.read_parquet(p)
    types = [json.loads(a).get("type") if isinstance(a, str) else None for a in meow["attrs"]]
    sea = np.full(NX * NY, -1, dtype="int64")
    sea[cells.iy.to_numpy("int64") * NX + cells.ix.to_numpy("int64")] = np.arange(len(cells))
    out = {t: np.full(len(cells), -1, dtype="int32") for t in ("MEOW", "PPOW")}
    for bid, t, g in zip(meow["source_id"].astype(int), types, meow.geometry.values):
        if t not in out:
            continue
        for piece in C._katana(shapely.make_valid(g), max_vertices=2000):
            x0, y0, x1, y1 = piece.bounds
            xs, ys = np.meshgrid(np.arange(max(int((x0 + 180) * 10), 0), min(int(math.ceil((x1 + 180) * 10)), NX)),
                                 np.arange(max(int((y0 + 90) * 10), 0), min(int(math.ceil((y1 + 90) * 10)), NY)))
            node = sea[ys.ravel().astype("int64") * NX + xs.ravel()]
            ok = node >= 0
            if not ok.any():
                continue
            node = node[ok]
            shapely.prepare(piece)
            hit = shapely.contains_xy(piece, (xs.ravel()[ok] + 0.5) * CELL - 180, (ys.ravel()[ok] + 0.5) * CELL - 90)
            out[t][node[hit]] = bid
    return out


def _coral_cells(workers: int) -> pd.DataFrame | None:
    p = V.curated_dir() / "coral-reefs.parquet"
    if not p.exists():
        return None
    reefs = gpd.read_parquet(p, columns=["geometry_kind", "geometry"])
    reefs = reefs[reefs.geometry_kind != "point"]
    g, ix, iy, km2 = overlay_cells(shapely.make_valid(reefs.geometry.values), workers, 256, label="coral")
    df = pd.DataFrame({"ix": ix, "iy": iy, "coral_km2": km2}).groupby(["ix", "iy"], as_index=False).sum()
    # overlapping source polygons are not dissolved here: cap at the cell's area
    df["coral_km2"] = np.minimum(df.coral_km2.to_numpy(), cell_km2(df.iy.to_numpy()))
    return df


def _v2_cells(work: Path, workers: int) -> pd.DataFrame | None:
    """Cell x v2 combo (ISA, APEI, seamounts) for the pieces with any v2 layer."""
    gp, cp = work / "faces_v2_geom.parquet", V.tables_dir() / "combos_v2.parquet"
    if not (gp.exists() and cp.exists()):
        return None
    base = gpd.read_parquet(gp, columns=["v2_layers", "geometry"])
    base = base[[len(v) > 0 for v in base["v2_layers"]]].reset_index(drop=True)
    combos = pd.read_parquet(cp)
    cid = {tuple(c): int(i) for i, c in zip(combos.v2_combo_id, combos.layers)}
    v2c = np.array([cid[tuple(v)] for v in base["v2_layers"]], dtype="int32")
    g, ix, iy, km2 = overlay_cells(base.geometry.values, workers, 32, label="v2 piece")
    df = pd.DataFrame({"ix": ix, "iy": iy, "v2_combo_id": v2c[g], "area_km2": km2})
    df = df.groupby(["ix", "iy", "v2_combo_id"], as_index=False)["area_km2"].sum()
    df["area_km2"] = df["area_km2"].astype("float32")
    return df


def _points() -> pd.DataFrame | None:
    """Vent fields and seamounts (a point on each) for exact point-in-polygon counts."""
    rows = []
    for ds in ("vents", "seamounts"):
        p = V.curated_dir() / f"{ds}.parquet"
        if not p.exists():
            continue
        df = gpd.read_parquet(p, columns=["feature_id", "name", "geometry"])
        pts = shapely.point_on_surface(shapely.make_valid(df.geometry.values))
        rows.append(pd.DataFrame({"dataset_id": ds, "feature_id": df.feature_id.astype(str),
                                  "name": df["name"].astype(str) if ds == "vents" else None,
                                  "lon": shapely.get_x(pts), "lat": shapely.get_y(pts)}))
    return pd.concat(rows, ignore_index=True) if rows else None


def area_tables(sea: pd.DataFrame, work: Path, workers: int) -> dict:
    """grid_cells, site_cells, grid_values (+ grid_cells_v2, grid_points) in release/v2/tables/.

    grid_cells   ix:int16, iy:int16, combo_id:int32, unit_id:int32, area_km2:float32 (= sea_cells; unit_id
                 is int32 because v1 unit ids reach ~50,000, over int16)
    site_cells   ix, iy, feature_id (sites.parquet), area_km2: site x cell overlap
    grid_values  one row per sea cell: sea_km2, fishing_hours (GFW, per year), shipping_per_year (AIS
                 positions), port_km, coral_km2, meow_id, ppow_id. A column is all null when its
                 source was not built; port_km is null for unreachable cells.
    grid_cells_v2  ix, iy, v2_combo_id, area_km2 for pieces inside ISA / APEI / seamount layers
    grid_points  dataset_id, feature_id, name, lon, lat (vents and seamounts)
    """
    meta: dict = {"row_group": AREA_ROW_GROUP, "sort": ["iy", "ix"]}
    gc = pd.DataFrame({"ix": sea.ix.to_numpy("int16"), "iy": sea.iy.to_numpy("int16"),
                       "combo_id": sea.combo_id.to_numpy("int32"), "unit_id": sea.unit_id.to_numpy("int32"),
                       "area_km2": sea.area_km2.to_numpy("float32")})
    meta["grid_cells"] = _write_cells(gc, "grid_cells.parquet")
    del gc

    cells = sea.groupby(["ix", "iy"], as_index=False)["area_km2"].sum().rename(columns={"area_km2": "sea_km2"})
    vals = pd.DataFrame({"ix": cells.ix.to_numpy("int16"), "iy": cells.iy.to_numpy("int16"),
                         "sea_km2": cells.sea_km2.to_numpy("float32")})
    have: dict[str, bool] = {}

    def attach(df: pd.DataFrame | None, col: str, src: str, fill) -> None:
        if df is None:
            vals[col] = pd.array([None] * len(vals), dtype="Float32")
            have[col] = False
            return
        m = cells[["ix", "iy"]].merge(df[["ix", "iy", src]], on=["ix", "iy"], how="left")[src]
        if fill is not None:
            m = m.fillna(fill)
        vals[col] = pd.array(m.to_numpy("float64"), dtype="Float32")
        have[col] = True

    from pipeline.build import pressure as P
    fish = pd.read_parquet(P.cells_path()) if P.cells_path().exists() else None
    # GFW is global: a sea cell without a row had no AIS fishing recorded (0, not missing)
    attach(fish, "fishing_hours", "fishing_hours", 0.0)
    sp = grid_dir() / "shipping_cells.parquet"
    attach(pd.read_parquet(sp) if sp.exists() else None, "shipping_per_year", "per_year", 0.0)
    pp = grid_dir() / "port_distance_cells.parquet"
    attach(pd.read_parquet(pp) if pp.exists() else None, "port_km", "dist_km", None)  # unreachable: null
    attach(_coral_cells(workers), "coral_km2", "coral_km2", 0.0)
    bio = _bioregion_cells(cells)
    for t, col in (("MEOW", "meow_id"), ("PPOW", "ppow_id")):
        if bio is None:
            vals[col] = pd.array([None] * len(vals), dtype="Int16")
        else:
            vals[col] = pd.array(np.where(bio[t] >= 0, bio[t], 0), dtype="Int16")
            vals.loc[bio[t] < 0, col] = pd.NA
        have[col] = bio is not None
    meta["grid_values"] = _write_cells(vals, "grid_values.parquet")
    meta["values_built"] = have
    del vals

    sc = _site_cells(workers)
    meta["site_cells"] = _write_cells(sc, "site_cells.parquet") if sc is not None else {"status": "not_built"}
    v2 = _v2_cells(work, workers)
    meta["grid_cells_v2"] = _write_cells(v2, "grid_cells_v2.parquet") if v2 is not None else {"status": "not_built"}
    pts = _points()
    if pts is not None:
        pts.to_parquet(V.tables_dir() / "grid_points.parquet", index=False)
        meta["grid_points"] = {"rows": int(len(pts))}
    else:
        meta["grid_points"] = {"status": "not_built"}
    meta["status"] = "built"
    return meta


def build(work: Path, workers: int, only: str | None = None) -> dict:
    if only == "species-sites":  # needs only the curated geometries, not the sea grid
        meta = V.read_json(V.tables_dir() / "grid_meta.json", {})
        meta["species_site_cells"] = species_site_cells(workers)
        V.write_json(V.tables_dir() / "grid_meta.json", meta)
        return meta
    sea = sea_cells(work, workers)
    meta = V.read_json(V.tables_dir() / "grid_meta.json", {})
    meta.update({"cell_deg": CELL, "cell_convention": "ix = floor((lon + 180) / 0.1), iy = floor((lat + 90) / 0.1)",
                 "sea_cells": int(sea[["ix", "iy"]].drop_duplicates().shape[0]), "generated_at": C.now_iso()})
    if only in (None, "shipping"):
        meta["shipping"] = shipping(sea)
    if only in (None, "ports"):
        meta["port_distance"] = port_distance(sea)
    if only in (None, "area"):  # after shipping and ports: grid_values reads their cell files
        meta["area_tables"] = area_tables(sea, work, workers)
        from pipeline.v2.build import neighbours  # reads grid_cells.parquet written just above
        meta["unit_neighbours"] = neighbours.build(V.tables_dir())
    if only in (None, "species-sites"):  # input of `python -m pipeline.v2 adapters species`
        meta["species_site_cells"] = species_site_cells(workers)
    V.write_json(V.tables_dir() / "grid_meta.json", meta)
    return meta


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", type=Path, default=C.build_dir() / "faces-work")
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 2))
    ap.add_argument("--only", choices=["shipping", "ports", "area", "species-sites"])
    a = ap.parse_args()
    build(a.work, a.workers, a.only)


if __name__ == "__main__":
    main()

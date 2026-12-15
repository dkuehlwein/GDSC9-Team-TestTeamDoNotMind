"""Protection over the years (partner theme PT-2, docs/wiki/partner-themes.md): how much of each
sea unit was protected by the end of each year, overlaps counted once.

Input : release/v2/tables/grid_cells.parquet   ix, iy, combo_id, unit_id, area_km2 (grid.py)
        release/tables/combos.parquet          combo_id, layers
        $GDSC_BUILD_DIR/curated/{wdpa-mpa,wdpa-oecm,mpatlas}.parquet  (v1 adapters: geometry,
                                               layer_id, valid_from)
Output: release/v2/tables/progress_units.parquet  unit_id, group, year (null = no year), area_km2
        grid_meta.json "progress"               counts, method

`group` is "protected" (the layers pct_protected counts: wdpa.mpa.designated, wdpa.oecm) or
"highly" (MPAtlas full + high, as pct_highly_protected). A row says: this much of the unit's
protected area (as the faces count it today) first became protected in `year`.

Method, per 0.1 degree cell (the shared grid, ~11 km):
1. The cell's protected sea area per unit comes from grid_cells (the same faces as every other
   figure), so a place's rows add up to its pct_protected numerator.
2. The year split comes from the source polygons that touch the cell: with one year only, it
   all counts in that year; with several, the union of the polygons of each year onwards is
   measured inside the cell (earliest year first), so an area inside two parks counts once, in
   the year of the older one. A polygon with no year (WDPA STATUS_YR 0, MPAtlas without a date)
   counts last, as "no year".
3. The cell's split is applied to every unit in the cell. Protected sea area with no source
   polygon in the cell (rare: geometry fixes in the faces build) counts as "no year".
Years: WDPA STATUS_YR; MPAtlas implemented date, else designated date (the adapters'
valid_from). Points (MPAs reported as a point) are left out, as in the faces.

Runs on the build laptop after grid.py (needs the curated geometries):
  python -m pipeline.v2.build.progress [--workers N]
"""
from __future__ import annotations

import argparse
import json
import math
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import shapely

from pipeline.adapters import common as C

CELL = 0.1
NX = 3600
NO_YEAR = 9999  # sorts last; written as null
GROUPS = {
    "protected": (("wdpa-mpa", "wdpa-oecm"), ("wdpa.mpa.designated", "wdpa.oecm")),
    "highly": (("mpatlas",), ("mpatlas.full", "mpatlas.high")),
}


def year_of(valid_from) -> int:
    """Year of a partial ISO date ("1973", "2008-12"); NO_YEAR when missing or implausible."""
    if valid_from is None or (isinstance(valid_from, float) and math.isnan(valid_from)):
        return NO_YEAR
    s = str(valid_from).strip()
    if len(s) < 4 or not s[:4].isdigit():
        return NO_YEAR
    y = int(s[:4])
    return y if 1800 <= y <= 2100 else NO_YEAR


def load_features(curated: Path, datasets, layers) -> tuple[np.ndarray, np.ndarray, dict]:
    """Polygonal geometries and years of the features in `layers` (points left out)."""
    import geopandas as gpd
    geoms, years, stats = [], [], {}
    for ds in datasets:
        p = curated / f"{ds}.parquet"
        if not p.exists():
            stats[ds] = {"status": "not_built", "missing": str(p)}
            continue
        df = gpd.read_parquet(p, columns=["feature_id", "layer_id", "valid_from", "geometry"])
        df = df[df.layer_id.isin(layers) & df.geometry.notna()]
        g = shapely.make_valid(df.geometry.values)
        poly = np.isin(shapely.get_type_id(g), (3, 6, 7))  # Polygon, MultiPolygon, GeometryCollection
        y = np.array([year_of(v) for v in df.valid_from], dtype="int32")
        geoms.append(g[poly])
        years.append(y[poly])
        stats[ds] = {"features": int(poly.sum()), "points_left_out": int((~poly).sum()),
                     "no_year": int((y[poly] == NO_YEAR).sum())}
    if not geoms:
        return np.empty(0, object), np.empty(0, "int32"), stats
    return np.concatenate(geoms), np.concatenate(years), stats


def _clip_job(args):
    """(cell key, year, piece wkb) of features clipped to the given cells."""
    out = []
    for wkb, year, keys in args:
        g = shapely.from_wkb(wkb)
        keys = np.asarray(keys, "int64")
        ix, iy = keys % NX, keys // NX
        boxes = shapely.box(ix * CELL - 180, iy * CELL - 90, (ix + 1) * CELL - 180, (iy + 1) * CELL - 90)
        for piece in C._katana(g, max_vertices=500):
            x0, y0, x1, y1 = piece.bounds
            near = (ix * CELL - 180 <= x1) & ((ix + 1) * CELL - 180 >= x0) & (iy * CELL - 90 <= y1) & \
                   ((iy + 1) * CELL - 90 >= y0)
            if not near.any():
                continue
            shapely.prepare(piece)
            b = boxes[near]
            hit = shapely.intersects(piece, b)
            if not hit.any():
                continue
            inside = shapely.contains_properly(piece, b[hit])
            parts = np.where(inside, b[hit], shapely.intersection(piece, b[hit]))
            for k, part in zip(keys[near][hit].tolist(), parts):
                if part is not None and not part.is_empty:
                    out.append((k, int(year), shapely.to_wkb(part)))
    return out


def _union_job(cells):
    """(cell key, year, fraction) for cells whose polygons carry several years."""
    out = []
    for key, pieces in cells:
        by_year: dict[int, list] = {}
        for y, wkb in pieces:
            by_year.setdefault(y, []).append(shapely.from_wkb(wkb))
        acc, prev, incr = None, 0.0, []
        for y in sorted(by_year):
            u = shapely.union_all(by_year[y] + ([acc] if acc is not None else []))
            a = float(shapely.area(u))
            incr.append((y, a - prev))
            acc, prev = u, a
        if prev <= 0:
            continue
        for y, d in incr:
            if d > 0:
                out.append((key, y, d / prev))
    return out


def _run(fn, jobs, workers):
    if workers <= 1:
        return [r for j in jobs for r in fn(j)]
    with ProcessPoolExecutor(max_workers=workers) as ex:
        return [r for res in ex.map(fn, jobs, chunksize=1) for r in res]


def cell_year_fractions(geoms: np.ndarray, years: np.ndarray, workers: int) -> pd.DataFrame:
    """key (iy * 3600 + ix), year, frac: share of the cell's protected area first protected in year."""
    from pipeline.v2.build.grid import overlay_cells
    if not len(geoms):
        return pd.DataFrame({"key": pd.Series(dtype="int64"), "year": pd.Series(dtype="int32"),
                             "frac": pd.Series(dtype="float64")})
    g, ix, iy, _a = overlay_cells(geoms, workers, 16, label="progress")
    df = pd.DataFrame({"g": g, "key": iy.astype("int64") * NX + ix.astype("int64"), "year": years[g]})
    df = df.drop_duplicates(["g", "key"])
    ny = df.groupby("key").year.nunique()
    single = df[df.key.isin(ny.index[ny == 1])].drop_duplicates("key")[["key", "year"]].assign(frac=1.0)
    multi = df[df.key.isin(ny.index[ny > 1])]
    if multi.empty:
        return single.reset_index(drop=True)
    # clip each feature to its multi-year cells, then measure the unions per cell
    wkbs = {int(i): shapely.to_wkb(geoms[i]) for i in multi.g.unique()}
    per_feat = multi.groupby("g").key.apply(list)
    order = sorted(per_feat.index, key=lambda i: -len(wkbs[i]))
    feats = [(wkbs[int(i)], int(years[i]), per_feat[i]) for i in order]
    pieces = _run(_clip_job, [feats[s:s + 8] for s in range(0, len(feats), 8)], workers)
    cells: dict[int, list] = {}
    for k, y, w in pieces:
        cells.setdefault(k, []).append((y, w))
    items = list(cells.items())
    rows = _run(_union_job, [items[s:s + 500] for s in range(0, len(items), 500)], workers)
    multi_df = pd.DataFrame(rows, columns=["key", "year", "frac"])
    return pd.concat([single, multi_df], ignore_index=True)


def allocate(grid_cells: pd.DataFrame, group_combos: set[int], fractions: pd.DataFrame) -> pd.DataFrame:
    """unit_id, year, area_km2: each cell's protected area per unit split by the cell's years."""
    gc = grid_cells[grid_cells.combo_id.isin(group_combos)]
    gc = gc.assign(key=gc.iy.astype("int64") * NX + gc.ix.astype("int64"))
    prot = gc.groupby(["key", "unit_id"], as_index=False).area_km2.sum()
    m = prot.merge(fractions, on="key", how="left")
    m["year"] = m.year.fillna(NO_YEAR).astype("int32")
    m["frac"] = m.frac.fillna(1.0)
    m["area_km2"] = m.area_km2.astype("float64") * m.frac
    return m.groupby(["unit_id", "year"], as_index=False).area_km2.sum()


def build(tables: Path, v1_tables: Path, curated: Path, workers: int) -> dict:
    src = tables / "grid_cells.parquet"
    if not src.exists() or not (v1_tables / "combos.parquet").exists():
        return {"status": "not_built", "reason": "no grid_cells.parquet or combos.parquet"}
    combos = pq.read_table(v1_tables / "combos.parquet", columns=["combo_id", "layers"]).to_pylist()
    grid_cells = pq.read_table(src, columns=["ix", "iy", "combo_id", "unit_id", "area_km2"]).to_pandas()
    parts, meta = [], {}
    for group, (datasets, layers) in GROUPS.items():
        ids = {int(c["combo_id"]) for c in combos if set(c["layers"] or ()) & set(layers)}
        geoms, years, stats = load_features(curated, datasets, layers)
        if not len(geoms):
            meta[group] = {"status": "not_built", **stats}
            continue
        fr = cell_year_fractions(geoms, years, workers)
        out = allocate(grid_cells, ids, fr).assign(group=group)
        parts.append(out)
        total = float(out.area_km2.sum())
        meta[group] = {"status": "built", **stats, "area_km2": round(total, 1),
                       "no_year_share": round(float(out[out.year == NO_YEAR].area_km2.sum()) / total, 6)
                       if total > 0 else None}
    if not parts:
        return {"status": "not_built", **meta}
    df = pd.concat(parts, ignore_index=True)
    df = df[df.area_km2 > 0].sort_values(["group", "unit_id", "year"]).reset_index(drop=True)
    t = pa.table({"unit_id": pa.array(df.unit_id.astype("int32")),
                  "group": pa.array(df.group.astype(str)),
                  "year": pa.array([None if y == NO_YEAR else int(y) for y in df.year], pa.int16()),
                  "area_km2": pa.array(df.area_km2.astype("float64"))})
    pq.write_table(t, tables / "progress_units.parquet", compression="zstd")
    return {"status": "built", "rows": int(len(df)), "built_at": datetime.now(timezone.utc).isoformat(
        timespec="seconds"), "method": "0.1 degree cells, overlaps counted once in the earliest year", **meta}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tables", type=Path, default=None, help="release/v2/tables (default: the pipeline's)")
    ap.add_argument("--workers", type=int, default=max(1, (__import__("os").cpu_count() or 2) - 1))
    a = ap.parse_args()
    tables = a.tables
    if tables is None:
        from pipeline.v2 import common as V
        tables = V.tables_dir()
    meta = build(tables, C.release_dir() / "tables", C.build_dir() / "curated", a.workers)
    gm = tables / "grid_meta.json"
    if gm.exists():
        m = json.loads(gm.read_text(encoding="utf-8"))
        m["progress"] = meta
        gm.write_text(json.dumps(m, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"progress: {json.dumps(meta)}")


if __name__ == "__main__":
    main()

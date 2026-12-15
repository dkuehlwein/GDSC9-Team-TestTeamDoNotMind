"""Exact site pieces for the shortlist what-if (docs/wiki/v2-app.md "Shortlist what-if").

Input : $GDSC_BUILD_DIR/faces-work/faces_geom.parquet  unit_id, combo_id, geometry (pipeline.build.faces)
        release/tables/combos.parquet                  combo_id, layers
        release/tables/units.parquet                   unit_id (the ids every figure uses)
        $GDSC_BUILD_DIR/curated/{ebsa,imma,kba,isra}.parquet  feature_id, layer_id, geometry
                                                       (the same site polygons as pipeline.build.sites)
Output: release/v2/tables/site_pieces.parquet       piece_id, unit_id, protected, area_km2
        release/v2/tables/site_piece_index.parquet  site_id, piece_id (sorted by site_id)
        release/v2/tables/grid_meta.json "site_pieces"  counts, checks, build seconds

A piece is the part of one atomic unit that is covered by exactly one set of important sites and
is either inside or outside the protection mask P (wdpa.mpa.designated or wdpa.oecm: what
pct_protected counts, the designation scenario's baseline). Pieces never overlap, so the area a
shortlist would newly protect in a scope is the sum of the unprotected pieces whose unit is in
the scope and whose site set meets the shortlist, each piece once (no double counting where
sites overlap, no spreading of a site over a grid cell).

Method: the v1 faces already split every unit by P and by each important layer. Each face that
lies inside at least one important layer is split again by the individual site polygons of the
layers in its combo (each site's part is cut against the pieces made so far, so a point ends in
one piece only). Pieces of one unit with the same protection and site set are merged, so no
combo id is stored (combo ids change when a layer is added; unit ids are checked against
units.parquet). Areas are geodesic (pyproj.Geod WGS84, as the faces). Pieces under 1 m2 are
dropped.

Runs on the build laptop after the faces and grid steps:
  python -m pipeline.v2.build.site_pieces [--workers N]
"""
from __future__ import annotations

import argparse
import json
import os
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import shapely

from pipeline.adapters import common as C
from pipeline.build.faces import LAYER_META, _polys, geodesic_km2

PROTECTED = ("wdpa.mpa.designated", "wdpa.oecm")  # same default as pct_protected and sites.py
IMPORTANT = tuple(lid for lid, m in LAYER_META.items() if m[1] == "important")
MIN_PIECE_KM2 = 1e-6
INDEX_ROW_GROUP = 4096
PIECE_ROW_GROUP = 16384

_S: dict = {}


def load_sites(curated: Path) -> gpd.GeoDataFrame:
    """The important-site polygons exactly as pipeline.build.sites reads them (feature_id, layer_id)."""
    frames = []
    for f in sorted(curated.glob("*.parquet")):
        if f.stem == "eez":
            continue
        cols = pq.ParquetFile(f).schema_arrow.names
        if "layer_id" not in cols:
            continue
        keep = [c for c in ("feature_id", "layer_id", "geometry_kind", "geometry") if c in cols]
        df = gpd.read_parquet(f, columns=keep)
        frames.append(df[df.layer_id.isin(IMPORTANT)])
    sites = gpd.GeoDataFrame(pd.concat(frames, ignore_index=True), crs="EPSG:4326")
    if "geometry_kind" in sites.columns:
        sites = sites[sites.geometry_kind != "point"]
    sites = sites.reset_index(drop=True)
    sites["geometry"] = shapely.make_valid(sites.geometry.values)
    return sites[["feature_id", "layer_id", "geometry"]]


def _init(curated: str) -> None:
    sites = load_sites(Path(curated))
    _S["geoms"] = np.array([_polys(g) for g in sites.geometry.values], dtype=object)
    _S["by_layer"] = {}
    for lid in IMPORTANT:
        idx = np.flatnonzero((sites.layer_id == lid).to_numpy() & np.array([g is not None for g in _S["geoms"]]))
        if len(idx):
            _S["by_layer"][lid] = (idx, shapely.STRtree(_S["geoms"][idx]))


def _safe(fn, a, b):
    try:
        return _polys(fn(a, b))
    except shapely.errors.GEOSException:
        return _polys(fn(shapely.make_valid(shapely.set_precision(a, 1e-9)),
                         shapely.make_valid(shapely.set_precision(b, 1e-9))))


def _bbox_overlap(a, b) -> bool:
    return not (a[2] < b[0] or b[2] < a[0] or a[3] < b[1] or b[3] < a[1])


def split_face(face, site_geoms: list[tuple[int, object]]) -> list[tuple[object, frozenset]]:
    """Split a face by site polygons into non-overlapping pieces, each with its set of sites.
    Only the parts inside at least one site are returned."""
    pieces: list[list] = []  # [geom, set, bounds]
    for sid, sg in site_geoms:
        part = _safe(shapely.intersection, sg, face)
        if part is None:
            continue
        nxt = []
        pb = part.bounds
        for g, s, b in pieces:
            if part is None or not _bbox_overlap(b, pb) or not shapely.intersects(g, part):
                nxt.append([g, s, b])
                continue
            inside = _safe(shapely.intersection, g, part)
            if inside is None or inside.area <= 0:
                nxt.append([g, s, b])
                continue
            outside = _safe(shapely.difference, g, part)
            nxt.append([inside, s | {sid}, inside.bounds])
            if outside is not None:
                nxt.append([outside, s, outside.bounds])
            part = _safe(shapely.difference, part, g)
            pb = part.bounds if part is not None else pb
        if part is not None:
            nxt.append([part, frozenset([sid]), part.bounds])
        pieces = nxt
    return [(g, s) for g, s, _ in pieces]


def _one(args):
    unit_id, protected, layers, wkb = args
    face = shapely.from_wkb(wkb)
    cand: list[tuple[int, object]] = []
    for lid in layers:
        if lid not in _S["by_layer"]:
            continue
        idx, tree = _S["by_layer"][lid]
        for j in tree.query(face, predicate="intersects"):
            sid = int(idx[j])
            cand.append((sid, _S["geoms"][sid]))
    cand.sort(key=lambda x: x[0])
    out = []
    for g, s in split_face(face, cand):
        a = geodesic_km2(g)
        if a >= MIN_PIECE_KM2:
            out.append((unit_id, protected, tuple(sorted(s)), a))
    return out


def build(release: Path, build_dir: Path, workers: int) -> dict:
    t0 = time.time()
    tables = release / "tables"
    v2t = release / "v2" / "tables"
    v2t.mkdir(parents=True, exist_ok=True)
    curated = build_dir / "curated"
    combos = pd.read_parquet(tables / "combos.parquet")
    layers_of = {int(c): set(l) for c, l in zip(combos.combo_id, combos.layers)}
    units = set(pd.read_parquet(tables / "units.parquet", columns=["unit_id"]).unit_id.astype(int))
    faces = gpd.read_parquet(build_dir / "faces-work" / "faces_geom.parquet")
    fu = set(faces.unit_id.astype(int))
    if fu - units:
        raise SystemExit(f"faces_geom has {len(fu - units)} unit ids not in release units.parquet "
                         f"(e.g. {sorted(fu - units)[:3]}): rebuild the faces first")
    jobs = []
    for u, c, g in zip(faces.unit_id, faces.combo_id, faces.geometry.values):
        ls = layers_of[int(c)]
        imp = sorted(ls & set(IMPORTANT))
        if imp:
            jobs.append((int(u), bool(ls & set(PROTECTED)), imp, shapely.to_wkb(g)))
    del faces
    jobs.sort(key=lambda j: -len(j[3]))
    print(f"site pieces: {len(jobs)} faces inside an important layer", flush=True)
    rows: list = []
    with ProcessPoolExecutor(max_workers=workers, initializer=_init, initargs=(str(curated),)) as ex:
        for i, res in enumerate(ex.map(_one, jobs, chunksize=1)):
            rows.extend(res)
            if (i + 1) % 500 == 0:
                print(f"faces done: {i + 1}/{len(jobs)} ({time.time() - t0:.0f}s)", flush=True)

    sites = load_sites(curated)
    site_ids = sites.feature_id.astype(str).to_numpy()
    # Merge the pieces of one unit with the same protection and site set (drops the combo).
    acc: dict[tuple, float] = {}
    for u, p, s, a in rows:
        k = (u, p, s)
        acc[k] = acc.get(k, 0.0) + a
    keys = sorted(acc, key=lambda k: (k[0], k[1], k[2]))
    piece_id = np.arange(len(keys), dtype="int32")
    pieces = pa.table({
        "piece_id": piece_id,
        "unit_id": pa.array([k[0] for k in keys], pa.int32()),
        "protected": pa.array([k[1] for k in keys], pa.bool_()),
        "area_km2": pa.array([acc[k] for k in keys], pa.float64()),
    })
    pq.write_table(pieces, v2t / "site_pieces.parquet", row_group_size=PIECE_ROW_GROUP, compression="zstd")
    si, pi = [], []
    for i, k in enumerate(keys):
        for s in k[2]:
            si.append(site_ids[s])
            pi.append(i)
    idx = pd.DataFrame({"site_id": si, "piece_id": np.asarray(pi, dtype="int32")}).sort_values(["site_id", "piece_id"])
    pq.write_table(pa.Table.from_pandas(idx, preserve_index=False), v2t / "site_piece_index.parquet",
                   row_group_size=INDEX_ROW_GROUP, compression="zstd")

    # Checks against sites.parquet: a site's pieces add up to its sea area, the protected ones to
    # its protected km2 (both measured by sites.py on the whole site polygon, so land or parts
    # outside every unit make the pieces smaller).
    area = pieces.column("area_km2").to_numpy()
    prot = pieces.column("protected").to_numpy()
    j = idx.piece_id.to_numpy()
    per = pd.DataFrame({"site_id": idx.site_id.to_numpy(), "sea": area[j], "unprot": np.where(prot[j], 0.0, area[j])})
    per = per.groupby("site_id").sum()
    st = pd.read_parquet(tables / "sites.parquet", columns=["feature_id", "area_km2", "protected_km2"]).set_index("feature_id")
    st = st.join(per, how="left").fillna({"sea": 0.0, "unprot": 0.0})
    ref = (st.area_km2 - st.protected_km2).clip(lower=0)
    err = (st.unprot - ref).abs() / st.area_km2.where(st.area_km2 > 0)
    meta = {
        "built_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "method": "v1 faces split by each important-site polygon; pieces merged per (unit, protected, site set)",
        "protected_layers": list(PROTECTED),
        "faces_split": len(jobs),
        "pieces": int(len(keys)),
        "index_rows": int(len(idx)),
        "sites_with_pieces": int((st.sea > 0).sum()),
        "sites_without_pieces": sorted(st.index[st.sea <= 0].tolist())[:20],
        "sites_gain_off_by_over_1pct_of_area": int((err > 0.01).sum()),
        "max_gain_error_share_of_area": round(float(err.max()), 6) if err.notna().any() else None,
        "seconds": round(time.time() - t0, 1),
        "sizes_bytes": {n: (v2t / n).stat().st_size for n in ("site_pieces.parquet", "site_piece_index.parquet")},
    }
    return meta


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 2))
    a = ap.parse_args()
    release = C.release_dir()
    meta = build(release, C.build_dir(), a.workers)
    gm = release / "v2" / "tables" / "grid_meta.json"
    if gm.exists():
        m = json.loads(gm.read_text(encoding="utf-8"))
        m["site_pieces"] = meta
        gm.write_text(json.dumps(m, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"site_pieces: {json.dumps(meta)}")


if __name__ == "__main__":
    main()

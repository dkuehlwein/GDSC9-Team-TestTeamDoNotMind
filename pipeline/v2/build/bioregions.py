"""MEOW + PPOW bioregions on the face geometry (option A of the review, v2.1).

Input : $GDSC_BUILD_DIR/v2/curated/meow-ppow.parquet, $GDSC_BUILD_DIR/faces-work/faces_geom.parquet,
        optional $GDSC_BUILD_DIR/gfw/pressure_cells.parquet.
Output: release/v2/tables/bioregion_faces.parquet  bioregion_id, unit_id, combo_id, area_km2, fishing_hours
        release/v2/tables/bioregions.parquet       bioregion_id, feature_id, name, type, realm, province,
                                                   biome, area_km2 (sea area in our units), unit_ids
        release/v2/tables/places_v2.parquet        bioregion places: place_id "bioregion:<slug>", kind
                                                   "bioregion", name, aliases, bbox, bioregion_id
        release/v2/quality/bioregion_faces.json    uncovered share per unit, overlaps
        $GDSC_BUILD_DIR/v2/bioregion_faces_geom.parquet (pieces, for later passes)
The 572 unit_ids are not renumbered and the 13.8M MEOW vertices never enter the faces: each
face is cut by the bioregions once, so any v1 statistic (protected, important, pressure) can be
summed per bioregion with the face's combo_id. fishing_hours is per year (GFW window), spread
evenly over each 0.1 degree cell's sea, as pipeline.build.pressure.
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
from pipeline.build.faces import MIN_FACE_KM2, _polys, geodesic_km2
from pipeline.v2 import common as V
from pipeline.v2.build.deepsea import _fishing_hours

_B: dict = {}


def _init(piece_wkbs: list[bytes], piece_bio: list[int]) -> None:
    _B["g"] = np.array(shapely.from_wkb(piece_wkbs))
    _B["b"] = np.asarray(piece_bio)
    _B["t"] = shapely.STRtree(_B["g"])


def _cut(args) -> list[tuple]:
    """(face index, bioregion_id, km2, wkb) for one face."""
    fi, wkb = args
    g = shapely.from_wkb(wkb)
    idx = _B["t"].query(g, predicate="intersects")
    by_bio: dict[int, list] = {}
    for i in idx:
        p = _polys(shapely.intersection(g, _B["g"][i]))
        if p is not None:
            by_bio.setdefault(int(_B["b"][i]), []).append(p)
    out = []
    for b, parts in by_bio.items():
        u = _polys(shapely.union_all(parts)) if len(parts) > 1 else parts[0]
        a = geodesic_km2(u)
        if a >= MIN_FACE_KM2:
            out.append((fi, b, a, shapely.to_wkb(u)))
    return out


def build(work: Path, workers: int) -> pd.DataFrame:
    meow_p = V.curated_dir() / "meow-ppow.parquet"
    if not meow_p.exists():
        raise SystemExit("no curated meow-ppow: run python -m pipeline.v2 adapters meow")
    meow = gpd.read_parquet(meow_p)
    meow["bioregion_id"] = meow["source_id"].astype(int)
    pieces, bio = [], []
    for b, g in zip(meow.bioregion_id, meow.geometry.values):
        for p in C._katana(g, max_vertices=2000):
            pieces.append(shapely.to_wkb(p))
            bio.append(int(b))
    print(f"{len(meow)} bioregions -> {len(pieces)} pieces", flush=True)
    faces = gpd.read_parquet(work / "faces_geom.parquet")
    jobs = [(i, shapely.to_wkb(g)) for i, g in enumerate(faces.geometry.values)]
    jobs.sort(key=lambda j: -len(j[1]))
    rows = []
    with ProcessPoolExecutor(max_workers=workers, initializer=_init, initargs=(pieces, bio)) as ex:
        for i, res in enumerate(ex.map(_cut, jobs, chunksize=4)):
            rows.extend(res)
            if (i + 1) % 1000 == 0:
                print(f"faces done: {i + 1}/{len(jobs)}", flush=True)
    fi = np.array([r[0] for r in rows], dtype="int64")
    geom = gpd.GeoDataFrame({"bioregion_id": np.array([r[1] for r in rows], dtype="int32"),
                             "unit_id": faces.unit_id.to_numpy("int32")[fi],
                             "combo_id": faces.combo_id.to_numpy("int32")[fi],
                             "area_km2": np.array([r[2] for r in rows])},
                            geometry=shapely.from_wkb([r[3] for r in rows]), crs="EPSG:4326")
    geom.to_parquet(V.build_root() / "bioregion_faces_geom.parquet")
    hours = _fishing_hours(geom.geometry.values, workers)
    geom["fishing_hours"] = hours if hours is not None else np.nan

    out = V.tables_dir()
    bf = (pd.DataFrame(geom.drop(columns="geometry"))
          .groupby(["bioregion_id", "unit_id", "combo_id"], as_index=False)
          .agg(area_km2=("area_km2", "sum"), fishing_hours=("fishing_hours", lambda s: s.sum(min_count=1))))
    bf.to_parquet(out / "bioregion_faces.parquet", index=False)

    # Quality: how much of each unit no bioregion covers, and any double cover.
    face_area = pd.Series([geodesic_km2(g) for g in faces.geometry.values]).groupby(faces.unit_id.values).sum()
    covered = bf.groupby("unit_id")["area_km2"].sum().reindex(face_area.index).fillna(0.0)
    share = (1 - covered / face_area.clip(lower=1e-9))
    report = {"dataset_id": "bioregion_faces", "generated_at": C.now_iso(),
              "uncovered_share_world": round(float(1 - covered.sum() / face_area.sum()), 6),
              "units_with_uncovered_share_over_1pct": {str(k): round(float(v), 4) for k, v in share[share > 0.01].items()},
              "units_double_covered_over_1pct": {str(k): round(float(-v), 4) for k, v in share[share < -0.01].items()},
              "note": "uncovered = sea area of our units outside every MEOW/PPOW polygon (mostly coastline "
                      "generalisation); negative = MEOW and PPOW overlap there."}
    V.write_json(V.release_root() / "quality" / "bioregion_faces.json", report)

    area = bf.groupby("bioregion_id")["area_km2"].sum()
    units = bf.groupby("bioregion_id")["unit_id"].apply(lambda s: sorted(set(int(x) for x in s)))
    attrs = [json.loads(a) for a in meow["attrs"]]
    regions = pd.DataFrame({
        "bioregion_id": meow.bioregion_id.to_numpy("int32"), "feature_id": meow.feature_id.astype(str),
        "name": meow["name"].astype(str), "type": [a.get("type") for a in attrs],
        "realm": [a.get("realm") for a in attrs], "province": [a.get("province") for a in attrs],
        "biome": [a.get("biome") for a in attrs],
        "area_km2": area.reindex(meow.bioregion_id).fillna(0.0).to_numpy(),
        "unit_ids": [units.get(b, []) for b in meow.bioregion_id],
    })
    regions.to_parquet(out / "bioregions.parquet", index=False)

    slugs: dict[str, int] = {}
    pid = []
    for n, t in zip(regions["name"], regions["type"]):
        s = f"bioregion:{C.slug(n)}" + ("" if t != "PPOW" else "-pelagic")
        slugs[s] = slugs.get(s, 0) + 1
        pid.append(s if slugs[s] == 1 else f"{s}-{slugs[s]}")
    places = pd.DataFrame({
        "place_id": pid, "kind": "bioregion", "name": regions["name"],
        "aliases": [[n, f"{n} ({'ecoregion' if t == 'MEOW' else 'pelagic province'})"] for n, t in
                    zip(regions["name"], regions["type"])],
        "bbox": [list(map(float, C.bbox_antimeridian(g))) for g in meow.geometry.values],
        "bioregion_id": regions.bioregion_id,
    })
    places.to_parquet(out / "places_v2.parquet", index=False)
    print(f"{len(bf)} bioregion x face rows, {len(regions)} bioregions; uncovered share of the sea "
          f"{report['uncovered_share_world']:.4%}")
    return bf


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", type=Path, default=C.build_dir() / "faces-work")
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 2))
    a = ap.parse_args()
    build(a.work, a.workers)


if __name__ == "__main__":
    main()

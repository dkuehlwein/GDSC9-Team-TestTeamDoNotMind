"""Warm-water coral reefs per atomic unit (v2.2; kept out of the faces on purpose).

Input : $GDSC_BUILD_DIR/v2/curated/coral-reefs.parquet, $GDSC_BUILD_DIR/curated/eez.parquet,
        $GDSC_BUILD_DIR/faces-work/layer_<v1 layer>.parquet.
Output: release/v2/tables/coral_units.parquet, one row per unit with reefs:
  unit_id, coral_km2                 reef area in the unit (reef polygons dissolved, so
                                     overlapping source polygons are not counted twice)
  coral_protected_km2                inside designated MPAs + OECMs (as the v1 indicators)
  coral_highly_protected_km2         inside MPAtlas fully + highly protected zones
  coral_important_km2                inside EBSA/IMMA/KBA/ISRA
  coral_points, coral_points_protected   reefs known only as points (counted, no area)
Answers E-02 "what share of the world's coral reefs is protected, per country?": sum the
units of a place (places.parquet unit_ids), share = protected / coral km2. Reef polygons on
land in our coastline are clipped away (the units are the sea).
"""
from __future__ import annotations

import argparse
import os
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely

from pipeline.adapters import common as C
from pipeline.build.faces import LAYER_META, _polys, geodesic_km2
from pipeline.build.sites import DEFAULT_PROTECTED, HIGHLY
from pipeline.v2 import common as V
from pipeline.v2.build._overlay import Cover
from pipeline.v2.build.deepsea import _layer_paths

IMPORTANT = tuple(lid for lid, m in LAYER_META.items() if m[1] == "important")
_R: dict = {}


def _init(coral_wkbs: list[bytes], work: str) -> None:
    _R["g"] = np.array(shapely.from_wkb(coral_wkbs))
    _R["t"] = shapely.STRtree(_R["g"])
    w = Path(work)
    _R["prot"] = Cover.from_files(_layer_paths(w, DEFAULT_PROTECTED))
    _R["high"] = Cover.from_files(_layer_paths(w, HIGHLY))
    _R["imp"] = Cover.from_files(_layer_paths(w, IMPORTANT))


def _unit(args) -> tuple | None:
    unit_id, wkb = args
    unit = shapely.from_wkb(wkb)
    idx = _R["t"].query(unit, predicate="intersects")
    if len(idx) == 0:
        return None
    reef = _polys(shapely.intersection(shapely.union_all(_R["g"][idx]), unit))
    if reef is None:
        return None
    return (unit_id, geodesic_km2(reef), _R["prot"].km2(reef), _R["high"].km2(reef), _R["imp"].km2(reef))


def build(curated_v1: Path, work: Path, workers: int) -> pd.DataFrame:
    p = V.curated_dir() / "coral-reefs.parquet"
    if not p.exists():
        raise SystemExit("no curated coral-reefs: run python -m pipeline.v2 adapters coral")
    coral = gpd.read_parquet(p)
    poly = coral[coral.geometry_kind != "point"]
    pts = coral[coral.geometry_kind == "point"]
    units = gpd.read_parquet(curated_v1 / "eez.parquet", columns=["unit_id", "geometry"])
    # Only units near a reef; big units first so the pool stays busy.
    tree = shapely.STRtree(units.geometry.values)
    near = np.unique(tree.query(poly.geometry.values, predicate="intersects")[1])
    jobs = [(int(units.unit_id.iloc[i]), shapely.to_wkb(units.geometry.iloc[i])) for i in near]
    jobs.sort(key=lambda j: -len(j[1]))
    with ProcessPoolExecutor(max_workers=workers, initializer=_init,
                             initargs=([shapely.to_wkb(g) for g in poly.geometry.values], str(work))) as ex:
        res = [r for r in ex.map(_unit, jobs, chunksize=1) if r is not None]
    df = pd.DataFrame(res, columns=["unit_id", "coral_km2", "coral_protected_km2", "coral_highly_protected_km2",
                                    "coral_important_km2"])
    for c in df.columns[2:]:
        df[c] = np.minimum(df[c], df["coral_km2"])
    # Points: nearest unit, inside protected or not.
    if len(pts):
        prot = Cover.from_files(_layer_paths(work, DEFAULT_PROTECTED))
        near_pt = tree.query_nearest(pts.geometry.values, return_distance=False)
        pu = pd.DataFrame({"unit_id": units.unit_id.to_numpy()[near_pt[1]],
                           "inside": prot.contains_points(pts.geometry.values)[near_pt[0]]})
        cnt = pu.groupby("unit_id").agg(coral_points=("inside", "size"), coral_points_protected=("inside", "sum"))
        df = df.merge(cnt, left_on="unit_id", right_index=True, how="outer")
    else:
        df["coral_points"], df["coral_points_protected"] = 0, 0
    df = df.fillna({"coral_km2": 0.0, "coral_protected_km2": 0.0, "coral_highly_protected_km2": 0.0,
                    "coral_important_km2": 0.0, "coral_points": 0, "coral_points_protected": 0})
    df = df.astype({"unit_id": "int32", "coral_points": "int32", "coral_points_protected": "int32"})
    df = df.sort_values("unit_id").reset_index(drop=True)
    df.to_parquet(V.tables_dir() / "coral_units.parquet", index=False)
    tot = df.coral_km2.sum()
    print(f"{len(df)} units with reefs, {tot:,.0f} km2 of reef at sea, "
          f"{df.coral_protected_km2.sum() / max(tot, 1e-9):.1%} in MPAs/OECMs")
    return df


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--curated", type=Path, default=C.build_dir() / "curated")
    ap.add_argument("--work", type=Path, default=C.build_dir() / "faces-work")
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 2))
    a = ap.parse_args()
    build(a.curated, a.work, a.workers)


if __name__ == "__main__":
    main()

"""Per-feature tables for seamounts and hydrothermal vents (deep-sea habitats, v2.1).

Input : $GDSC_BUILD_DIR/v2/curated/{seamounts,vents,isa-*}.parquet (python -m pipeline.v2 adapters),
        $GDSC_BUILD_DIR/faces-work/layer_<v1 layer>.parquet (pipeline.build.faces),
        $GDSC_BUILD_DIR/curated/eez.parquet (the v1 atomic units),
        optional $GDSC_BUILD_DIR/gfw/pressure_cells.parquet (pipeline.build.pressure).
Output: release/v2/tables/seamount_stats.parquet  one row per seamount (~10k), columns below
        release/v2/tables/vent_stats.parquet      one row per vent field (721)

Seamounts (answers E-01 "which large seamount fields are unprotected?"):
  feature_id, lon, lat (representative point), area_km2 (geodesic), height_m, peak_depth_m,
  protected_km2 / protected_share / is_gap   designated MPAs + OECMs (as sites.parquet)
  highly_protected_km2                       MPAtlas fully + highly protected
  important_km2                              EBSA, IMMA, KBA, ISRA (union)
  isa_contract_km2, isa_crusts_km2           ISA exploration contracts (all minerals / crusts)
  apei_km2                                   ISA APEIs
  high_seas_km2                              part on the high seas (ABNJ)
  fishing_hours                              GFW apparent fishing hours per year (null if no GFW)
  unit_ids, iso3
Vents: feature_id, lon, lat, activity, unit_id, is_high_seas, iso3, in_protected,
  in_highly_protected, in_important, in_isa_contract, isa_feature_id, isa_dataset_id, in_apei.
A point on a polygon edge counts as inside.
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
from pipeline.build.faces import LAYER_META, geodesic_km2
from pipeline.build.sites import DEFAULT_PROTECTED, GAP_MAX_SHARE, HIGHLY
from pipeline.v2 import common as V
from pipeline.v2.build._overlay import Cover, units_index

ISA_CONTRACTS = ("isa-nodules", "isa-sulfides", "isa-crusts")
IMPORTANT = tuple(lid for lid, m in LAYER_META.items() if m[1] == "important")

_W: dict = {}


def _layer_paths(work: Path, layer_ids) -> list[Path]:
    return [work / f"layer_{lid}.parquet" for lid in layer_ids if (work / f"layer_{lid}.parquet").exists()]


def _curated(curated_v2: Path, dataset_id: str) -> gpd.GeoDataFrame | None:
    p = curated_v2 / f"{dataset_id}.parquet"
    return gpd.read_parquet(p) if p.exists() else None


def _covers(work: Path, curated_v2: Path) -> dict[str, Cover]:
    isa = {d: _curated(curated_v2, d) for d in (*ISA_CONTRACTS, "isa-apei")}
    contracts = [g for d in ISA_CONTRACTS if isa[d] is not None for g in isa[d].geometry.values]
    return {
        "protected": Cover.from_files(_layer_paths(work, DEFAULT_PROTECTED)),
        "highly": Cover.from_files(_layer_paths(work, HIGHLY)),
        "important": Cover.from_files(_layer_paths(work, IMPORTANT)),
        "isa": Cover(contracts),
        "crusts": Cover(isa["isa-crusts"].geometry.values if isa["isa-crusts"] is not None else []),
        "apei": Cover(isa["isa-apei"].geometry.values if isa["isa-apei"] is not None else []),
    }


def _init(work: str, curated_v2: str, high_seas_wkb: list[bytes]) -> None:
    _W["c"] = _covers(Path(work), Path(curated_v2))
    _W["hs"] = Cover(shapely.from_wkb(high_seas_wkb))


def _seamount(wkb: bytes) -> tuple:
    g = shapely.from_wkb(wkb)
    c = _W["c"]
    return (geodesic_km2(g), c["protected"].km2(g), c["highly"].km2(g), c["important"].km2(g), c["isa"].km2(g),
            c["crusts"].km2(g), c["apei"].km2(g), _W["hs"].km2(g))


def _fishing_hours(geoms, workers: int) -> np.ndarray | None:
    """GFW apparent fishing hours per year inside each geometry, or None without GFW cells."""
    from pipeline.build import pressure as P
    cells_p = P.cells_path()
    if not cells_p.exists():
        print("no GFW pressure cells: fishing_hours left null (run pipeline.build.pressure)")
        return None
    cells = pd.read_parquet(cells_p)
    pairs = P.overlaps(geoms, cells.ix.to_numpy("int32"), cells.iy.to_numpy("int32"), workers)
    lat = (cells.iy.to_numpy(float)[pairs.cell] + 0.5) * P.CELL - 90
    km2 = pairs.area_deg2.to_numpy() * P.KM_PER_DEG ** 2 * np.cos(np.radians(lat))
    dens = (cells.fishing_hours / cells.sea_km2.where(cells.sea_km2 > 0)).fillna(0.0).to_numpy()
    hours = np.bincount(pairs.g.to_numpy(), weights=np.minimum(km2, cells.sea_km2.to_numpy()[pairs.cell]) * dens[pairs.cell],
                        minlength=len(geoms))
    return hours


def _unit_lookup(curated_v1: Path):
    u = pd.read_parquet(curated_v1 / "eez.parquet", columns=["unit_id", "territories", "sovereigns"])
    return {int(a): (list(t) if t is not None and len(t) else list(s)) for a, t, s in
            zip(u.unit_id, u.territories, u.sovereigns)}


def build_seamounts(curated_v1: Path, curated_v2: Path, work: Path, out: Path, workers: int) -> pd.DataFrame:
    sm = _curated(curated_v2, "seamounts")
    if sm is None:
        raise SystemExit("no curated seamounts: run python -m pipeline.v2 adapters seamounts")
    uid, ugeom, uhs, utree = units_index(curated_v1)
    hs_wkb = [shapely.to_wkb(g) for g, h in zip(ugeom, uhs) if h]
    geoms = sm.geometry.values
    with ProcessPoolExecutor(max_workers=workers, initializer=_init,
                             initargs=(str(work), str(curated_v2), hs_wkb)) as ex:
        res = np.array(list(ex.map(_seamount, [shapely.to_wkb(g) for g in geoms], chunksize=32)), dtype="float64")
    pairs = utree.query(geoms, predicate="intersects")
    units: list[list[int]] = [[] for _ in range(len(sm))]
    for s_i, u_i in zip(*pairs):
        units[s_i].append(int(uid[u_i]))
    terr = _unit_lookup(curated_v1)
    attrs = [json.loads(a) for a in sm["attrs"]]
    pt = shapely.point_on_surface(geoms)
    area = res[:, 0]
    fishing = _fishing_hours(geoms, workers)
    df = pd.DataFrame({
        "feature_id": sm.feature_id.astype(str), "lon": shapely.get_x(pt), "lat": shapely.get_y(pt),
        "area_km2": area, "height_m": [a.get("height_m") for a in attrs],
        "peak_depth_m": [a.get("peak_depth_m") for a in attrs],
        "protected_km2": np.minimum(res[:, 1], area),
        "protected_share": np.where(area > 0, np.minimum(res[:, 1], area) / np.maximum(area, 1e-12), np.nan),
        "highly_protected_km2": np.minimum(res[:, 2], area), "important_km2": np.minimum(res[:, 3], area),
        "isa_contract_km2": np.minimum(res[:, 4], area), "isa_crusts_km2": np.minimum(res[:, 5], area),
        "apei_km2": np.minimum(res[:, 6], area), "high_seas_km2": np.minimum(res[:, 7], area),
        "fishing_hours": fishing if fishing is not None else np.full(len(sm), np.nan),
        "unit_ids": [sorted(set(u)) for u in units],
        "iso3": [sorted({c for u in set(us) for c in terr.get(u, [])}) for us in units],
    })
    df["is_gap"] = df["protected_share"].fillna(0.0) < GAP_MAX_SHARE
    df.to_parquet(out / "seamount_stats.parquet", index=False)
    print(f"{len(df)} seamounts: {int(df.is_gap.sum())} gaps, {int((df.isa_contract_km2 > 0).sum())} touch ISA "
          f"contracts, {int((df.high_seas_km2 > 0.5 * df.area_km2).sum())} mostly on the high seas")
    return df


def build_vents(curated_v1: Path, curated_v2: Path, work: Path, out: Path) -> pd.DataFrame:
    v = _curated(curated_v2, "vents")
    if v is None:
        raise SystemExit("no curated vents: run python -m pipeline.v2 adapters vents")
    c = _covers(work, curated_v2)
    pts = v.geometry.values
    uid, ugeom, uhs, utree = units_index(curated_v1)
    # nearest unit for points just on land or outside the units (coastline generalisation)
    near = utree.query_nearest(pts, return_distance=False)
    unit_of = np.full(len(pts), -1, dtype="int64")
    unit_of[near[0]] = near[1]
    terr = _unit_lookup(curated_v1)
    isa_fid, isa_ds = [None] * len(pts), [None] * len(pts)
    for d in ISA_CONTRACTS:
        g = _curated(curated_v2, d)
        if g is None:
            continue
        pi, gi = shapely.STRtree(g.geometry.values).query(pts, predicate="intersects")
        for p_i, g_i in zip(pi, gi):
            if isa_fid[p_i] is None:
                isa_fid[p_i], isa_ds[p_i] = str(g.feature_id.iloc[g_i]), d
    attrs = [json.loads(a) for a in v["attrs"]]
    df = pd.DataFrame({
        "feature_id": v.feature_id.astype(str), "lon": shapely.get_x(pts), "lat": shapely.get_y(pts),
        "activity": [a.get("activity") for a in attrs],
        "unit_id": [int(uid[i]) if i >= 0 else None for i in unit_of],
        "is_high_seas": [bool(uhs[i]) if i >= 0 else None for i in unit_of],
        "iso3": [terr.get(int(uid[i]), []) if i >= 0 else [] for i in unit_of],
        "in_protected": c["protected"].contains_points(pts), "in_highly_protected": c["highly"].contains_points(pts),
        "in_important": c["important"].contains_points(pts), "in_isa_contract": [f is not None for f in isa_fid],
        "isa_feature_id": isa_fid, "isa_dataset_id": isa_ds, "in_apei": c["apei"].contains_points(pts),
    })
    df.to_parquet(out / "vent_stats.parquet", index=False)
    print(f"{len(df)} vent fields: {int(df.in_protected.sum())} in MPAs/OECMs, {int(df.in_isa_contract.sum())} in "
          f"ISA contract areas, {int(df.is_high_seas.fillna(False).sum())} on the high seas")
    return df


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--curated", type=Path, default=C.build_dir() / "curated")
    ap.add_argument("--work", type=Path, default=C.build_dir() / "faces-work")
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 2))
    ap.add_argument("--only", choices=["seamounts", "vents"])
    a = ap.parse_args()
    out = V.tables_dir()
    if a.only in (None, "seamounts"):
        build_seamounts(a.curated, V.curated_dir(), a.work, out, a.workers)
    if a.only in (None, "vents"):
        build_vents(a.curated, V.curated_dir(), a.work, out)


if __name__ == "__main__":
    main()

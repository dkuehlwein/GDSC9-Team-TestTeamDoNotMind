"""Per-site gap status for important-area datasets (EBSA, IMMA, KBA, ISRA).

For each important site: protected_km2 = geodesic area of (site ∩ union of the
default protected layers), protected_share = protected_km2 / area_km2, and
is_gap = protected_share < GAP_MAX_SHARE (0.1%): Tutorial 3 "no overlap", with a
tolerance so edge slivers (e.g. 0.00004%) do not count as protection.
Output: release/tables/sites.parquet (columns in docs/wiki/contracts.md).

MPAtlas protection level per site (added 2026-11-21, plan.md "Well protected sites"):
highly_protected_km2 = geodesic area of (site ∩ union of mpatlas.full + mpatlas.high) and
mpatlas_assessed_km2 = area of the site whose MPAtlas level is known: the whole site minus the
parts inside recorded protection (WDPA designated/OECM or an MPAtlas zone) whose level is
unknown, unresolved or missing (face model since 2026-12-15, same as pct_highly_protected;
before, a country proxy).
`--only-mpatlas` adds just these columns to an existing sites.parquet (no protected-share rerun).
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

# Same default as the indicators: designated MPAs + OECMs, not proposed.
DEFAULT_PROTECTED = ("wdpa.mpa.designated", "wdpa.oecm")

# Keep in sync with ocean_core/release.py GAP_MAX_SHARE.
GAP_MAX_SHARE = 0.001

_PROT: dict[str, object] = {}


def _init(paths: list[str]) -> None:
    geoms = np.concatenate([gpd.read_parquet(p).geometry.values for p in paths])
    _PROT["geoms"] = geoms
    _PROT["tree"] = shapely.STRtree(geoms)


def _one(wkb: bytes) -> tuple[float, float, bool]:
    site = shapely.from_wkb(wkb)
    area = geodesic_km2(site)
    idx = _PROT["tree"].query(site, predicate="intersects")
    if len(idx) == 0:
        return area, 0.0, True
    inter = _polys(shapely.intersection(shapely.union_all(_PROT["geoms"][idx]), site))
    prot = geodesic_km2(inter) if inter is not None else 0.0
    # "Touches but shares no area" still counts as a gap.
    return area, min(prot, area), prot <= 0.0


def build(curated: Path, release: Path, work: Path, workers: int) -> None:
    paths = [str(work / f"layer_{lid}.parquet") for lid in DEFAULT_PROTECTED if (work / f"layer_{lid}.parquet").exists()]
    if not paths:
        raise SystemExit(f"no protected layer files in {work}; run pipeline.build.faces first")
    important = [lid for lid, m in LAYER_META.items() if m[1] == "important"]
    frames = []
    for f in sorted(curated.glob("*.parquet")):
        if f.stem == "eez":
            continue
        df = gpd.read_parquet(f)
        if "layer_id" in df.columns:
            frames.append(df[df.layer_id.isin(important)])
    sites = gpd.GeoDataFrame(pd.concat(frames, ignore_index=True), crs="EPSG:4326")
    if "geometry_kind" in sites.columns:
        sites = sites[sites.geometry_kind != "point"]
    sites = sites.reset_index(drop=True)
    sites["geometry"] = shapely.make_valid(sites.geometry.values)

    with ProcessPoolExecutor(max_workers=workers, initializer=_init, initargs=(paths,)) as ex:
        res = list(ex.map(_one, [shapely.to_wkb(g) for g in sites.geometry.values], chunksize=4))

    # Exact place matching: which atomic units each site overlaps.
    units = gpd.read_parquet(curated / "eez.parquet", columns=["unit_id", "geometry"])
    utree = shapely.STRtree(units.geometry.values)
    pairs = utree.query(sites.geometry.values, predicate="intersects")
    unit_ids: list[list[int]] = [[] for _ in range(len(sites))]
    for s_i, u_i in zip(*pairs):
        unit_ids[s_i].append(int(units.unit_id.iloc[u_i]))

    area = np.array([r[0] for r in res])
    prot = np.array([r[1] for r in res])
    # Antimeridian-aware (minx > maxx when a site crosses it), so "zoom to site" frames it.
    b = [C.bbox_antimeridian(g) for g in sites.geometry.values]
    iso3 = sites["iso3"] if "iso3" in sites.columns else pd.Series([[]] * len(sites))
    out = pd.DataFrame(
        {
            "feature_id": sites.feature_id.astype(str),
            "dataset_id": sites.dataset_id.astype(str),
            "layer_id": sites.layer_id.astype(str),
            "name": sites["name"].astype(str),
            "iso3": [list(v) if isinstance(v, (list, np.ndarray)) else [] for v in iso3],
            "area_km2": area,
            "protected_km2": prot,
            "protected_share": np.where(area > 0, prot / np.maximum(area, 1e-12), np.nan),
            "is_gap": [bool(r[2] or (a > 0 and p / a < GAP_MAX_SHARE)) for r, a, p in zip(res, area, prot)],
            "bbox": [list(map(float, x)) for x in b],
            "unit_ids": [sorted(set(u)) for u in unit_ids],
        }
    )
    hp, assessed = mpatlas_levels(sites.geometry.values, unit_ids, curated, release, work, workers)
    out["highly_protected_km2"] = hp
    out["mpatlas_assessed_km2"] = np.minimum(assessed, area)
    (release / "tables").mkdir(parents=True, exist_ok=True)
    out.to_parquet(release / "tables" / "sites.parquet", index=False)
    print(f"{len(out)} sites, {int(out.is_gap.sum())} gaps, median protected share {out.protected_share.median():.3f}")
    write_unresolved(curated, release, units, utree)


def write_unresolved(curated: Path, release: Path, units, utree) -> None:
    """release/tables/mpatlas_unresolved.parquet: one row per MPAtlas record in mpatlas.unresolved
    (feature_id, name, protection_level, area_km2, unit_ids), so the server can count the source
    records behind an unresolved area in any scope without geometry (docs/wiki/contracts.md)."""
    p = curated / "mpatlas.parquet"
    cols = ["feature_id", "name", "protection_level", "layer_id", "geometry"]
    df = gpd.read_parquet(p, columns=cols) if p.exists() else None
    df = df[df.layer_id == "mpatlas.unresolved"].reset_index(drop=True) if df is not None else None
    if df is None or not len(df):
        df = gpd.GeoDataFrame({c: [] for c in cols[:-1]}, geometry=[], crs="EPSG:4326")
    geoms = shapely.make_valid(df.geometry.values)
    uids: list[list[int]] = [[] for _ in range(len(df))]
    if len(df):
        r_i, u_i = utree.query(geoms, predicate="intersects")
        for r, u in zip(r_i, u_i):
            inter = _polys(shapely.intersection(geoms[r], units.geometry.values[u]))
            if inter is not None and geodesic_km2(inter) > 0:
                uids[r].append(int(units.unit_id.iloc[u]))
    pd.DataFrame({"feature_id": df.feature_id.astype(str).tolist(), "name": df["name"].astype(str).tolist(),
                  "protection_level": df.protection_level.astype(str).tolist(),
                  "area_km2": [geodesic_km2(g) for g in geoms],
                  "unit_ids": [sorted(set(u)) for u in uids]}).to_parquet(
        release / "tables" / "mpatlas_unresolved.parquet", index=False)
    print(f"mpatlas_unresolved: {len(df)} records")


# -- MPAtlas protection level per site -------------------------------------------------------
# [Ours] 2026-12-15 (scientific remediation): the face-based model shared with
# ocean_core/indicators.py. Each spot of a site has a best MPAtlas level S (full/high) >
# R (mpatlas.unresolved: identical polygon, conflicting levels) > L (light/minimal/incompatible,
# mpatlas.other) > U (mpatlas.unassessed, no level) > N (no MPAtlas record), and lies inside or
# outside recorded protection (WDPA designated/OECM or any MPAtlas zone). The site's level is
# known (assessed) wherever it is resolved (S or L) or no protection is recorded at all; it is
# unknown only inside recorded protection whose level is U, R or N:
#   highly_protected_km2  = area(site ∩ S)
#   mpatlas_assessed_km2  = area(site) - area(site ∩ recorded) + area(site ∩ (S ∪ (L - R)))
HIGHLY = ("mpatlas.full", "mpatlas.high")
LOWER = ("mpatlas.other",)
UNRESOLVED = ("mpatlas.unresolved",)
MPATLAS_ALL = HIGHLY + LOWER + ("mpatlas.unassessed",) + UNRESOLVED
_HP: dict[str, object] = {}


def _cover(paths: list[str]):
    parts = [gpd.read_parquet(p).geometry.values for p in paths]
    geoms = np.concatenate(parts) if parts else np.array([], dtype=object)
    return geoms, (shapely.STRtree(geoms) if len(geoms) else None)


def _inside(name: str, g):
    geoms, tree = _HP[name]
    if tree is None:
        return None
    idx = tree.query(g, predicate="intersects")
    if len(idx) == 0:
        return None
    return _polys(shapely.intersection(shapely.union_all(geoms[idx]), g))


def _init_hp(groups: dict[str, list[str]]) -> None:
    for name, paths in groups.items():
        _HP[name] = _cover(paths)


def _km2(g) -> float:
    return geodesic_km2(g) if g is not None else 0.0


def _one_hp(wkb: bytes) -> tuple[float, float]:
    """(km2 of the site MPAtlas rates fully/highly protected, km2 of the site whose level is known)."""
    site = shapely.from_wkb(wkb)
    area = geodesic_km2(site)
    s = _inside("S", site)
    rec = _inside("REC", site)
    if rec is None:  # no recorded protection at all: nothing has an unknown level
        return _km2(s), area
    low = _inside("L", site)
    if low is not None:
        r = _inside("R", low)
        if r is not None:
            low = _polys(shapely.difference(low, r))
    resolved = s if low is None else (low if s is None else _polys(shapely.union(s, low)))
    assessed = area - _km2(rec) + _km2(resolved)
    return _km2(s), min(max(assessed, 0.0), area)


def mpatlas_levels(site_geoms, unit_ids: list[list[int]], curated: Path, release: Path, work: Path,
                   workers: int) -> tuple[np.ndarray, np.ndarray]:
    """Per site: (highly_protected_km2, mpatlas_assessed_km2) by the face model above.
    `unit_ids`, `curated` and `release` are kept for the call signature (the old country proxy)."""
    def paths(ids):
        return [str(work / f"layer_{lid}.parquet") for lid in ids if (work / f"layer_{lid}.parquet").exists()]
    groups = {"S": paths(HIGHLY), "L": paths(LOWER), "R": paths(UNRESOLVED),
              "REC": paths(DEFAULT_PROTECTED + MPATLAS_ALL)}
    jobs = [shapely.to_wkb(g) for g in site_geoms]
    with ProcessPoolExecutor(max_workers=workers, initializer=_init_hp, initargs=(groups,)) as ex:
        res = list(ex.map(_one_hp, jobs, chunksize=4))
    hp = np.array([r[0] for r in res], dtype="float64")
    assessed = np.array([r[1] for r in res], dtype="float64")
    print(f"MPAtlas: {int((assessed > 0).sum())}/{len(res)} sites with a known level somewhere, "
          f"{int((hp > 0).sum())} with some fully/highly protected area")
    return hp, assessed


def add_mpatlas_only(curated: Path, release: Path, work: Path, workers: int) -> None:
    """Add highly_protected_km2 / mpatlas_assessed_km2 to an existing sites.parquet, keeping
    every other column byte-for-byte (the protected shares, the tiles' join key)."""
    path = release / "tables" / "sites.parquet"
    out = pd.read_parquet(path)
    geoms: dict[str, object] = {}
    for f in sorted(curated.glob("*.parquet")):
        if f.stem == "eez":
            continue
        df = gpd.read_parquet(f, columns=["feature_id", "geometry"])
        want = df.feature_id.astype(str).isin(set(out.feature_id))
        for fid, g in zip(df.feature_id[want].astype(str), shapely.make_valid(df.geometry[want].values)):
            geoms.setdefault(fid, g)
    missing = [f for f in out.feature_id if f not in geoms]
    if missing:
        raise SystemExit(f"{len(missing)} sites have no curated geometry, e.g. {missing[:3]}")
    hp, assessed = mpatlas_levels([geoms[f] for f in out.feature_id],
                                  [list(map(int, u)) for u in out.unit_ids], curated, release, work, workers)
    out["highly_protected_km2"] = hp
    out["mpatlas_assessed_km2"] = np.minimum(assessed, out.area_km2.values)
    out.to_parquet(path, index=False)
    print(f"wrote {path}")


def main() -> None:
    scratch = (Path(os.environ["GDSC_BUILD_DIR"]) if os.environ.get("GDSC_BUILD_DIR") else Path(__file__).resolve().parents[2] / ".build-cache" / "gdsc-build")  # persistent, gitignored
    ap = argparse.ArgumentParser()
    ap.add_argument("--curated", type=Path, default=scratch / "curated")
    ap.add_argument("--release", type=Path, default=Path(__file__).resolve().parents[2] / "release")
    ap.add_argument("--work", type=Path, default=scratch / "faces-work")
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 2))
    ap.add_argument("--only-mpatlas", action="store_true",
                    help="only add the MPAtlas columns to the existing release/tables/sites.parquet")
    a = ap.parse_args()
    if a.only_mpatlas:
        add_mpatlas_only(a.curated, a.release, a.work, a.workers)
        return
    build(a.curated, a.release, a.work, a.workers)


if __name__ == "__main__":
    main()

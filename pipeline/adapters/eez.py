"""Marine Regions EEZ x IHO intersect v5 -> dataset `eez`: the 572 atomic units.

One row per piece. `unit_id` = source `MRGID` (stable, unique). The 26 pieces with no
EEZ are the high seas ("High Seas of <IHO sea>"), `is_high_seas = True`.

Extra top-level columns (the unit fields of contracts.md `units.parquet`, needed by
pipeline/build): unit_id, eez_mrgid, eez_name, iho_sea, iho_mrgid, sovereigns,
territories, un_region, un_subregion, un_intermediate_region, is_high_seas, area_km2.
`iso3` = sovereigns. `layer_id` is not written: units are the denominator, not a layer.

UN M49 regions come from `pipeline/data/m49.csv` (tracked; source: github.com/lukes/
ISO-3166-Countries-with-Regional-Codes `all/all.csv`) (alpha-3, region, sub-region,
intermediate-region), keyed by ISO_TER1 and falling back to ISO_SOV1.
"""
from __future__ import annotations

import os
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import pyogrio
import shapely

from . import common as C

SOURCE_ID = "eez"
DATASET_ID = "eez"
SHP = "EEZ/Intersect_EEZ_IHO_v5_20241010.shp"
# Codes the UN M49 table does not list. Taiwan: geographic placement commonly used for
# statistics (UN M49 lists it under China).
M49_FALLBACK = {"TWN": ("Asia", "Eastern Asia", None)}
UNIT_COLUMNS = ["unit_id", "eez_mrgid", "eez_name", "iho_sea", "iho_mrgid", "sovereigns", "territories",
                "un_region", "un_subregion", "un_intermediate_region", "is_high_seas", "area_km2"]

DATASETS = {
    DATASET_ID: {
        "title": "Maritime Boundaries: intersect of EEZs and IHO sea areas (atomic units)",
        "description": "The sea boundaries the map is built on: each country's Exclusive Economic Zone cut by the IHO sea areas, so every piece belongs to one country (or the high seas) and one named sea.",
        "category": "reference",
        "layers": [],
        "caveats": ["eez_no_legal_value", "eez_overlapping_claims", "eez_joint_regimes",
                    "high_seas_units"],
    }
}
COMMON_META = {
    "source_id": SOURCE_ID,
    "source_url": "https://www.marineregions.org/downloads.php",
    "licence": "CC-BY 4.0 (Flanders Marine Institute); please link to marineregions.org rather than "
               "re-hosting downloads",
    "version": "v5 (2024-10-10)",
    "release_date": "2024-10-10",
    "citation": "Flanders Marine Institute (2024). The intersect of the Exclusive Economic Zones and "
                "IHO sea areas, version 5. https://doi.org/10.14284/699",
}


def m49_path() -> Path:
    return Path(os.environ.get("GDSC_M49_CSV", Path(__file__).resolve().parents[1] / "data" / "m49.csv"))


def load_m49(path: Path | None = None) -> pd.DataFrame | None:
    p = path or m49_path()
    if not p.exists():
        # Without it every UN region (Latin America, Africa, ...) silently disappears.
        raise FileNotFoundError(f"UN M49 table missing: {p}")
    df = pd.read_csv(p, dtype=str, keep_default_na=False)
    return df.set_index("alpha-3")[["region", "sub-region", "intermediate-region"]]


def read_raw(raw_root=None, max_features: int | None = None) -> gpd.GeoDataFrame:
    kw = {"max_features": max_features} if max_features else {}
    return pyogrio.read_dataframe(str((raw_root or C.raw_dir()) / SHP), use_arrow=True, **kw)


def _codes(rec: dict, prefix: str, q: C.Quality, fid: str) -> list[str]:
    out: list[str] = []
    for k in (f"{prefix}1", f"{prefix}2", f"{prefix}3"):
        v = rec.get(k)
        if C.is_blank(v):
            continue
        valid, special, unknown = C.parse_iso3_list(v)
        if unknown:
            q.add("referential_consistency", "invalid_iso3", "flagged", [fid], DATASET_ID, f"{k}={v}")
        out.extend(x for x in valid if x not in out)
    return out


def _int_or_none(v):
    return None if C.is_blank(v) or int(v) == 0 else int(v)


def designation_of(eez, mar_region) -> str:
    """Kind of a Marine Regions EEZ x IHO piece from its EEZ and MarRegion fields."""
    if C.is_blank(eez):
        return "High seas"
    if str(mar_region or "").startswith("Overlapping claim"):
        return "Overlapping claim"
    if str(eez).lower().startswith("joint regime"):
        return "Joint regime"
    return "EEZ"


# Which piece keeps water that two source pieces both cover (lower rank wins). Marine Regions
# draws each joint regime area ON TOP of the national EEZs it is shared from (227,946 km2 of
# double cover in v5, e.g. Senegal / Guinea-Bissau), and a few claim pieces overlap an EEZ
# (Egypt / Libya over the Greek EEZ, 563 km2). The shared or contested water belongs to the
# piece that says so, so it is counted once: a joint regime counts for every sovereign that
# shares it (caveat joint_zones_included), a claim follows ADR 0016. Ties: lower MRGID keeps.
PARTITION_RANK = {"Joint regime": 0, "Overlapping claim": 1, "EEZ": 2, "High seas": 3}
MIN_OVERLAP_KM2 = 0.01


def _polygonal(g):
    if g is None or g.is_empty:
        return None
    if g.geom_type in ("Polygon", "MultiPolygon"):
        return g
    parts = [p for p in shapely.get_parts(g) if p.geom_type in ("Polygon", "MultiPolygon")]
    return shapely.union_all(parts) if parts else None


def partition(geoms, designations, ids) -> tuple[np.ndarray, list[tuple[int, int]]]:
    """Make the pieces a partition: from each piece remove every overlapping piece that
    ranks before it (PARTITION_RANK, then id). Returns the new geometries (same order) and
    the (loser id, winner id) pairs that were cut. Pieces without an overlap are returned
    unchanged (same object), so their area and every derived number stay identical."""
    geoms = np.asarray(geoms, dtype=object)
    orig = geoms.copy()
    bad = ~shapely.is_valid(geoms)
    if bad.any():  # raw source pieces (tiles): compute on valid copies, return the rest unchanged
        geoms = geoms.copy()
        geoms[bad] = [_polygonal(shapely.make_valid(g)) for g in geoms[bad]]
    key = [(PARTITION_RANK.get(d, 9), int(i)) for d, i in zip(designations, ids)]
    tree = shapely.STRtree(geoms)
    left, right = tree.query(geoms, predicate="intersects")
    out = orig.copy()
    cuts: list[tuple[int, int]] = []
    winners: dict[int, list[int]] = {}
    for a, b in zip(left, right):
        # interiors share an area (not just a border); also catches one piece inside another
        if key[b] < key[a] and shapely.relate_pattern(geoms[a], geoms[b], "2********"):
            # Neighbours whose borders are noded slightly apart share hairline slivers of
            # ~0 km2; cutting them would rewrite a whole unit for nothing.
            if C.geodesic_area_km2(_polygonal(shapely.intersection(geoms[a], geoms[b]))) >= MIN_OVERLAP_KM2:
                winners.setdefault(int(a), []).append(int(b))
    for a, bs in winners.items():
        cut = _polygonal(shapely.difference(geoms[a], shapely.union_all(geoms[bs])))
        if cut is None:
            continue
        out[a] = cut
        cuts.extend((int(ids[a]), int(ids[b])) for b in bs)
    return out, cuts


def curate(raw: pd.DataFrame, q: C.Quality, m49: pd.DataFrame | None):
    rows, quarantine = [], []
    for i, rec in enumerate(raw.to_dict("records")):
        mrgid = rec.get("MRGID")
        if C.is_blank(mrgid):
            fid = f"unit:row{i}"
            q.add("completeness", "missing_mrgid", "quarantined", [fid], DATASET_ID)
            quarantine.append(dict(rec, feature_id=fid, dataset_id=DATASET_ID,
                                   quarantine_reason="completeness:missing_mrgid"))
            continue
        uid = int(mrgid)
        fid = f"unit:{uid}"
        high_seas = C.is_blank(rec.get("EEZ"))
        sov = _codes(rec, "ISO_SOV", q, fid)
        ter = _codes(rec, "ISO_TER", q, fid)
        if not high_seas and not sov:
            q.add("completeness", "missing_sovereign_iso3", "flagged", [fid], DATASET_ID)
        ter_names = [rec[k] for k in ("TERRITORY1", "TERRITORY2", "TERRITORY3") if not C.is_blank(rec.get(k))]
        if not high_seas and not ter:
            # e.g. Alaska, Azores, Canary Islands, overlapping claims (Kuril Islands): the
            # territory has a name but no ISO3 of its own -> it belongs to the sovereign(s)
            ter = list(sov)
            q.add("referential_consistency", "territory_iso3_missing", "fixed", [fid], DATASET_ID,
                  f"{'; '.join(ter_names) or '?'} -> sovereigns {','.join(sov)}")
        key = (rec.get("ISO_TER1") if not C.is_blank(rec.get("ISO_TER1")) else rec.get("ISO_SOV1"))
        un = (None, None, None)
        if m49 is not None and not C.is_blank(key):
            if key in M49_FALLBACK:
                un = M49_FALLBACK[key]
                q.add("referential_consistency", "iso3_not_in_m49", "fixed", [fid], DATASET_ID,
                      f"{key} -> {un[0]} / {un[1]} (fallback)")
            elif key in m49.index:
                r = m49.loc[key]
                un = tuple(x or None for x in (r["region"], r["sub-region"], r["intermediate-region"]))
            else:
                q.add("referential_consistency", "iso3_not_in_m49", "flagged", [fid], DATASET_ID, key)
        designation = designation_of(rec.get("EEZ"), rec.get("MarRegion"))
        attrs = {k: rec.get(k) for k in ("MarRegion", "SOVEREIGN1", "SOVEREIGN2", "SOVEREIGN3",
                                          "TERRITORY1", "TERRITORY2", "TERRITORY3", "AREA_KM2",
                                          "MRGID_comb", "Latitude", "Longitude")}
        rows.append({
            "feature_id": fid, "dataset_id": DATASET_ID, "source_id": str(uid),
            "name": rec.get("MarRegion"), "category": "reference", "status": None,
            "designation": designation, "iso3": sov, "protection_level": None, "valid_from": None,
            "layer_id": None, "geometry_kind": "polygon", "attrs": C.attrs_json(attrs),
            "unit_id": uid, "eez_mrgid": _int_or_none(rec.get("EEZ_MRGID")),
            "eez_name": None if high_seas else rec.get("EEZ"), "iho_sea": rec.get("IHO_Sea"),
            "iho_mrgid": _int_or_none(rec.get("IHO_MRGID")), "sovereigns": sov, "territories": ter,
            "un_region": un[0], "un_subregion": un[1], "un_intermediate_region": un[2],
            "is_high_seas": bool(high_seas), "_source_area": rec.get("AREA_KM2"),
            "geometry": rec.get("geometry"),
        })
    gdf = gpd.GeoDataFrame(pd.DataFrame(rows), geometry="geometry", crs="EPSG:4326")
    gdf, q1 = C.clean_geometries(gdf, q)
    gdf, q2 = C.dedupe(gdf, q, ["source_id"])
    gdf["area_km2"] = np.array([C.geodesic_area_km2(g) for g in gdf.geometry.values], dtype="float64")
    nan = ~np.isfinite(gdf["area_km2"].to_numpy())
    if nan.any():
        q.add("outliers", "area_not_computable", "flagged", gdf.loc[nan, "feature_id"], DATASET_ID)
    rel = (gdf["area_km2"] - gdf["_source_area"]) / gdf["_source_area"].where(gdf["_source_area"] > 0)
    off = rel.abs() > 0.05
    if off.any():
        q.add("outliers", "area_differs_from_source", "flagged", gdf.loc[off, "feature_id"], DATASET_ID,
              [f"geodesic {a:,.0f} vs AREA_KM2 {s:,.0f}" for a, s in
               zip(gdf.loc[off, "area_km2"], gdf.loc[off, "_source_area"])])
    gdf = gdf.drop(columns="_source_area")
    # Units are the denominator: no water may be in two of them (partition()).
    before = gdf["area_km2"].to_numpy().copy()
    new, cuts = partition(gdf.geometry.values, gdf["designation"].values, gdf["unit_id"].values)
    changed = np.array([n is not o for n, o in zip(new, gdf.geometry.values)])
    if changed.any():
        gdf = gdf.set_geometry(gpd.GeoSeries(new, index=gdf.index, crs=gdf.crs))
        gdf.loc[changed, "area_km2"] = [C.geodesic_area_km2(g) for g in gdf.geometry.values[changed]]
        removed = before[changed] - gdf.loc[changed, "area_km2"].to_numpy()
        by_loser: dict[int, list[int]] = {}
        for lo, w in cuts:
            by_loser.setdefault(lo, []).append(w)
        q.add("uniqueness", "unit_overlap_removed", "fixed", gdf.loc[changed, "feature_id"], DATASET_ID,
              [f"-{r:,.1f} km2 covered by unit {','.join(map(str, by_loser.get(int(u), [])))}"
               for u, r in zip(gdf.loc[changed, "unit_id"], removed)])
        q.note(DATASET_ID, f"{int(changed.sum())} pieces cut where a joint regime or claim piece covers them: "
               f"{removed.sum():,.0f} km2 now counted once")
    gdf["unit_id"] = gdf["unit_id"].astype("int32")
    for c in ("eez_mrgid", "iho_mrgid"):
        gdf[c] = gdf[c].astype("Int64")
    parts = [x for x in (pd.DataFrame(quarantine), q1, q2) if len(x)]
    return gdf, (pd.concat(parts) if parts else pd.DataFrame())


def run(raw_root=None) -> dict:
    raw = read_raw(raw_root)
    q = C.Quality()
    m49 = load_m49()
    if m49 is None:
        q.note(DATASET_ID, f"M49 table not found at {m49_path()}: un_region/un_subregion are null")
    hs = raw["EEZ"].isna()
    q.note(DATASET_ID, f"{len(raw)} pieces, {raw['EEZ'].nunique()} EEZs, {raw['IHO_Sea'].nunique()} IHO seas, "
           f"{int(hs.sum())} high-seas pieces ({raw.loc[hs, 'AREA_KM2'].sum():,.0f} of "
           f"{raw['AREA_KM2'].sum():,.0f} km2 by AREA_KM2)")
    q.note(DATASET_ID, f"{int(raw['ISO_SOV2'].notna().sum())} pieces with a second sovereign (joint regimes and "
           f"overlapping claims), {int((raw['ISO_TER1'].notna() & (raw['ISO_TER1'] != raw['ISO_SOV1'])).sum())} "
           "with a territory ISO3 different from the sovereign")
    gdf, qd = curate(raw, q, m49)
    res = C.write_dataset(DATASET_ID, gdf, qd, q, len(raw), extra_columns=UNIT_COLUMNS,
                          drop_columns=("layer_id",))
    sc = {"eez_units": {"record_count": len(raw), "high_seas_count": int(hs.sum()),
                        "eez_count": int(raw["EEZ"].nunique()), "iho_sea_count": int(raw["IHO_Sea"].nunique()),
                        "total_area_km2_geodesic": float(np.round(gdf["area_km2"].sum(), 1))}}
    return {"results": [res], "source_counts": sc, "datasets": DATASETS, "meta": COMMON_META}

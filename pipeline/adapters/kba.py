"""Key Biodiversity Areas (World Database of KBAs, March 2026) -> dataset `kba`, marine part only.

Input: `KBA_Data/KBA_Data/KBAsGlobal_2026_March_01_{POL,PNT}.shp` (released to the challenge
2026-11-21), EPSG:4326. 16,222 polygons + 287 points, all KBAs worldwide (terrestrial,
freshwater and marine), no marine flag. Fields: `SitRecID` (unique across both files),
`IntName`/`NatName`, `ISO3` ("MOZ; MWI" for shared sites), `Region`, `SitAreaKM2` /
`RepAreaKM2`, `KbaStatus`, `KbaClass` (Global / Regional / Global/Regional TBD),
`IbaStatus`, `AzeStatus`, `LegacyKba`, `LastUpdate` (year of last assessment).
`feature_id` = `kba:<SitRecID>`.

Marine scope ([Ours] 2026-11-21, docs/wiki/plan.md "KBA marine scope"): each site is clipped
to the sea (the EEZ x IHO units, so EEZs plus high seas) and kept if its part at sea is at
least MIN_SEA_KM2 and at least MIN_SEA_SHARE of the site. The kept geometry is the part at
sea, so maps, faces and per-site gap status all use the marine part only. The threshold
drops coastline-mismatch slivers of inland sites (e.g. 258 km2 "at sea" for a mountain
range that only touches the coast), while keeping >99.8% of all KBA area at sea.
Sites outside the scope are not defects: they are counted in the quality report notes
and listed in $GDSC_BUILD_DIR/out_of_scope/kba.parquet, not quarantined.
Points with a reported area are buffered to a circle of that area (the WDPA method), then
clipped like polygons; points without an area are kept as points if they lie at sea.
Licence: KBA terms of use (non-commercial; no redistribution of the raw data), so raw
features are not redistributed.
"""
from __future__ import annotations

import json

import geopandas as gpd
import numpy as np
import pandas as pd
import pyogrio
import shapely

from . import common as C

SOURCE_ID = "kba"
DATASET_ID = "kba"
DIR = "KBA_Data/KBA_Data"
POL = "KBAsGlobal_2026_March_01_POL.shp"
PNT = "KBAsGlobal_2026_March_01_PNT.shp"

MIN_SEA_KM2 = 1.0
MIN_SEA_SHARE = 0.05

DATASETS = {
    DATASET_ID: {
        "title": "Key Biodiversity Areas (KBAs, marine part)",
        "description": "KBAs (Key Biodiversity Areas): sites that contribute significantly to the global persistence of biodiversity, on land, in fresh water and at sea. Only the part of each KBA at sea is used here. Not a protection status.",
        "category": "important",
        "layers": ["kba"],
        "caveats": ["kba_land_clip", "kba_not_protected_status", "kba_legacy_class",
                    "licence_restricted_raw", "important_areas_partial"],
    }
}
COMMON_META = {
    "source_id": SOURCE_ID,
    "source_url": "https://www.keybiodiversityareas.org/",
    "licence": "World Database of KBAs Terms and Conditions of Use (non-commercial; no redistribution "
               "of the raw data; derived works allowed with citation)",
    "version": "2026-03",
    "release_date": "2026-11-21",
    "citation": "BirdLife International (2026). World Database of Key Biodiversity Areas. Developed by the "
                "KBA Partnership. March 2026 version. Available at www.keybiodiversityareas.org. "
                "[Accessed 21/11/2026].",
}


def read_raw(raw_root=None) -> gpd.GeoDataFrame:
    base = (raw_root or C.raw_dir()) / DIR
    frames = []
    for f, kind in ((POL, "polygon"), (PNT, "point")):
        df = pyogrio.read_dataframe(base / f)
        if df.crs is not None and df.crs.to_epsg() != 4326:
            df = df.to_crs("EPSG:4326")
        frames.append(df.assign(_file=f, _kind=kind))
    return gpd.GeoDataFrame(pd.concat(frames, ignore_index=True), geometry="geometry", crs="EPSG:4326")


def _attrs(rec: dict) -> dict:
    return {"SitRecID": rec.get("SitRecID"), "NatName": rec.get("NatName"), "Country": rec.get("Country"),
            "Region": rec.get("Region"), "KbaStatus": rec.get("KbaStatus"), "KbaClass": rec.get("KbaClass"),
            "IbaStatus": rec.get("IbaStatus"), "AzeStatus": rec.get("AzeStatus"),
            "LegacyKba": rec.get("LegacyKba"), "LastUpdate": rec.get("LastUpdate"),
            "Source": rec.get("Source"), "source_file": rec.get("_file"),
            "source_area_km2": rec.get("SitAreaKM2") if rec.get("_kind") == "polygon" else rec.get("RepAreaKM2")}


def curate(raw: pd.DataFrame, q: C.Quality):
    rows, quarantine = [], []
    case_normalised = 0
    for i, rec in enumerate(raw.to_dict("records")):
        sid = rec.get("SitRecID")
        if C.is_blank(sid):
            fid = f"kba:row{i}"
            q.add("completeness", "missing_site_id", "quarantined", [fid], DATASET_ID)
            quarantine.append(dict(rec, feature_id=fid, dataset_id=DATASET_ID,
                                   quarantine_reason="completeness:missing_site_id"))
            continue
        sid = str(int(sid))
        fid = f"kba:{sid}"
        name = rec.get("IntName")
        if C.is_blank(name):
            name = rec.get("NatName")
        if C.is_blank(name):
            name = f"KBA {sid}"
            q.add("completeness", "missing_name", "fixed", [fid], DATASET_ID, "filled with a placeholder name")
        status = rec.get("KbaStatus")
        if C.is_blank(status) or str(status).strip().lower() != "confirmed":
            # Only confirmed KBAs are important areas; proposed or delisted sites are not.
            q.add("referential_consistency", "not_confirmed_kba", "quarantined", [fid], DATASET_ID, str(status))
            quarantine.append(dict(rec, feature_id=fid, dataset_id=DATASET_ID,
                                   quarantine_reason="referential_consistency:not_confirmed_kba"))
            continue
        if str(status).strip() != "Confirmed":
            # Spelling only ("confirmed"): a normalisation, not a defect, so it is reported in the
            # notes and not counted as "fixed" (2026-11-22; it used to inflate the fixed count).
            case_normalised += 1
        if str(rec.get("ISO3")).strip() == "---":
            # The source's code for high-seas sites (Region "High Seas"), not a defect.
            iso3, special, unknown = [], ["ABNJ"], []
        else:
            iso3, special, unknown = C.parse_iso3_list(rec.get("ISO3"))
        attrs = _attrs(rec)
        if unknown:
            attrs["iso3_unknown"] = unknown
            q.add("referential_consistency", "invalid_iso3", "flagged", [fid], DATASET_ID, ",".join(unknown))
        if special:
            attrs["jurisdiction"] = special[0]
        geom, kind = rec.get("geometry"), rec["_kind"]
        if kind == "point":
            area = rec.get("RepAreaKM2")
            if geom is not None and not C.is_blank(area) and float(area) > 0:
                geom = C.geodesic_circle(geom.x, geom.y, float(area))
                kind = "polygon"
                attrs["geometry_source"] = "point_buffer"
        rows.append({
            "feature_id": fid, "dataset_id": DATASET_ID, "source_id": sid, "name": str(name).strip(),
            "category": "important", "status": "described", "designation": "KBA",
            "iso3": iso3, "protection_level": None, "valid_from": None, "layer_id": "kba",
            "geometry_kind": kind, "attrs": C.attrs_json(attrs), "geometry": geom,
        })
    if case_normalised:
        q.note(DATASET_ID, f"KbaStatus normalised: {case_normalised} confirmed sites spell it in lower case "
                           "('confirmed'); read as 'Confirmed'. A spelling normalisation, not a defect "
                           "(not counted as fixed).")
    gdf = gpd.GeoDataFrame(pd.DataFrame(rows), geometry="geometry", crs="EPSG:4326")
    gdf, q1 = C.clean_geometries(gdf, q)
    gdf, q2 = C.dedupe(gdf, q, ["dataset_id"])
    parts = [x for x in (pd.DataFrame(quarantine), q1, q2) if len(x)]
    return gdf, (pd.concat(parts) if parts else pd.DataFrame())


def marine_scope(gdf: gpd.GeoDataFrame, workers: int | None = None, min_km2: float = MIN_SEA_KM2,
                 min_share: float = MIN_SEA_SHARE) -> tuple[gpd.GeoDataFrame, pd.DataFrame]:
    """Keep the marine part of each site (see module docstring). Returns (marine sites with
    clipped geometry and attrs.site_area_km2 / marine_km2 / marine_share, out-of-scope rows)."""
    gdf = gdf.reset_index(drop=True).copy()
    poly = (gdf["geometry_kind"] != "point").to_numpy()
    keep = np.zeros(len(gdf), dtype=bool)
    new_geom = list(gdf.geometry.values)
    new_attrs = list(gdf["attrs"])
    why = [None] * len(gdf)
    sea_km2 = np.zeros(len(gdf))
    share = np.zeros(len(gdf))
    pidx = np.flatnonzero(poly)
    for j, (sea, total, s) in zip(pidx, C.sea_parts(gdf.geometry.values[pidx], workers)):
        sea_km2[j], share[j] = s, (s / total if total > 0 else 0.0)
        if sea is not None and s >= min_km2 and share[j] >= min_share:
            keep[j] = True
            new_geom[j] = sea
            a = json.loads(new_attrs[j])
            a.update(site_area_km2=round(total, 4), marine_km2=round(s, 4), marine_share=round(min(share[j], 1.0), 4))
            new_attrs[j] = C.attrs_json(a)
        else:
            why[j] = "no_sea_part" if s <= 0 else (f"sea_part_below_{min_km2:g}_km2" if s < min_km2
                                                    else f"sea_share_below_{min_share:.0%}".replace("%", "pct"))
    units = C.load_units_index()
    for j in np.flatnonzero(~poly):
        at_sea = units is not None and len(units[3].query(gdf.geometry.values[j], predicate="intersects")) > 0
        keep[j] = at_sea
        why[j] = None if at_sea else "point_on_land"
    gdf["geometry"] = new_geom
    gdf["attrs"] = new_attrs
    out = pd.DataFrame({"feature_id": gdf["feature_id"], "name": gdf["name"], "iso3": gdf["iso3"],
                        "geometry_kind": gdf["geometry_kind"], "sea_km2": sea_km2, "sea_share": share,
                        "reason": why})[~keep]
    marine = gpd.GeoDataFrame(gdf[keep], geometry="geometry", crs="EPSG:4326")
    marine["geometry"] = [shapely.MultiPolygon([g]) if g.geom_type == "Polygon" else g for g in marine.geometry.values]
    return marine, out


def run(raw_root=None) -> dict:
    raw = read_raw(raw_root)
    q = C.Quality()
    n_pol, n_pnt = int((raw._kind == "polygon").sum()), int((raw._kind == "point").sum())
    q.note(DATASET_ID, f"{POL}: {n_pol} polygons; {PNT}: {n_pnt} points")
    gdf, qd = curate(raw, q)
    marine, out = marine_scope(gdf)
    reasons = out["reason"].value_counts().to_dict()
    q.note(DATASET_ID, f"marine scope: {len(marine)} of {len(gdf)} valid sites kept (part at sea >= "
                       f"{MIN_SEA_KM2:g} km2 and >= {MIN_SEA_SHARE:.0%} of the site, clipped to the sea); "
                       f"{len(out)} outside the scope, not defects: {reasons}")
    odir = C.build_dir() / "out_of_scope"
    odir.mkdir(parents=True, exist_ok=True)
    out.to_parquet(odir / f"{DATASET_ID}.parquet", index=False)
    res = C.write_dataset(DATASET_ID, marine, qd, q, len(raw))
    files = {POL: n_pol, PNT: n_pnt}
    return {"results": [res],
            "source_counts": {"kba": {"record_count": len(raw), "files": files,
                                      "marine_kept": len(marine), "out_of_scope": len(out),
                                      "out_of_scope_by_reason": reasons}},
            "datasets": DATASETS, "meta": COMMON_META}

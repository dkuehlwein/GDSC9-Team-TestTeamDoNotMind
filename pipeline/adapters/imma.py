"""IUCN IMMAs (Important Marine Mammal Areas) -> dataset `imma`.

Input: `IMMA layer for distribution - non-commercial/iucn-imma.gpkg` (released 2026-11-14),
one layer, Polygon Z in EPSG:4326, fields `Ident Code` (unique), `Status`, `Title`,
`Criteria`, `Qualifying Sp`, `Region`, `Jurisdiction Code` (ISO3 list, `ABNJ` = high seas).
`feature_id` = `imma:<Ident Code>`. Z is dropped. Countries come from the unit overlay in
pipeline/build, like EBSA; the source ISO3 list is kept in `iso3` for reference.
Licence: non-commercial terms of use, so raw features are not redistributed.
"""
from __future__ import annotations

import geopandas as gpd
import pandas as pd
import pyogrio
import shapely

from . import common as C

SOURCE_ID = "imma"
DATASET_ID = "imma"
DIR = "IMMA layer for distribution - non-commercial"
FILE = "iucn-imma.gpkg"

DATASETS = {
    DATASET_ID: {
        "title": "Important Marine Mammal Areas (IUCN IMMAs)",
        "description": "IMMAs (Important Marine Mammal Areas): habitats that matter for whales, dolphins, seals and other marine mammals, identified by the IUCN Marine Mammal Protected Areas Task Force. Not a protection status.",
        "category": "important",
        "layers": ["imma"],
        "caveats": ["imma_high_seas", "imma_not_protected_status", "licence_restricted_raw",
                    "important_areas_partial"],
    }
}
COMMON_META = {
    "source_id": SOURCE_ID,
    "source_url": "https://www.marinemammalhabitat.org/imma-eatlas/",
    "licence": "IUCN-IMMA Terms and Conditions of Use (non-commercial; no redistribution of the raw layer)",
    "version": "2025",
    "release_date": "2026-11-14",
    "citation": "IUCN MMPATF (2025) Global Dataset of Important Marine Mammal Areas (IUCN IMMA). "
                "Accessible via the IMMA e-Atlas https://marinemammalhabitat.org/imma-eatlas/",
}


def read_raw(raw_root=None) -> gpd.GeoDataFrame:
    df = pyogrio.read_dataframe((raw_root or C.raw_dir()) / DIR / FILE)
    if df.crs is not None and df.crs.to_epsg() != 4326:
        df = df.to_crs("EPSG:4326")
    return df


def _iso3(codes) -> list[str]:
    if C.is_blank(codes):
        return []
    return sorted({c.strip().upper() for c in str(codes).split(",")
                   if len(c.strip()) == 3 and c.strip().upper() != "ABNJ"})


def curate(raw: pd.DataFrame, q: C.Quality):
    rows, quarantine = [], []
    for i, rec in enumerate(raw.to_dict("records")):
        code = rec.get("Ident Code")
        if C.is_blank(code):
            fid = f"imma:row{i}"
            q.add("completeness", "missing_ident_code", "quarantined", [fid], DATASET_ID)
            quarantine.append(dict(rec, feature_id=fid, dataset_id=DATASET_ID,
                                   quarantine_reason="completeness:missing_ident_code"))
            continue
        code = str(code).strip()
        fid = f"imma:{code}"
        name = rec.get("Title")
        if C.is_blank(name):
            name = f"IMMA {code}"
            q.add("completeness", "missing_name", "fixed", [fid], DATASET_ID, "filled with a placeholder name")
        status = rec.get("Status")
        if C.is_blank(status) or str(status).strip() != "IMMA":
            # Only classified IMMAs count; candidate areas (cIMMA, AoI) are not important areas yet.
            q.add("validity", "not_classified_imma", "quarantined", [fid], DATASET_ID, str(status))
            quarantine.append(dict(rec, feature_id=fid, dataset_id=DATASET_ID,
                                   quarantine_reason="validity:not_classified_imma"))
            continue
        geom = rec.get("geometry")
        if geom is not None and shapely.has_z(geom):
            geom = shapely.force_2d(geom)
        attrs = {"Ident Code": code, "Criteria": rec.get("Criteria"), "Criteria cat": rec.get("Criteria cat"),
                 "Qualifying Sp": rec.get("Qualifying Sp"), "Region": rec.get("Region"),
                 "Jurisdiction": rec.get("Jurisdiction"), "Details": rec.get("Details"),
                 "year_classified": rec.get("year_classified")}
        rows.append({
            "feature_id": fid, "dataset_id": DATASET_ID, "source_id": code, "name": str(name).strip(),
            "category": "important", "status": "described", "designation": "IMMA",
            "iso3": _iso3(rec.get("Jurisdiction Code")), "protection_level": None,
            "valid_from": None, "layer_id": "imma", "geometry_kind": "polygon",
            "attrs": C.attrs_json(attrs), "geometry": geom,
        })
    gdf = gpd.GeoDataFrame(pd.DataFrame(rows), geometry="geometry", crs="EPSG:4326")
    gdf, q1 = C.clean_geometries(gdf, q)
    gdf, q2 = C.dedupe(gdf, q, ["dataset_id"])
    parts = [x for x in (pd.DataFrame(quarantine), q1, q2) if len(x)]
    return gdf, (pd.concat(parts) if parts else pd.DataFrame())


def run(raw_root=None) -> dict:
    raw = read_raw(raw_root)
    q = C.Quality()
    q.note(DATASET_ID, f"{FILE}: {len(raw)} features")
    gdf, qd = curate(raw, q)
    res = C.write_dataset(DATASET_ID, gdf, qd, q, len(raw))
    return {"results": [res], "source_counts": {"imma": {"record_count": len(raw), "files": {FILE: len(raw)}}},
            "datasets": DATASETS, "meta": COMMON_META}

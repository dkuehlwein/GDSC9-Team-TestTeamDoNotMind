"""CBD EBSAs (Ecologically or Biologically Significant Marine Areas) -> dataset `ebsa`.

Input: `EBSA_Workshop/*.zip`, one shapefile per CBD regional workshop, fields NAME,
Workshop, EBSA_ID (number within the workshop), GLOBAL_ID (e.g. "WC_13", unique).
`feature_id` = `ebsa:<GLOBAL_ID>`. The source has no country codes, so `iso3` is empty
here; the unit overlay in pipeline/build gives each site its EEZs.
"""
from __future__ import annotations

import zipfile

import geopandas as gpd
import pandas as pd
import pyogrio

from . import common as C

SOURCE_ID = "ebsa"
DATASET_ID = "ebsa"
ZIP_DIR = "EBSA_Workshop"

DATASETS = {
    DATASET_ID: {
        "title": "Ecologically or Biologically Significant Marine Areas (CBD EBSAs)",
        "description": "EBSAs (Ecologically or Biologically Significant Marine Areas): areas that expert workshops of the Convention on Biological Diversity described as especially important for ocean life, for example for feeding, breeding or rare habitats. A scientific description, not a protection status.",
        "category": "important",
        "layers": ["ebsa"],
        "caveats": ["ebsa_no_iso3", "ebsa_high_seas", "important_areas_partial"],
    }
}
COMMON_META = {
    "source_id": SOURCE_ID,
    "source_url": "https://www.cbd.int/ebsa/",
    "licence": "CBD EBSA repository terms (attribution to the CBD Secretariat; check before "
               "redistributing raw features)",
    "version": "2025-12",
    "release_date": "2025-12-16",
    "citation": "Secretariat of the Convention on Biological Diversity, EBSA repository, "
                "regional workshop shapefiles (Dec 2025).",
}


def read_raw(raw_root=None) -> gpd.GeoDataFrame:
    frames = []
    for z in sorted(((raw_root or C.raw_dir()) / ZIP_DIR).glob("*.zip")):
        for member in zipfile.ZipFile(z).namelist():
            if member.lower().endswith(".shp"):
                df = pyogrio.read_dataframe(f"/vsizip/{z}/{member}")
                df = df.to_crs("EPSG:4326") if df.crs is not None and df.crs.to_epsg() != 4326 else df
                frames.append(df.assign(_zip=z.name))
    return gpd.GeoDataFrame(pd.concat(frames, ignore_index=True), geometry="geometry", crs="EPSG:4326")


def curate(raw: pd.DataFrame, q: C.Quality):
    rows, quarantine = [], []
    for i, rec in enumerate(raw.to_dict("records")):
        gid = rec.get("GLOBAL_ID")
        workshop = rec.get("Workshop")
        if C.is_blank(gid):
            if not C.is_blank(rec.get("EBSA_ID")) and not C.is_blank(workshop):
                gid = f"{C.slug(str(workshop))}-{int(rec['EBSA_ID'])}"
                q.add("completeness", "missing_global_id", "fixed", [f"ebsa:{gid}"], DATASET_ID,
                      "built from Workshop + EBSA_ID")
            else:
                fid = f"ebsa:row{i}"
                q.add("completeness", "missing_global_id", "quarantined", [fid], DATASET_ID)
                quarantine.append(dict(rec, feature_id=fid, dataset_id=DATASET_ID,
                                       quarantine_reason="completeness:missing_global_id"))
                continue
        gid = str(gid).strip()
        fid = f"ebsa:{gid}"
        name = rec.get("NAME")
        if C.is_blank(name):
            name = f"EBSA {gid}"
            q.add("completeness", "missing_name", "fixed", [fid], DATASET_ID, "filled with a placeholder name")
        if C.is_blank(workshop):
            q.add("completeness", "missing_workshop", "flagged", [fid], DATASET_ID)
        attrs = {"Workshop": workshop, "EBSA_ID": rec.get("EBSA_ID"), "GLOBAL_ID": gid,
                 "source_file": rec.get("_zip")}
        rows.append({
            "feature_id": fid, "dataset_id": DATASET_ID, "source_id": gid, "name": str(name).strip(),
            "category": "important", "status": "described", "designation": "EBSA", "iso3": [],
            "protection_level": None, "valid_from": None, "layer_id": "ebsa",
            "geometry_kind": "polygon", "attrs": C.attrs_json(attrs), "geometry": rec.get("geometry"),
        })
    gdf = gpd.GeoDataFrame(pd.DataFrame(rows), geometry="geometry", crs="EPSG:4326")
    gdf, q1 = C.clean_geometries(gdf, q)
    gdf, q2 = C.dedupe(gdf, q, ["dataset_id"])
    parts = [x for x in (pd.DataFrame(quarantine), q1, q2) if len(x)]
    return gdf, (pd.concat(parts) if parts else pd.DataFrame())


def run(raw_root=None) -> dict:
    raw = read_raw(raw_root)
    q = C.Quality()
    per_zip = raw["_zip"].value_counts().sort_index().to_dict()
    q.note(DATASET_ID, f"{len(per_zip)} workshop files, {len(raw)} features")
    gdf, qd = curate(raw, q)
    res = C.write_dataset(DATASET_ID, gdf, qd, q, len(raw))
    return {"results": [res], "source_counts": {"ebsa": {"record_count": len(raw), "files": per_zip}},
            "datasets": DATASETS, "meta": COMMON_META}

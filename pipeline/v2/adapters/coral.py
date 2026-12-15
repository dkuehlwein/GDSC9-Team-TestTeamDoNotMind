"""Global distribution of warm-water coral reefs v4.1 (UNEP-WCMC 2021) -> `coral-reefs`.

Input: resources/coral-reefs/WCMC008_CoralReef2021_Py_v4_1.gpkg (layer coral_reefs_py,
17,504 polygons) and WCMC008_CoralReef2021_Pt_v4_1.geojson (925 points).
feature_id = "coral-reefs:py<objectid>" / "coral-reefs:pt<objectid>".
Kept out of the faces on purpose (high-vertex coastal polygons would multiply slivers over
WDPA): pipeline.v2.build.coral computes a per-unit table instead. Points have no area and
are counted, not measured. Licence: UNEP-WCMC non-commercial, no raw download.
"""
from __future__ import annotations

import pandas as pd
import pyogrio

from pipeline.adapters import common as C
from pipeline.v2 import common as V
from pipeline.v2.adapters._spatial import clean_text, finish

DATASET_ID = "coral-reefs"
PY_FILE = "WCMC008_CoralReef2021_Py_v4_1.gpkg"
PT_FILE = "WCMC008_CoralReef2021_Pt_v4_1.geojson"
DATASETS = {
    DATASET_ID: {
        "title": "Warm-water coral reefs (UNEP-WCMC v4.1)",
        "description": "Mapped shallow warm-water coral reefs, compiled by UNEP-WCMC from the Millennium Coral Reef Mapping Project and other sources. Version 4.1 (2021).",
        "category": "habitat", "card": "ecological_value", "layers": [], "as_of": "2021",
        "caveats": ["coral_points_no_area", "coral_mapping_varies", "licence_unep_wcmc_nc", "v2_our_addition"],
    }
}
COMMON_META = {
    "source_id": "unep-wcmc-coral", "source_url": "https://doi.org/10.34892/t2wk-5t34",
    "version": "4.1", "release_date": "2021",
    "citation": V.LICENCES["coral-reefs"]["attribution"],
}


def read_raw(raw_root=None):
    base = (raw_root or V.raw_dir()) / "coral-reefs"
    py = pyogrio.read_dataframe(base / PY_FILE, layer="coral_reefs_py").assign(_kind="py")
    pt = pyogrio.read_dataframe(base / PT_FILE).assign(_kind="pt")
    df = pd.concat([py, pt], ignore_index=True)
    import geopandas as gpd
    return gpd.GeoDataFrame(df, geometry="geometry", crs="EPSG:4326")


def curate(raw, q: C.Quality) -> tuple[list[dict], list[dict]]:
    rows, quarantine = [], []
    for i, rec in enumerate(raw.to_dict("records")):
        kind = rec["_kind"]
        oid = rec.get("objectid")
        if C.is_blank(oid):
            fid = f"{DATASET_ID}:row{i}"
            q.add("completeness", "missing_source_id", "quarantined", [fid], DATASET_ID)
            quarantine.append(dict(rec, feature_id=fid, dataset_id=DATASET_ID,
                                   quarantine_reason="completeness:missing_source_id"))
            continue
        sid = f"{kind}{int(oid)}"
        fid = f"{DATASET_ID}:{sid}"
        name = clean_text(rec.get("name")) or clean_text(rec.get("orig_name")) or f"Coral reef {sid}"
        attrs = {"layer_name": clean_text(rec.get("layer_name")), "loc_def": clean_text(rec.get("loc_def")),
                 "verification": clean_text(rec.get("verif")), "survey_method": clean_text(rec.get("survey_met")),
                 "source_gis_area_km2": rec.get("gis_area_k"), "reported_area_km2": clean_text(rec.get("rep_area_k")),
                 "metadata_id": rec.get("metadata_i")}
        rows.append({
            "feature_id": fid, "dataset_id": DATASET_ID, "source_id": sid, "name": name, "category": "habitat",
            "status": "mapped", "designation": "Warm-water coral reef", "iso3": [], "protection_level": None,
            "valid_from": None, "layer_id": None, "geometry_kind": "point" if kind == "pt" else "polygon",
            "attrs": C.attrs_json(attrs), "geometry": rec.get("geometry"),
        })
    return rows, quarantine


def run(raw_root=None) -> dict:
    raw = read_raw(raw_root)
    q = C.Quality()
    q.note(DATASET_ID, f"{PY_FILE}: {(raw._kind == 'py').sum()} polygons; {PT_FILE}: {(raw._kind == 'pt').sum()} points")
    rows, quarantine = curate(raw, q)
    # Many reef polygons legitimately share names ("Not Reported" -> placeholder); only
    # identical ids or identical geometry under the same id count as duplicates.
    res = finish(DATASET_ID, rows, quarantine, q, len(raw), dedupe_keys=["dataset_id", "source_id"])
    return {"results": [res], "source_counts": {DATASET_ID: {"record_count": len(raw)}},
            "datasets": DATASETS, "meta": COMMON_META}

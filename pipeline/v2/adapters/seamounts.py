"""Seamounts of the Global Seafloor Geomorphic Features Map (Harris et al. 2014) -> `seamounts`.

Input: resources/seamounts-gsfm/Seamounts.zip (Seamounts.shp, 9,951 polygons; fields
Geomorphic, area_km2, Height, Peak_Depth, SeamountID). feature_id = "seamounts:<SeamountID>".
Category "habitat", layer `seamounts` (split into the faces by pipeline.build.faces --add-layer).
Seamounts have no names in the source; the name is "Seamount <id>".
"""
from __future__ import annotations

import pyogrio

from pipeline.adapters import common as C
from pipeline.v2 import common as V
from pipeline.v2.adapters._spatial import finish

DATASET_ID = "seamounts"
DATASETS = {
    DATASET_ID: {
        "title": "Seamounts (Global Seafloor Geomorphic Features Map)",
        "description": "Seamounts: underwater mountains at least 1,000 m high, mapped from bathymetry by Harris et al. (2014). Biodiversity hotspots and stepping stones across the high seas, exposed to bottom trawling and crust mining.",
        "category": "habitat", "card": "ecological_value", "layers": ["seamounts"], "as_of": "2014",
        "caveats": ["seamounts_modelled", "seamounts_min_height", "v2_our_addition"],
    }
}
COMMON_META = {
    "source_id": "gsfm", "source_url": "https://www.bluehabitats.org/",
    "version": "GSFM 2014 (Blue Habitats)", "release_date": "2014",
    "citation": V.LICENCES["seamounts"]["attribution"],
}


def read_raw(raw_root=None):
    z = (raw_root or V.raw_dir()) / "seamounts-gsfm" / "Seamounts.zip"
    df = pyogrio.read_dataframe(f"/vsizip/{z}/Seamounts.shp")
    return df.to_crs("EPSG:4326") if df.crs is not None and df.crs.to_epsg() != 4326 else df


def curate(raw, q: C.Quality) -> tuple[list[dict], list[dict]]:
    rows, quarantine = [], []
    for i, rec in enumerate(raw.to_dict("records")):
        sid = rec.get("SeamountID")
        if C.is_blank(sid):
            fid = f"{DATASET_ID}:row{i}"
            q.add("completeness", "missing_source_id", "quarantined", [fid], DATASET_ID)
            quarantine.append(dict(rec, feature_id=fid, dataset_id=DATASET_ID,
                                   quarantine_reason="completeness:missing_source_id"))
            continue
        sid = str(sid).strip()
        fid = f"{DATASET_ID}:{sid}"
        height, peak = rec.get("Height"), rec.get("Peak_Depth")
        for col, v in (("height_m", height), ("peak_depth_m", peak)):
            if C.is_blank(v) or float(v) < 0:
                q.add("outliers", f"invalid_{col}", "flagged", [fid], DATASET_ID, str(v))
        attrs = {"height_m": height, "peak_depth_m": peak, "source_area_km2": rec.get("area_km2"),
                 "shallow_summit": (not C.is_blank(peak)) and float(peak) <= 200}
        rows.append({
            "feature_id": fid, "dataset_id": DATASET_ID, "source_id": sid, "name": f"Seamount {sid}",
            "category": "habitat", "status": "mapped", "designation": "Seamount", "iso3": [],
            "protection_level": None, "valid_from": None, "layer_id": "seamounts", "geometry_kind": "polygon",
            "attrs": C.attrs_json(attrs), "geometry": rec.get("geometry"),
        })
    return rows, quarantine


def run(raw_root=None) -> dict:
    raw = read_raw(raw_root)
    q = C.Quality()
    q.note(DATASET_ID, f"Seamounts.shp: {len(raw)} polygons")
    rows, quarantine = curate(raw, q)
    res = finish(DATASET_ID, rows, quarantine, q, len(raw), dedupe_keys=["dataset_id"])
    return {"results": [res], "source_counts": {DATASET_ID: {"record_count": len(raw)}},
            "datasets": DATASETS, "meta": COMMON_META}

"""NGA World Port Index (Pub 150, via HDX) -> `ports` (points).

Input: resources/world-port-index/world_port_index.zip (WPI.shp, 3,669 ports; COUNTRY is
ISO alpha-2). feature_id = "ports:<INDEX_NO>". Used as the sources of the over-water
"distance to nearest port" on the 0.1 degree sea grid (pipeline.v2.build.grid). These are
commercial ports, not patrol bases.
"""
from __future__ import annotations

import pandas as pd
import pyogrio

from pipeline.adapters import common as C
from pipeline.v2 import common as V
from pipeline.v2.adapters._spatial import clean_text, finish

DATASET_ID = "ports"
HARBOR_SIZE = {"V": "very small", "S": "small", "M": "medium", "L": "large"}
DATASETS = {
    DATASET_ID: {
        "title": "World Port Index (NGA Pub. 150)",
        "description": "Commercial ports of the world from the US National Geospatial-Intelligence Agency, used to compute the over-water distance to the nearest port.",
        "category": "use", "card": "use_pressure", "layers": [], "as_of": "2019",
        "caveats": ["ports_commercial_only", "v2_our_addition"],
    }
}
COMMON_META = {
    "source_id": "nga-wpi", "source_url": "https://msi.nga.mil/Publications/WPI",
    "version": "Pub. 150 (HDX copy)", "release_date": "2019",
    "citation": V.LICENCES["ports"]["attribution"],
}


def read_raw(raw_root=None):
    z = (raw_root or V.raw_dir()) / "world-port-index" / "world_port_index.zip"
    return pyogrio.read_dataframe(f"/vsizip/{z}/WPI.shp")


def alpha2_to_iso3() -> dict[str, str]:
    m = pd.read_csv(V.REPO_ROOT / "pipeline" / "data" / "m49.csv", keep_default_na=False)
    return {a2: a3 for a2, a3 in zip(m["alpha-2"], m["alpha-3"]) if a2 and a3}


def curate(raw, q: C.Quality) -> tuple[list[dict], list[dict]]:
    a2 = alpha2_to_iso3()
    rows, quarantine = [], []
    for i, rec in enumerate(raw.to_dict("records")):
        idx = rec.get("INDEX_NO")
        if C.is_blank(idx):
            fid = f"{DATASET_ID}:row{i}"
            q.add("completeness", "missing_source_id", "quarantined", [fid], DATASET_ID)
            quarantine.append(dict(rec, feature_id=fid, dataset_id=DATASET_ID,
                                   quarantine_reason="completeness:missing_source_id"))
            continue
        sid = str(int(idx))
        fid = f"{DATASET_ID}:{sid}"
        country = clean_text(rec.get("COUNTRY"))
        iso3 = [a2[country]] if country in a2 else []
        if country and not iso3:
            q.add("referential_consistency", "invalid_iso3", "flagged", [fid], DATASET_ID, country)
        name = clean_text(rec.get("PORT_NAME")) or f"Port {sid}"
        attrs = {"harbor_size": HARBOR_SIZE.get(clean_text(rec.get("HARBORSIZE")) or ""),
                 "harbor_type": clean_text(rec.get("HARBORTYPE")), "shelter": clean_text(rec.get("SHELTER")),
                 "country_alpha2": country}
        rows.append({
            "feature_id": fid, "dataset_id": DATASET_ID, "source_id": sid, "name": name, "category": "use",
            "status": "listed", "designation": "Port", "iso3": iso3, "protection_level": None, "valid_from": None,
            "layer_id": None, "geometry_kind": "point", "attrs": C.attrs_json(attrs), "geometry": rec.get("geometry"),
        })
    return rows, quarantine


def run(raw_root=None) -> dict:
    raw = read_raw(raw_root)
    q = C.Quality()
    q.note(DATASET_ID, f"WPI.shp: {len(raw)} ports")
    rows, quarantine = curate(raw, q)
    res = finish(DATASET_ID, rows, quarantine, q, len(raw), dedupe_keys=["dataset_id"])
    return {"results": [res], "source_counts": {DATASET_ID: {"record_count": len(raw)}},
            "datasets": DATASETS, "meta": COMMON_META}

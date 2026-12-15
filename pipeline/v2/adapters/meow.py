"""Marine Ecoregions and Pelagic Provinces of the World (MEOW + PPOW) -> `meow-ppow`.

Input: resources/meow-ppow/WCMC036_MEOW_PPOW_2007_2012.gpkg, layer meow_ppow: 269 polygons
(232 MEOW coastal/shelf ecoregions + 37 PPOW pelagic provinces), fields objectid, ecoregion,
realm, type, provinc, biome. feature_id = "meow-ppow:<objectid>"; bioregion_id = the same.
PPOW rows have no ecoregion name: their name is the province.
Not a faces layer (13.8M vertices): pipeline.v2.build.bioregions intersects it once with
the faces instead (option A). Licence: UNEP-WCMC non-commercial, no raw download.
"""
from __future__ import annotations

import pyogrio

from pipeline.adapters import common as C
from pipeline.v2 import common as V
from pipeline.v2.adapters._spatial import clean_text, finish

DATASET_ID = "meow-ppow"
FILE = "WCMC036_MEOW_PPOW_2007_2012.gpkg"
DATASETS = {
    DATASET_ID: {
        "title": "Marine Ecoregions and Pelagic Provinces of the World (MEOW + PPOW)",
        "description": "The WWF/TNC ecological regionalisation of the ocean: 232 coastal and shelf ecoregions and 37 open-ocean pelagic provinces. Used to check whether protection is ecologically representative (30x30 Target 3).",
        "category": "bioregion", "card": "ecological_value", "layers": [], "as_of": "2012",
        "caveats": ["meow_ppow_overlap_rule", "licence_unep_wcmc_nc", "v2_our_addition"],
    }
}
COMMON_META = {
    "source_id": "unep-wcmc-meow-ppow", "source_url": "https://data.unep-wcmc.org/datasets/38",
    "version": "WCMC036 (MEOW 2007, PPOW 2012)", "release_date": "2012",
    "citation": V.LICENCES["meow-ppow"]["attribution"],
}


def read_raw(raw_root=None):
    df = pyogrio.read_dataframe((raw_root or V.raw_dir()) / "meow-ppow" / FILE, layer="meow_ppow")
    return df.to_crs("EPSG:4326") if df.crs is not None and df.crs.to_epsg() != 4326 else df


def curate(raw, q: C.Quality) -> tuple[list[dict], list[dict]]:
    rows, quarantine = [], []
    for i, rec in enumerate(raw.to_dict("records")):
        oid = rec.get("objectid")
        if C.is_blank(oid):
            fid = f"{DATASET_ID}:row{i}"
            q.add("completeness", "missing_source_id", "quarantined", [fid], DATASET_ID)
            quarantine.append(dict(rec, feature_id=fid, dataset_id=DATASET_ID,
                                   quarantine_reason="completeness:missing_source_id"))
            continue
        sid = str(int(oid))
        fid = f"{DATASET_ID}:{sid}"
        kind = clean_text(rec.get("type"))
        name = clean_text(rec.get("ecoregion")) or clean_text(rec.get("provinc"))
        if name is None:
            name = f"Bioregion {sid}"
            q.add("completeness", "missing_name", "fixed", [fid], DATASET_ID, "placeholder name")
        if kind not in ("MEOW", "PPOW"):
            q.add("referential_consistency", "unknown_type", "flagged", [fid], DATASET_ID, str(kind))
        attrs = {"type": kind, "realm": clean_text(rec.get("realm")), "province": clean_text(rec.get("provinc")),
                 "biome": clean_text(rec.get("biome")), "ecoregion": clean_text(rec.get("ecoregion"))}
        rows.append({
            "feature_id": fid, "dataset_id": DATASET_ID, "source_id": sid, "name": name, "category": "bioregion",
            "status": "described", "designation": "Marine ecoregion" if kind == "MEOW" else "Pelagic province",
            "iso3": [], "protection_level": None, "valid_from": None, "layer_id": None,
            "geometry_kind": "polygon", "attrs": C.attrs_json(attrs), "geometry": rec.get("geometry"),
        })
    return rows, quarantine


def run(raw_root=None) -> dict:
    raw = read_raw(raw_root)
    q = C.Quality()
    q.note(DATASET_ID, f"{FILE}: {len(raw)} polygons, {raw['type'].value_counts().to_dict()}")
    rows, quarantine = curate(raw, q)
    res = finish(DATASET_ID, rows, quarantine, q, len(raw), dedupe_keys=None)
    return {"results": [res], "source_counts": {DATASET_ID: {"record_count": len(raw)}},
            "datasets": DATASETS, "meta": COMMON_META}

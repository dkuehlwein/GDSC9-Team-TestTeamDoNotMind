"""ISA deep-sea mining exploration areas and CCZ APEIs (GEOMAR compilation) -> 4 datasets.

Input: resources/isa-deep-sea-mining/*.geojson (SOURCE.md). One dataset per file, because
each file has its own as-of date and licence:
  isa-nodules   72 polymetallic nodule exploration areas (Feb 2022)       layer isa.nodules
  isa-sulfides  7,723 polymetallic sulphide exploration blocks (Jul 2024) layer isa.sulfides
  isa-crusts    501 cobalt-rich crust exploration blocks (Jul 2024)       layer isa.crusts
  isa-apei      13 Areas of Particular Environmental Interest (May 2022)  layer isa.apei
Contracts are category "use" (a human use: a threat and a cost, not protection). APEIs are
"other_measure": an ISA environmental measure, left out of % protected by default.
ISA reserved areas are not in the source. feature_id = "<dataset_id>:<OBJECTID>".
"""
from __future__ import annotations

import pyogrio

from pipeline.adapters import common as C
from pipeline.v2 import common as V
from pipeline.v2.adapters._spatial import clean_text, finish, us_date

SOURCE_DIR = "isa-deep-sea-mining"
FILES = {
    "isa-nodules": ("isa_polymetallic_nodules.geojson", "2022-02", "OBJECTID_1", "ExpirDate"),
    "isa-sulfides": ("isa_polymetallic_sulfides_2024.geojson", "2024-07", "OBJECTID", "ExpDate"),
    "isa-crusts": ("isa_cobalt_crusts_2024.geojson", "2024-07", "OBJECTID_1", "ExpiryDate"),
    "isa-apei": ("isa_ccz_apei_2022.geojson", "2022-05", "FID", None),
}
LAYERS = {"isa-nodules": "isa.nodules", "isa-sulfides": "isa.sulfides", "isa-crusts": "isa.crusts",
          "isa-apei": "isa.apei"}
MINERAL = {"isa-nodules": "polymetallic nodules", "isa-sulfides": "polymetallic sulphides",
           "isa-crusts": "cobalt-rich ferromanganese crusts"}

_CAV = ["isa_as_of_dates", "isa_reserved_areas_missing", "isa_exploration_not_mining", "v2_our_addition"]
DATASETS = {
    "isa-nodules": {"title": "ISA exploration contracts: polymetallic nodules (Feb 2022)",
                    "description": "Areas the International Seabed Authority has licensed for polymetallic nodule exploration, mostly in the Clarion-Clipperton Zone. Exploration, not mining. As of February 2022.",
                    "category": "use", "card": "use_pressure", "layers": ["isa.nodules"], "as_of": "2022-02",
                    "caveats": _CAV},
    "isa-sulfides": {"title": "ISA exploration contracts: polymetallic sulphides (Jul 2024)",
                     "description": "Blocks the International Seabed Authority has licensed for polymetallic sulphide exploration on mid-ocean ridges, where hydrothermal vents are. As of July 2024.",
                     "category": "use", "card": "use_pressure", "layers": ["isa.sulfides"], "as_of": "2024-07",
                     "caveats": _CAV},
    "isa-crusts": {"title": "ISA exploration contracts: cobalt-rich crusts (Jul 2024)",
                   "description": "Blocks the International Seabed Authority has licensed for cobalt-rich ferromanganese crust exploration on seamount flanks in the western Pacific. As of July 2024.",
                   "category": "use", "card": "use_pressure", "layers": ["isa.crusts"], "as_of": "2024-07",
                   "caveats": _CAV},
    "isa-apei": {"title": "ISA Areas of Particular Environmental Interest (CCZ, May 2022)",
                 "description": "Areas of Particular Environmental Interest (APEIs): parts of the Clarion-Clipperton Zone the ISA keeps free of mining contracts. An ISA environmental measure, not a marine protected area; left out of % protected unless chosen.",
                 "category": "other_measure", "card": "ecological_value", "layers": ["isa.apei"],
                 "as_of": "2022-05", "caveats": ["isa_apei_not_mpa", "isa_as_of_dates", "v2_our_addition"]},
}
COMMON_META = {
    "source_id": "isa-geomar",
    "source_url": "https://www.isa.org.jm/exploration-contracts/",
    "version": "GEOMAR ArcGIS layers PN Feb22, PS/PC 2024, APEI 2022",
    "release_date": "2024-07",
    "citation": V.LICENCES["isa-nodules"]["attribution"],
}


def read_raw(dataset_id: str, raw_root=None):
    fname = FILES[dataset_id][0]
    df = pyogrio.read_dataframe((raw_root or V.raw_dir()) / SOURCE_DIR / fname)
    return df.to_crs("EPSG:4326") if df.crs is not None and df.crs.to_epsg() != 4326 else df


def curate(dataset_id: str, raw, q: C.Quality) -> tuple[list[dict], list[dict]]:
    _, as_of, id_col, exp_col = FILES[dataset_id]
    rows, quarantine = [], []
    for i, rec in enumerate(raw.to_dict("records")):
        sid = rec.get(id_col)
        if C.is_blank(sid):
            fid = f"{dataset_id}:row{i}"
            q.add("completeness", "missing_source_id", "quarantined", [fid], dataset_id)
            quarantine.append(dict(rec, feature_id=fid, dataset_id=dataset_id,
                                   quarantine_reason="completeness:missing_source_id"))
            continue
        sid = str(int(sid)) if isinstance(sid, float) and sid.is_integer() else str(sid).strip()
        fid = f"{dataset_id}:{sid}"
        area_type = clean_text(rec.get("TypeOfArea"))
        if area_type == "Exploration Blocks":
            area_type = "Exploration Block"
            q.add("referential_consistency", "type_of_area_plural_normalised", "fixed", [fid], dataset_id)
        investor = clean_text(rec.get("Investor"))
        if dataset_id == "isa-apei":
            name = clean_text(rec.get("Area_ID")) or f"APEI {sid}"
            designation = "Area of Particular Environmental Interest"
            status = "designated"
        else:
            if investor is None:
                q.add("completeness", "missing_contractor", "flagged", [fid], dataset_id)
            parts = [investor or "Unknown contractor", clean_text(rec.get("Cluster")),
                     clean_text(rec.get("BlockNo"))]
            name = " ".join(str(p) for p in parts if p)
            designation = f"ISA exploration contract ({MINERAL[dataset_id]})"
            status = "exploration"
        start = us_date(rec.get("ContrStart"))
        expiry = us_date(rec.get(exp_col)) if exp_col else None
        if dataset_id != "isa-apei" and not C.is_blank(rec.get("ContrStart")) and start is None:
            q.add("completeness", "unparsed_contract_date", "flagged", [fid], dataset_id, str(rec.get("ContrStart")))
        attrs = {
            "contractor": investor, "type_of_area": area_type, "cluster": clean_text(rec.get("Cluster")),
            "block": clean_text(rec.get("BlockNo")), "isa_doc": clean_text(rec.get("ISA_Doc")),
            "session": clean_text(rec.get("Session")), "contract_start": start, "contract_expiry": expiry,
            "remarks": clean_text(rec.get("Remarks")), "source_size_km2": rec.get("SizeKm2Cal"),
            "isa_public_info": clean_text(rec.get("ISA_PublicInfo") or rec.get("ISAPublic") or rec.get("ISA_Public")),
            "as_of": as_of, "mineral": MINERAL.get(dataset_id),
        }
        rows.append({
            "feature_id": fid, "dataset_id": dataset_id, "source_id": sid, "name": name,
            "category": DATASETS[dataset_id]["category"], "status": status, "designation": designation,
            # The Area (seabed beyond national jurisdiction): no country, by definition.
            "iso3": [], "protection_level": None, "valid_from": start, "layer_id": LAYERS[dataset_id],
            "geometry_kind": "polygon", "attrs": C.attrs_json(attrs), "geometry": rec.get("geometry"),
        })
    return rows, quarantine


def run(raw_root=None) -> dict:
    q = C.Quality()
    results, counts = [], {}
    for dataset_id in FILES:
        raw = read_raw(dataset_id, raw_root)
        q.note(dataset_id, f"{FILES[dataset_id][0]}: {len(raw)} features, as of {FILES[dataset_id][1]}")
        rows, quarantine = curate(dataset_id, raw, q)
        # Blocks of one contract share attributes; only identical geometry is a duplicate.
        results.append(finish(dataset_id, rows, quarantine, q, len(raw), dedupe_keys=["dataset_id", "attrs"]))
        counts[dataset_id] = {"record_count": len(raw), "file": FILES[dataset_id][0]}
    return {"results": results, "source_counts": counts, "datasets": DATASETS, "meta": COMMON_META}

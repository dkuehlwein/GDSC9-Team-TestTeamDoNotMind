"""InterRidge hydrothermal vent fields v3.4 (Beaulieu & Szafranski 2020) -> `vents` (points).

Input: resources/hydrothermal-vents/vent_fields_all_20200325cleansorted.csv (721 rows).
feature_id = "vents:<slug of Name.ID>" (Name.ID is unique in the source). Points, so they are
not split into the faces; pipeline.v2.build.deepsea counts them per place, MPA and ISA block.
Activity is kept filterable: the source is complete for active fields, not for inactive ones.
iso3 comes from National.Jurisdiction ("high seas" -> [] and attrs.jurisdiction "ABNJ").
Licence CC BY-NC-SA 4.0: no raw download, derived statistics are share-alike.
"""
from __future__ import annotations

import pandas as pd
from shapely.geometry import Point

from pipeline.adapters import common as C
from pipeline.v2 import common as V
from pipeline.v2.adapters._spatial import clean_text, finish

DATASET_ID = "vents"
FILE = "vent_fields_all_20200325cleansorted.csv"
ACTIVITIES = ("active, confirmed", "active, inferred", "inactive")
DATASETS = {
    DATASET_ID: {
        "title": "Hydrothermal vent fields (InterRidge v3.4)",
        "description": "Known submarine hydrothermal vent fields: rare chemosynthetic ecosystems along mid-ocean ridges and volcanic arcs, where ISA sulphide exploration blocks also lie. Points, as of March 2020.",
        "category": "habitat", "card": "ecological_value", "layers": [], "as_of": "2020-03",
        "caveats": ["vents_inactive_incomplete", "vents_inferred", "licence_nc_sa", "v2_our_addition"],
    }
}
COMMON_META = {
    "source_id": "interridge", "source_url": "https://doi.org/10.1594/PANGAEA.917894",
    "version": "3.4 (2020-03-25)", "release_date": "2020-03-25",
    "citation": V.LICENCES["vents"]["attribution"],
}


def read_raw(raw_root=None) -> pd.DataFrame:
    return pd.read_csv((raw_root or V.raw_dir()) / "hydrothermal-vents" / FILE)


def jurisdiction_iso3(text) -> tuple[list[str], str | None]:
    """'Ecuador  :  Galapagos Islands' -> (['ECU'], None); 'high seas' -> ([], 'ABNJ')."""
    t = clean_text(text)
    if t is None:
        return [], None
    if t.strip().lower() == "high seas":
        return [], "ABNJ"
    # "Country  :  Territory" -> the territory's code if it has one, else the country's.
    parts = [p.strip() for p in t.replace(";", ":").split(":") if p.strip()]
    codes: list[str] = []
    for part in reversed(parts):
        names = [part] if V.iso3_for_name(part) else [x.strip() for x in part.split(" and ")]
        found = [c for c in (V.iso3_for_name(n) for n in names) if c]
        if found:
            codes = list(dict.fromkeys(found))
            break
    return codes, None


def curate(raw: pd.DataFrame, q: C.Quality) -> tuple[list[dict], list[dict]]:
    rows, quarantine = [], []
    for i, rec in enumerate(raw.to_dict("records")):
        name = clean_text(rec.get("Name.ID"))
        if name is None:
            fid = f"{DATASET_ID}:row{i}"
            q.add("completeness", "missing_name", "quarantined", [fid], DATASET_ID)
            quarantine.append(dict(rec, feature_id=fid, dataset_id=DATASET_ID, geometry=None,
                                   quarantine_reason="completeness:missing_name"))
            continue
        fid = f"{DATASET_ID}:{C.slug(name)}"
        lat, lon = rec.get("Latitude"), rec.get("Longitude")
        geom = None if C.is_blank(lat) or C.is_blank(lon) else Point(float(lon), float(lat))
        activity = clean_text(rec.get("Activity"))
        if activity not in ACTIVITIES:
            q.add("referential_consistency", "unknown_activity", "flagged", [fid], DATASET_ID, str(activity))
        iso3, special = jurisdiction_iso3(rec.get("National.Jurisdiction"))
        if special is None and not iso3:
            q.add("referential_consistency", "unmatched_jurisdiction", "flagged", [fid], DATASET_ID,
                  str(rec.get("National.Jurisdiction")))
        attrs = {
            "activity": activity, "max_depth_m": rec.get("Maximum.or.Single.Reported.Depth"),
            "min_depth_m": rec.get("Minimum.Depth"), "max_temperature_c": rec.get("Maximum.Temperature"),
            "temperature_category": clean_text(rec.get("Max.Temperature.Category")),
            "ocean": clean_text(rec.get("Ocean")), "region": clean_text(rec.get("Region")),
            "tectonic_setting": clean_text(rec.get("Tectonic.setting")),
            "jurisdiction": special or clean_text(rec.get("National.Jurisdiction")),
            "aliases": clean_text(rec.get("Name.Alias.es.")),
            "biology_notes": clean_text(rec.get("Notes.Relevant.to.Biology")),
            "discovered": clean_text(rec.get(next((c for c in rec if str(c).startswith("Year.and.How")), ""))),
        }
        rows.append({
            "feature_id": fid, "dataset_id": DATASET_ID, "source_id": name, "name": name, "category": "habitat",
            "status": activity, "designation": "Hydrothermal vent field", "iso3": iso3,
            "protection_level": None, "valid_from": None, "layer_id": None, "geometry_kind": "point",
            "attrs": C.attrs_json(attrs), "geometry": geom,
        })
    return rows, quarantine


def run(raw_root=None) -> dict:
    raw = read_raw(raw_root)
    q = C.Quality()
    counts = raw["Activity"].value_counts(dropna=False).to_dict()
    q.note(DATASET_ID, f"{FILE}: {len(raw)} vent fields, activity {counts}")
    rows, quarantine = curate(raw, q)
    res = finish(DATASET_ID, rows, quarantine, q, len(raw), dedupe_keys=["dataset_id"])
    return {"results": [res], "source_counts": {DATASET_ID: {"record_count": len(raw), "activity": counts}},
            "datasets": DATASETS, "meta": COMMON_META}

"""Build a tiny synthetic release that matches docs/wiki/contracts.md.

Usage:  python tests/backend/fixtures/make_fixture.py <out_dir>

Layout (all areas in km2, chosen so every indicator is easy to hand-compute):

  unit 1  EEZ 101 "Aaaland EEZ"     sov [AAA] terr [AAA]       IHO North Sea  1000
  unit 2  EEZ 102 "Tetiland EEZ"    sov [AAA] terr [TTT]       IHO Coral Sea   500  (territory, crosses antimeridian)
  unit 3  EEZ 103 "Joint zone"      sov [AAA, BBB] terr [AAA, BBB] North Sea   200  (joint zone)

  faces (unit, layers, area)
    1  []                                         550
    1  [wdpa.mpa.designated]                      100
    1  [wdpa.mpa.designated, wdpa.oecm]            50   MPA + OECM overlap, counted once
    1  [wdpa.oecm]                                 50
    1  [ebsa]                                     150   EBSA E1 (100, the gap) + unprotected half of E2 (50)
    1  [ebsa, mpatlas.full, wdpa.mpa.designated]   50   protected half of E2
    1  [wdpa.mpa.proposed]                         50   proposed: not protected by default
    2  []                                         400
    2  [wdpa.mpa.designated]                      100
    3  []                                         150
    3  [mpatlas.high, wdpa.oecm]                   50

MPAtlas features cover AAA and BBB only, so unit 2 (territory TTT) is not assessed for
highly protected.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

RELEASE = "fixture-2026-11-13.1"

LAYERS = [
    {"layer_id": "wdpa.mpa.designated", "dataset_id": "wdpa-mpa", "category": "protected",
     "rule": "STATUS in (Designated, Inscribed, Established)", "label": "MPAs (designated)", "added_in": RELEASE},
    {"layer_id": "wdpa.mpa.proposed", "dataset_id": "wdpa-mpa", "category": "protected",
     "rule": "STATUS == Proposed", "label": "MPAs (proposed)", "added_in": RELEASE},
    {"layer_id": "wdpa.oecm", "dataset_id": "wdpa-oecm", "category": "protected",
     "rule": "PA_DEF == 0", "label": "OECMs", "added_in": RELEASE},
    {"layer_id": "mpatlas.full", "dataset_id": "mpatlas", "category": "protected",
     "rule": "protection_mpaguide_level == full", "label": "Fully protected (MPAtlas)", "added_in": RELEASE},
    {"layer_id": "mpatlas.high", "dataset_id": "mpatlas", "category": "protected",
     "rule": "protection_mpaguide_level == high", "label": "Highly protected (MPAtlas)", "added_in": RELEASE},
    {"layer_id": "mpatlas.other", "dataset_id": "mpatlas", "category": "protected",
     "rule": "other levels", "label": "Other MPAtlas zones", "added_in": RELEASE},
    {"layer_id": "ebsa", "dataset_id": "ebsa", "category": "important",
     "rule": "all EBSA polygons", "label": "EBSAs", "added_in": RELEASE},
]

UNITS = [
    dict(unit_id=1, eez_mrgid=101, eez_name="Aaaland EEZ", iho_sea="North Sea", iho_mrgid=2350,
         sovereigns=["AAA"], territories=["AAA"], un_region="Europe", un_subregion="Northern Europe",
         is_high_seas=False, area_km2=1000.0),
    dict(unit_id=2, eez_mrgid=102, eez_name="Tetiland EEZ", iho_sea="Coral Sea", iho_mrgid=4366,
         sovereigns=["AAA"], territories=["TTT"], un_region="Oceania", un_subregion="Melanesia",
         is_high_seas=False, area_km2=500.0),
    dict(unit_id=3, eez_mrgid=103, eez_name="Aaaland - Bebeland Joint Regime Area", iho_sea="North Sea",
         iho_mrgid=2350, sovereigns=["AAA", "BBB"], territories=["AAA", "BBB"], un_region="Europe",
         un_subregion="Northern Europe", is_high_seas=False, area_km2=200.0),
]

COMBOS = [
    [],
    ["wdpa.mpa.designated"],
    ["wdpa.mpa.designated", "wdpa.oecm"],
    ["wdpa.oecm"],
    ["ebsa"],
    ["ebsa", "mpatlas.full", "wdpa.mpa.designated"],
    ["wdpa.mpa.proposed"],
    ["mpatlas.high", "wdpa.oecm"],
]

FACES = [  # unit_id, combo_id, area
    (1, 0, 550.0), (1, 1, 100.0), (1, 2, 50.0), (1, 3, 50.0), (1, 4, 150.0), (1, 5, 50.0), (1, 6, 50.0),
    (2, 0, 400.0), (2, 1, 100.0),
    (3, 0, 150.0), (3, 7, 50.0),
]

BB1 = [1.0, 50.0, 5.0, 55.0]
BB2 = [170.0, -20.0, -170.0, -10.0]  # crosses the antimeridian
BB3 = [5.0, 54.0, 7.0, 56.0]

PLACES = [
    dict(place_id="country:AAA", kind="country", name="Aaaland", iso3="AAA", unit_ids=[1, 2, 3],
         bbox=[1.0, -20.0, -170.0, 56.0], parent_ids=[], aliases=["République d'Aaa", "Aaa"]),
    dict(place_id="country:BBB", kind="country", name="Bébéland", iso3="BBB", unit_ids=[3],
         bbox=BB3, parent_ids=[], aliases=[]),
    dict(place_id="eez:101", kind="eez", name="Aaaland EEZ", iso3="AAA", unit_ids=[1], bbox=BB1,
         parent_ids=["country:AAA"], aliases=[]),
    dict(place_id="eez:102", kind="eez", name="Tetiland EEZ", iso3="TTT", unit_ids=[2], bbox=BB2,
         parent_ids=["country:AAA"], aliases=["Tétiland"]),
    dict(place_id="eez:103", kind="eez", name="Aaaland - Bebeland Joint Regime Area", iso3=None, unit_ids=[3],
         bbox=BB3, parent_ids=["country:AAA", "country:BBB"], aliases=[]),
    dict(place_id="iho:north-sea", kind="iho", name="North Sea", iso3=None, unit_ids=[1, 3],
         bbox=[1.0, 50.0, 7.0, 56.0], parent_ids=[], aliases=[]),
    dict(place_id="iho:coral-sea", kind="iho", name="Coral Sea", iso3=None, unit_ids=[2], bbox=BB2,
         parent_ids=[], aliases=[]),
    dict(place_id="region:europe", kind="region", name="Europe", iso3=None, unit_ids=[1, 3],
         bbox=[1.0, 50.0, 7.0, 56.0], parent_ids=[], aliases=[]),
]

SITES = [
    dict(feature_id="ebsa:e1", dataset_id="ebsa", layer_id="ebsa", name="Gap Bank", iso3=["AAA"],
         area_km2=100.0, protected_km2=0.0, protected_share=0.0, is_gap=True, bbox=[2.0, 51.0, 3.0, 52.0],
         highly_protected_km2=0.0, mpatlas_assessed_km2=100.0),  # assessed by MPAtlas, none full/high
    dict(feature_id="ebsa:e2", dataset_id="ebsa", layer_id="ebsa", name="Half Ridge", iso3=["AAA"],
         area_km2=100.0, protected_km2=50.0, protected_share=0.5, is_gap=False, bbox=[3.0, 52.0, 4.0, 53.0],
         highly_protected_km2=50.0, mpatlas_assessed_km2=100.0),  # its protected half is mpatlas.full
]


def _feature(fid, ds, name, cat, status, desig, iso3, level, attrs, bbox):
    return dict(feature_id=fid, dataset_id=ds, name=name, category=cat, status=status, designation=desig,
                iso3=iso3, protection_level=level, valid_from="2020-01-01", attrs=json.dumps(attrs), bbox=bbox)


FEATURES = {
    "wdpa-mpa": [
        _feature("wdpa:1", "wdpa-mpa", "Aaa Marine Park", "protected", "Designated", "Marine Park", ["AAA"], None,
                 {"area_km2": 200.0, "geometry_kind": "polygon"}, BB1),
        _feature("wdpa:2", "wdpa-mpa", "Teti Reserve", "protected", "Designated", "Reserve", ["TTT"], None,
                 {"area_km2": 100.0, "geometry_kind": "polygon"}, BB2),
        _feature("wdpa:3", "wdpa-mpa", "Proposed Aaa Reserve", "protected", "Proposed", "Reserve", ["AAA"], None,
                 {"area_km2": 50.0, "geometry_kind": "point"}, BB1),
    ],
    "wdpa-oecm": [
        _feature("wdpa:10", "wdpa-oecm", "Aaa Fishery Closure", "protected", "Designated", "OECM", ["AAA"], None,
                 {"area_km2": 100.0, "geometry_kind": "polygon"}, BB1),
        _feature("wdpa:11", "wdpa-oecm", "Joint Closure", "protected", "Designated", "OECM", ["AAA", "BBB"], None,
                 {"area_km2": 50.0, "geometry_kind": "polygon"}, BB3),
    ],
    "mpatlas": [
        _feature("mpatlas:1", "mpatlas", "Aaa No-Take Zone", "protected", "Implemented", "Zone", ["AAA"], "full",
                 {}, BB1),
        _feature("mpatlas:2", "mpatlas", "Joint High Zone", "protected", "Implemented", "Zone", ["AAA", "BBB"],
                 "high", {}, BB3),
    ],
    "ebsa": [
        _feature("ebsa:e1", "ebsa", "Gap Bank", "important", None, "EBSA", ["AAA"], None, {"workshop": "NEA"},
                 SITES[0]["bbox"]),
        _feature("ebsa:e2", "ebsa", "Half Ridge", "important", None, "EBSA", ["AAA"], None, {"workshop": "NEA"},
                 SITES[1]["bbox"]),
    ],
}

DATASETS = [
    dict(dataset_id="wdpa-mpa", title="WDPA marine protected areas", source_url="https://www.protectedplanet.net",
         licence="WDPA terms", version="2026-11", release_date="2026-11-01", status="available",
         raw_count=4, kept_count=3, caveats=["status_missing_not_unimportant"],
         quality={"flagged": 1, "fixed": 0, "quarantined": 1},
         layers=["wdpa.mpa.designated", "wdpa.mpa.proposed"]),
    dict(dataset_id="wdpa-oecm", title="WDPA OECMs", source_url="https://www.protectedplanet.net",
         licence="WDPA terms", version="2026-11", release_date="2026-11-01", status="available",
         raw_count=2, kept_count=2, caveats=[], quality={"flagged": 0, "fixed": 0, "quarantined": 0},
         layers=["wdpa.oecm"]),
    dict(dataset_id="mpatlas", title="MPAtlas zones", source_url="https://mpatlas.org", licence="CC BY 4.0",
         version="2026-09-14", release_date="2026-09-14", status="available", raw_count=2, kept_count=2,
         caveats=["mpatlas_partial_coverage"], quality={"flagged": 0, "fixed": 0, "quarantined": 0},
         layers=["mpatlas.full", "mpatlas.high", "mpatlas.other"]),
    dict(dataset_id="ebsa", title="EBSAs", source_url="https://www.cbd.int/ebsa", licence="CBD terms",
         version="2026", release_date="2026-11-01", status="available", raw_count=2, kept_count=2,
         caveats=[], quality={"flagged": 0, "fixed": 0, "quarantined": 0}, layers=["ebsa"]),
    dict(dataset_id="imma", title="Important Marine Mammal Areas", source_url="https://www.marinemammalhabitat.org",
         licence="TBD", version=None, release_date="2026-11-14", status="upcoming", raw_count=None,
         kept_count=None, caveats=[], quality=None, layers=[]),
]

CAVEATS = {
    "status_missing_not_unimportant": "A site without a status is unassessed, not unimportant.",
    "indicative_only": "Indicative figures from the hackathon release; not official statistics.",
    "mpatlas_partial_coverage": "MPAtlas assesses 78 countries; elsewhere highly protected is not assessed.",
}


def _cat(count=0, fixed=0, flagged=0, quarantined=0, examples=None):
    return dict(count=count, fixed=fixed, flagged=flagged, quarantined=quarantined, examples=examples or [])


QUALITY = {
    "wdpa-mpa": dict(dataset_id="wdpa-mpa", checked=4, categories=dict(
        uniqueness=_cat(1, 0, 0, 1, [{"feature_id": "wdpa:3", "issue": "duplicate SITE_PID"}]),
        completeness=_cat(2, 0, 2, 0, [{"feature_id": "wdpa:2", "issue": "missing name"}]),
        referential_consistency=_cat(0),
        outliers=_cat(1, 1, 0, 0, [{"feature_id": "wdpa:1", "issue": "invalid geometry"}]))),
    "ebsa": dict(dataset_id="ebsa", checked=2, categories=dict(
        uniqueness=_cat(0), completeness=_cat(1, 0, 1, 0), referential_consistency=_cat(0), outliers=_cat(0))),
}

SOURCE_COUNTS = {"generated_at": "2026-11-13T10:00:00Z",
                 "sources": {"wdpa_polygons": 5, "wdpa_points": 1, "ebsa": 2, "imma": 0}}


def _write(rows: list[dict], schema: pa.Schema, path: Path) -> None:
    pq.write_table(pa.Table.from_pylist(rows, schema=schema), path)


def build(out: Path) -> Path:
    out = Path(out)
    (out / "tables").mkdir(parents=True, exist_ok=True)
    (out / "quality").mkdir(exist_ok=True)
    (out / "tiles").mkdir(exist_ok=True)
    (out / "stac" / "collections").mkdir(parents=True, exist_ok=True)

    lst = pa.list_
    _write(UNITS, pa.schema([("unit_id", pa.int32()), ("eez_mrgid", pa.int64()), ("eez_name", pa.string()),
                             ("iho_sea", pa.string()), ("iho_mrgid", pa.int64()),
                             ("sovereigns", lst(pa.string())), ("territories", lst(pa.string())),
                             ("un_region", pa.string()), ("un_subregion", pa.string()),
                             ("is_high_seas", pa.bool_()), ("area_km2", pa.float64())]),
           out / "tables" / "units.parquet")
    _write([dict(combo_id=i, layers=sorted(c)) for i, c in enumerate(COMBOS)],
           pa.schema([("combo_id", pa.int32()), ("layers", lst(pa.string()))]), out / "tables" / "combos.parquet")
    _write([dict(unit_id=u, combo_id=c, area_km2=a) for u, c, a in FACES],
           pa.schema([("unit_id", pa.int32()), ("combo_id", pa.int32()), ("area_km2", pa.float64())]),
           out / "tables" / "faces.parquet")
    _write(PLACES, pa.schema([("place_id", pa.string()), ("kind", pa.string()), ("name", pa.string()),
                              ("iso3", pa.string()), ("unit_ids", lst(pa.int32())), ("bbox", lst(pa.float64())),
                              ("parent_ids", lst(pa.string())), ("aliases", lst(pa.string()))]),
           out / "tables" / "places.parquet")
    _write(SITES, pa.schema([("feature_id", pa.string()), ("dataset_id", pa.string()), ("layer_id", pa.string()),
                             ("name", pa.string()), ("iso3", lst(pa.string())), ("area_km2", pa.float64()),
                             ("protected_km2", pa.float64()), ("protected_share", pa.float64()),
                             ("is_gap", pa.bool_()), ("bbox", lst(pa.float64())),
                             ("highly_protected_km2", pa.float64()), ("mpatlas_assessed_km2", pa.float64())]),
           out / "tables" / "sites.parquet")
    fschema = pa.schema([("feature_id", pa.string()), ("dataset_id", pa.string()), ("name", pa.string()),
                         ("category", pa.string()), ("status", pa.string()), ("designation", pa.string()),
                         ("iso3", lst(pa.string())), ("protection_level", pa.string()), ("valid_from", pa.string()),
                         ("attrs", pa.string()), ("bbox", lst(pa.float64()))])
    for ds, rows in FEATURES.items():
        _write(rows, fschema, out / "tables" / f"features_{ds}.parquet")
    (out / "tables" / "source_counts.json").write_text(json.dumps(SOURCE_COUNTS))

    (out / "manifest.json").write_text(json.dumps({
        "release": RELEASE, "created": "2026-11-13T10:00:00Z",
        "datasets": [d["dataset_id"] for d in DATASETS], "layers": "layers.json"}))
    (out / "layers.json").write_text(json.dumps(LAYERS))
    (out / "datasets.json").write_text(json.dumps(DATASETS))
    (out / "caveats.json").write_text(json.dumps(CAVEATS))
    for ds, rep in QUALITY.items():
        (out / "quality" / f"{ds}.json").write_text(json.dumps(rep))

    # Fake PMTiles payload: only byte ranges matter for the serving tests.
    (out / "tiles" / "ebsa.pmtiles").write_bytes(b"PMTiles\x03" + bytes(range(256)) * 40)
    (out / "stac" / "catalog.json").write_text(json.dumps({
        "type": "Catalog", "stac_version": "1.0.0", "id": "gdsc", "description": "fixture",
        "links": [{"rel": "child", "href": "./collections/ebsa.json"}]}))
    (out / "stac" / "collections" / "ebsa.json").write_text(json.dumps({
        "type": "Collection", "stac_version": "1.0.0", "id": "ebsa", "description": "EBSAs", "license": "other",
        "extent": {"spatial": {"bbox": [[-180, -90, 180, 90]]}, "temporal": {"interval": [[None, None]]}},
        "links": []}))
    return out


if __name__ == "__main__":
    print(build(Path(sys.argv[1] if len(sys.argv) > 1 else "release-fixture")))

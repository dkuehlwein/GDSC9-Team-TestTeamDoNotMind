"""IUCN SSC Important Shark and Ray Areas (ISRA) -> dataset `isra`, marine part only.

Input: `isra_all/isra_all.shp` + `isra_all/isra_all.csv` (released to the challenge as
`isra_all.zip`, 2026-12-05), EPSG:4326, Polygon Z. The shapefile has two rows per ISRA:
the ISRA itself (`Name` = "<name> ISRA") and its "recommended buffer" (a ring around it).
Fields: `isra_code` (e.g. ISRA7OMN0415), `Status` (all "ISRA"), `Name`, `Jurisdicti`,
`Region` ("Region NN – <name>", some rows without the number), `Criteria`/`QueryCrite`
(A-D), `Subcriteri`/`QuerySubcr` (e.g. C1), `MinDepth`/`MaxDepth` (m), `Order`,
`Species co`, `URL`. The CSV (cp1252) has one row per ISRA with the full `Name`,
`Jurisdiction`, `Summary`, `Family` and `Species` (Latin names). `feature_id` = `isra:<isra_code>`.

Scope ([Ours] 2026-12-05):
- Only the ISRA polygons count as important areas. Recommended buffers are not ISRAs; they
  are left out (not defects) and counted in the notes and source_counts.
- Marine part only, like KBA (kba.marine_scope): Region 13 is "South American Inland
  Waters", so sites are clipped to the sea and kept with >= 0.01 km2 and >= 5% at sea
  (KBA uses 1 km2; many ISRAs are small reef sites).
- Countries come from the unit overlay in pipeline/build, like EBSA: `alpha3jurisd` uses
  non-ISO codes (BNJ = high seas, POR, HII, TBW, ...); it is kept in attrs.
- Geometries are simplified with a 0.0001 deg (~11 m) tolerance: coastlines are drawn at
  up to 2.7 M vertices per site (20 M in total), which the faces build and tiles do not need.

Defects fixed (counted in the quality report):
- the CSV is the source of names: a shapefile name that differs from the CSV name of its
  code is replaced (referential_consistency, fixed);
- a code with two ISRA-named polygons and no buffer, where one polygon's box contains the
  other and they do not overlap, is a buffer with the wrong name (fixed: treated as buffer);
- ISRA7OMN0415 has two ISRA/buffer pairs, both named "Muscat ISRA", and ISRA7OMN0423
  (Muscat ISRA in the CSV) has no polygon. The CSV summaries place Muscat on the Gulf of
  Oman coast and Gulf of Masirah (0415) in the Arabian Sea, so the pair north of 22 N gets
  code 0423 (fixed, see CODE_FIXES);
- Region labels without "Region NN" are mapped to the numbered label (fixed);
- the usual geometry checks (Z, float noise past 180, invalid rings) via clean_geometries.

Licence: ISRA Data User Agreement (February 2026): non-commercial use for research,
education or conservation; no passing on, no republishing; ISRA spatial data (original or
modified) must not be shown on any external website, web map, dashboard or API, even
view-only. See docs/wiki/open-questions.md before publishing tiles.
"""
from __future__ import annotations

import re

import geopandas as gpd
import numpy as np
import pandas as pd
import pyogrio
import shapely

from . import common as C
from . import kba

SOURCE_ID = "isra"
DATASET_ID = "isra"
DIR = "isra_all"
SHP = "isra_all.shp"
CSV = "isra_all.csv"
SIMPLIFY_DEG = 0.0001
# Many ISRAs are small on purpose (a reef channel, a cleaning station): the KBA 1 km2 floor
# would drop ~80 marine sites, so ISRA keeps any part at sea of >= 0.01 km2 (1 ha) and >= 5%.
MIN_SEA_KM2 = 0.01
MIN_SEA_SHARE = 0.05

# (code in the shapefile, test on the pair's centroid latitude, code it really is, why)
CODE_FIXES = [
    ("ISRA7OMN0415", lambda lat: lat > 22.0, "ISRA7OMN0423",
     "Muscat (Gulf of Oman coast, ~23.6 N) drawn under the Gulf of Masirah code (Arabian Sea, ~20 N)"),
]

DATASETS = {
    DATASET_ID: {
        "title": "Important Shark and Ray Areas (ISRAs)",
        "description": "ISRAs (Important Shark and Ray Areas): habitats that matter for sharks, rays and chimaeras, identified by the IUCN SSC Shark Specialist Group. Only the ISRAs themselves are used, not their recommended buffers, and only their part at sea. Not a protection status.",
        "category": "important",
        "layers": ["isra"],
        "caveats": ["isra_buffers_excluded", "isra_inland_clip", "isra_not_protected_status",
                    "isra_no_public_map", "licence_restricted_raw"],
    }
}
COMMON_META = {
    "source_id": SOURCE_ID,
    "source_url": "https://sharkrayareas.org/e-atlas/",
    "licence": "ISRA Data User Agreement (February 2026): non-commercial research, education or conservation "
               "use; no redistribution or republishing; ISRA spatial data may not be shown on external web maps, "
               "dashboards or APIs",
    "version": "2026-02",
    "release_date": "2026-12-05",
    "citation": "IUCN SSC Shark Specialist Group. 2026. Dataset of Important Shark and Rays Areas (IUCN SSC "
                "SSG-ISRA). Made available under a User License Agreement by the IUCN SSC Shark Specialist Group "
                "and accessible via the ISRA e-atlas. Available at: https://sharkrayareas.org/e-atlas/ "
                "Accessed December 2026.",
}

_REGION_RE = re.compile(r"^\s*Region\s*(\d+)\s*[–\-\u0096]?\s*(.*)$")


def read_raw(raw_root=None) -> tuple[gpd.GeoDataFrame, pd.DataFrame]:
    base = (raw_root or C.raw_dir()) / DIR
    shp = pyogrio.read_dataframe(base / SHP)
    if shp.crs is not None and shp.crs.to_epsg() != 4326:
        shp = shp.to_crs("EPSG:4326")
    csv = pd.read_csv(base / CSV, encoding="cp1252", dtype=str)
    return shp, csv


def _key(s: str) -> str:
    return re.sub(r"[^a-z]", "", str(s).lower().replace("&", "and"))


def region_map(labels) -> dict[str, str]:
    """Raw label -> 'Region NN – Name'. Unnumbered labels take the number of the numbered
    label with the same name ('and' == '&')."""
    numbered = {}
    for lab in labels:
        m = _REGION_RE.match(str(lab))
        if m:
            numbered[_key(m.group(2))] = f"Region {int(m.group(1)):02d} – {m.group(2).strip()}"
    out = {}
    for lab in labels:
        m = _REGION_RE.match(str(lab))
        out[lab] = (f"Region {int(m.group(1)):02d} – {m.group(2).strip()}" if m
                    else numbered.get(_key(lab), str(lab).strip()))
    return out


def _split_list(v) -> list[str]:
    if C.is_blank(v):
        return []
    return [x.strip() for x in re.split(r"[;,]", str(v)) if x.strip() and x.strip().upper() != "NA"]


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def label_rows(shp: gpd.GeoDataFrame, q: C.Quality) -> gpd.GeoDataFrame:
    """Mark each shapefile row as `_role` 'isra' or 'buffer' and apply CODE_FIXES."""
    shp = shp.reset_index(drop=True).copy()
    shp["_role"] = np.where(shp["Name"].astype(str).str.strip().str.lower() == "recommended buffer", "buffer", "isra")
    # A code with two ISRA-named polygons and no buffer: the outer ring is the buffer.
    for code, grp in shp.groupby("isra_code"):
        roles = grp["_role"].tolist()
        if roles.count("isra") != 2 or "buffer" in roles:
            continue
        i, j = grp.index
        gi, gj = shp.at[i, "geometry"], shp.at[j, "geometry"]
        if gi is None or gj is None:
            continue
        gi_v, gj_v = shapely.make_valid(gi), shapely.make_valid(gj)
        small = min(gi_v.area, gj_v.area) or 1.0
        if gi_v.intersection(gj_v).area / small > 0.05:
            continue
        outer = j if shapely.box(*gj.bounds).contains(shapely.box(*gi.bounds)) else (
            i if shapely.box(*gi.bounds).contains(shapely.box(*gj.bounds)) else None)
        if outer is not None:
            shp.at[outer, "_role"] = "buffer"
            q.add("referential_consistency", "buffer_named_as_isra", "fixed", [f"isra:{code}"], DATASET_ID,
                  "the outer ring carries the ISRA name; treated as the recommended buffer")
    for code, test, new_code, why in CODE_FIXES:
        rows = shp.index[shp["isra_code"] == code]
        if len(rows) <= 2 or new_code in set(shp["isra_code"]):
            continue  # pattern not present (or already fixed at the source): nothing to do
        moved = [r for r in rows if shp.at[r, "geometry"] is not None
                 and test(shapely.make_valid(shp.at[r, "geometry"]).centroid.y)]
        if moved and len(moved) < len(rows):
            shp.loc[moved, "isra_code"] = new_code
            q.add("referential_consistency", "wrong_isra_code", "fixed", [f"isra:{new_code}"], DATASET_ID,
                  f"{len(moved)} polygon(s) moved from {code}: {why}")
    return shp


def curate(shp: gpd.GeoDataFrame, csv: pd.DataFrame, q: C.Quality):
    shp = label_rows(shp, q)
    by_code = {r["isra_code"]: r for r in csv.to_dict("records") if not C.is_blank(r.get("isra_code"))}
    regions = region_map(pd.concat([shp["Region"], csv["Region"]]).dropna().unique())
    rows, quarantine = [], []
    region_fixed, name_fixed = [], []
    for i, rec in enumerate(shp[shp["_role"] == "isra"].to_dict("records")):
        code = rec.get("isra_code")
        if C.is_blank(code):
            fid = f"isra:row{i}"
            q.add("completeness", "missing_isra_code", "quarantined", [fid], DATASET_ID)
            quarantine.append(dict(rec, feature_id=fid, dataset_id=DATASET_ID,
                                   quarantine_reason="completeness:missing_isra_code"))
            continue
        code = str(code).strip()
        fid = f"isra:{code}"
        info = by_code.get(code)
        if info is None:
            q.add("referential_consistency", "code_not_in_table", "flagged", [fid], DATASET_ID,
                  "isra_code has no row in isra_all.csv; shapefile attributes used")
            info = {}
        name = info.get("Name") or rec.get("Name")
        if C.is_blank(name):
            name = f"ISRA {code}"
            q.add("completeness", "missing_name", "fixed", [fid], DATASET_ID, "filled with a placeholder name")
        elif info.get("Name") and _key(info["Name"]) != _key(rec.get("Name")):
            name_fixed.append((fid, f"{rec.get('Name')!r} -> {info['Name']!r}"))
        raw_region = info.get("Region") or rec.get("Region")
        region = regions.get(raw_region, raw_region)
        if not C.is_blank(raw_region) and not _REGION_RE.match(str(raw_region)):
            region_fixed.append((fid, f"{raw_region!r} -> {region!r}"))
        status = str(rec.get("Status") or info.get("Status") or "").strip()
        if status != "ISRA":
            q.add("referential_consistency", "not_isra_status", "quarantined", [fid], DATASET_ID, status)
            quarantine.append(dict(rec, feature_id=fid, dataset_id=DATASET_ID,
                                   quarantine_reason="referential_consistency:not_isra_status"))
            continue
        attrs = {
            "isra_code": code, "Region": region, "Jurisdiction": info.get("Jurisdiction") or rec.get("Jurisdicti"),
            "alpha3jurisd": info.get("alpha3jurisd"),
            "Criteria": _split_list(rec.get("QueryCrite") or info.get("QueryCrite")),
            "Subcriteria": _split_list(rec.get("QuerySubcr") or info.get("QuerySubcr")),
            "MinDepth": _num(rec.get("MinDepth")), "MaxDepth": _num(rec.get("MaxDepth")),
            "Order": _split_list(info.get("Order") or rec.get("Order")),
            "Family": _split_list(info.get("Family")),
            "Species": _split_list(info.get("Species")),
            "Summary": info.get("Summary"), "URL": info.get("URL") or rec.get("URL"),
        }
        rows.append({
            "feature_id": fid, "dataset_id": DATASET_ID, "source_id": code, "name": str(name).strip(),
            "category": "important", "status": "described", "designation": "ISRA",
            "iso3": [], "protection_level": None, "valid_from": None, "layer_id": "isra",
            "geometry_kind": "polygon", "attrs": C.attrs_json(attrs), "geometry": rec.get("geometry"),
        })
    if name_fixed:
        q.add("referential_consistency", "name_differs_from_table", "fixed", [f for f, _ in name_fixed], DATASET_ID,
              [d for _, d in name_fixed])
    if region_fixed:
        q.add("referential_consistency", "region_label_unnumbered", "fixed", [f for f, _ in region_fixed],
              DATASET_ID, [d for _, d in region_fixed])
    missing = sorted(set(by_code) - {r["source_id"] for r in rows} - {str(x.get("isra_code")) for x in quarantine})
    if missing:
        q.note(DATASET_ID, f"{len(missing)} ISRA(s) in {CSV} have no polygon in {SHP}: {', '.join(missing[:10])}")
    gdf = gpd.GeoDataFrame(pd.DataFrame(rows), geometry="geometry", crs="EPSG:4326")
    # One feature per code: an ISRA drawn as several rows is one site (parts are dissolved).
    multi = gdf["feature_id"].duplicated(keep=False)
    if multi.any():
        q.add("uniqueness", "isra_split_over_rows", "fixed", gdf.loc[multi, "feature_id"].unique(), DATASET_ID,
              "parts of one ISRA on several rows; merged into one feature")
        sub = gdf[multi].copy()
        sub["geometry"] = shapely.make_valid(sub.geometry.values)
        merged = sub.dissolve(by="feature_id", aggfunc="first", as_index=False)
        gdf = gpd.GeoDataFrame(pd.concat([gdf[~multi], merged[gdf.columns]], ignore_index=True),
                               geometry="geometry", crs="EPSG:4326")
    gdf, q1 = C.clean_geometries(gdf, q)
    before = int(shapely.get_num_coordinates(gdf.geometry.values).sum())
    simple = shapely.simplify(gdf.geometry.values, SIMPLIFY_DEG, preserve_topology=True)
    gdf["geometry"] = [g if shapely.is_valid(g) else C._polygonal(shapely.make_valid(g)) for g in simple]
    after = int(shapely.get_num_coordinates(gdf.geometry.values).sum())
    q.note(DATASET_ID, f"geometries simplified at {SIMPLIFY_DEG} deg (~11 m): {before:,} -> {after:,} vertices "
                       "(a size reduction, not a defect)")
    gdf, q2 = C.dedupe(gdf, q, ["dataset_id"])
    parts = [x for x in (pd.DataFrame(quarantine), q1, q2) if len(x)]
    return gdf, (pd.concat(parts) if parts else pd.DataFrame())


def run(raw_root=None) -> dict:
    shp, csv = read_raw(raw_root)
    q = C.Quality()
    n_buf = int((shp["Name"].astype(str).str.strip().str.lower() == "recommended buffer").sum())
    q.note(DATASET_ID, f"{SHP}: {len(shp)} polygons ({len(shp) - n_buf} named as ISRA, {n_buf} recommended "
                       f"buffers); {CSV}: {len(csv)} ISRAs")
    gdf, qd = curate(shp, csv, q)
    marine, out = kba.marine_scope(gdf, workers=2, min_km2=MIN_SEA_KM2, min_share=MIN_SEA_SHARE)
    reasons = out["reason"].value_counts().to_dict()
    q.note(DATASET_ID, f"marine scope: {len(marine)} of {len(gdf)} ISRAs kept (part at sea >= "
                       f"{MIN_SEA_KM2:g} km2 and >= {MIN_SEA_SHARE:.0%} of the site, clipped to the sea); "
                       f"{len(out)} outside the scope (inland waters), not defects: {reasons}")
    q.note(DATASET_ID, "recommended buffers are not ISRAs and are left out of maps and statistics (not defects)")
    odir = C.build_dir() / "out_of_scope"
    odir.mkdir(parents=True, exist_ok=True)
    out.to_parquet(odir / f"{DATASET_ID}.parquet", index=False)
    res = C.write_dataset(DATASET_ID, marine, qd, q, len(csv))
    return {"results": [res],
            "source_counts": {"isra": {"record_count": len(csv), "files": {SHP: len(shp), CSV: len(csv)},
                                       "buffers_excluded": n_buf, "marine_kept": len(marine),
                                       "out_of_scope": len(out), "out_of_scope_by_reason": reasons}},
            "datasets": DATASETS, "meta": COMMON_META}

"""WDPA / WD-OECM (newest monthly drop, marine subset) -> datasets `wdpa-mpa` and `wdpa-oecm`.

Rules (plan.md "Curated data contract", "Area math"; contracts.md layer ids):
- `feature_id` = `wdpa:<SITE_PID>` (unique per parcel). `SITE_ID` is the site and is
  shared by parcels of one site, so it goes to attrs, never used as a key.
- SITE_TYPE OECM -> `wdpa-oecm` / layer `wdpa.oecm`; PA -> `wdpa-mpa`, with STATUS
  Proposed or Not Reported -> `wdpa.mpa.proposed`, everything else (Designated,
  Established, Inscribed, Adopted) -> `wdpa.mpa.designated`.
- Points: buffered to a geodesic circle of REP_AREA (split evenly over the parts of a
  multipoint, as Protected Planet does) when REP_AREA > 0, kind `polygon` with
  attrs.geometry_source = "point_buffer"; otherwise kept as kind `point`, out of area
  maths.
- UNESCO-MAB biosphere reserves are kept but marked attrs.coverage_exclusion =
  "unesco_mab" (Protected Planet leaves them out of coverage). See open issue in the
  adapter report: the contract has no layer for them.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import re
from dataclasses import dataclass
from pathlib import Path

import pyogrio
import shapely

from . import common as C

SOURCE_ID = "wdpa"
MONTHS = {m: i + 1 for i, m in enumerate("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split())}


@dataclass(frozen=True)
class Source:
    """The WDPA drop found under the raw dir. Layer names encode the release month and
    change on every drop (REQ-56), so they are discovered, never hard-coded."""
    gdb: Path
    poly_layer: str
    point_layer: str
    version: str        # e.g. "Nov2026", parsed from the layer name
    release_date: str   # e.g. "2026-11"


def _drop_key(p: Path):
    m = re.search(r"_([A-Z][a-z]{2})(\d{4})_", p.name)
    return (int(m.group(2)), MONTHS.get(m.group(1), 0)) if m else (0, 0)


def find_gdbs(raw_root: Path | None = None) -> list[Path]:
    root = raw_root or C.raw_dir()
    found = {p for pat in ("WDPA*/*.gdb", "WDPA*.gdb", "*/WDPA*.gdb") for p in root.glob(pat) if p.is_dir()}
    return sorted(found, key=lambda p: (_drop_key(p), p.name))


def locate(raw_root: Path | None = None, gdb: Path | None = None) -> Source:
    """Newest WDPA geodatabase under the raw dir (or `gdb`), with its poly/point layers
    picked by name (`*poly*`, `*point*`, ignoring the source table)."""
    if gdb is None:
        gdbs = find_gdbs(raw_root)
        if not gdbs:
            raise FileNotFoundError(f"no WDPA*.gdb under {raw_root or C.raw_dir()}")
        gdb = gdbs[-1]
    layers = [(n, g) for n, g in pyogrio.list_layers(str(gdb))]
    poly = [n for n, g in layers if "poly" in n.lower() and g]
    point = [n for n, g in layers if "point" in n.lower() and g]
    if len(poly) != 1 or len(point) != 1:
        raise ValueError(f"{gdb}: expected one *poly* and one *point* layer, got {poly} / {point}")
    m = re.search(r"_([A-Z][a-z]{2})(\d{4})", poly[0])
    version = f"{m.group(1)}{m.group(2)}" if m else gdb.stem
    rd = f"{m.group(2)}-{MONTHS[m.group(1)]:02d}" if m and m.group(1) in MONTHS else None
    return Source(Path(gdb), poly[0], point[0], version, rd)


READ_COLUMNS = [
    "SITE_ID", "SITE_PID", "SITE_TYPE", "NAME_ENG", "NAME", "DESIG", "DESIG_ENG", "DESIG_TYPE",
    "IUCN_CAT", "INT_CRIT", "REALM", "REP_M_AREA", "GIS_M_AREA", "REP_AREA", "GIS_AREA",
    "NO_TAKE", "NO_TK_AREA", "STATUS", "STATUS_YR", "GOV_TYPE", "OWN_TYPE", "MANG_AUTH",
    "MANG_PLAN", "VERIF", "PRNT_ISO3", "ISO3", "OECM_ASMT",
]
ATTR_COLUMNS = [
    "SITE_ID", "SITE_TYPE", "NAME_ENG", "DESIG", "DESIG_TYPE", "IUCN_CAT", "INT_CRIT", "REALM",
    "REP_M_AREA", "GIS_M_AREA", "REP_AREA", "GIS_AREA", "NO_TAKE", "NO_TK_AREA", "STATUS_YR",
    "GOV_TYPE", "OWN_TYPE", "MANG_AUTH", "MANG_PLAN", "VERIF", "PRNT_ISO3", "OECM_ASMT",
]
STATUS_VALUES = {"Designated", "Established", "Inscribed", "Adopted", "Proposed", "Not Reported"}
NOT_DESIGNATED = {"Proposed", "Not Reported"}
SITE_TYPES = {"PA", "OECM"}

DATASETS = {
    "wdpa-mpa": {
        "title": "World Database on Protected Areas: marine protected areas",
        "description": "Marine protected areas (MPAs): areas at sea that a government has designated to conserve nature, from the World Database on Protected Areas. Proposed sites are a separate layer and are not counted as protected.",
        "category": "protected",
        "layers": ["wdpa.mpa.designated", "wdpa.mpa.proposed"],
        "caveats": ["wdpa_points_buffered", "wdpa_proposed_excluded_by_default", "wdpa_unesco_mab",
                    "wdpa_land_parts", "wdpa_no_take_unreported", "licence_restricted_raw"],
    },
    "wdpa-oecm": {
        "title": "World Database on OECMs (other effective area-based conservation measures)",
        "description": "OECMs (other effective area-based conservation measures): areas that are not protected areas but are managed in a way that conserves nature in the long term, such as some fishery closures. Counted as protected together with MPAs.",
        "category": "protected",
        "layers": ["wdpa.oecm"],
        "caveats": ["wdpa_points_buffered", "wdpa_land_parts", "licence_restricted_raw"],
    },
}
COMMON_META = {
    "source_id": SOURCE_ID,
    "source_url": "https://www.protectedplanet.net/en/thematic-areas/wdpa",
    "licence": "UNEP-WCMC WDPA Terms of Use (non-commercial; raw data may not be redistributed "
               "without permission)",
    "version": None,       # filled from the discovered layer names in run()
    "release_date": None,
    "citation": "UNEP-WCMC and IUCN ({year}), Protected Planet: The World Database on Protected "
                "Areas (WDPA) and World Database on OECMs, {version}, Cambridge, UK.",
}


def read_raw(raw_root=None, max_features: int | None = None, src: Source | None = None
             ) -> tuple[pd.DataFrame, pd.DataFrame]:
    src = src or locate(raw_root)
    path = str(src.gdb)
    kw = dict(columns=READ_COLUMNS, use_arrow=True)
    if max_features:
        kw["max_features"] = max_features
    poly = pyogrio.read_dataframe(path, layer=src.poly_layer, **kw)
    pt_cols = [c for c in READ_COLUMNS if c not in ("GIS_AREA", "GIS_M_AREA")]
    pt = pyogrio.read_dataframe(path, layer=src.point_layer, **{**kw, "columns": pt_cols})
    poly.attrs["source_layer"], pt.attrs["source_layer"] = src.poly_layer, src.point_layer
    return poly, pt


def read_site_pids(raw_root=None) -> set[str]:
    src = locate(raw_root)
    out: set[str] = set()
    for lyr in (src.poly_layer, src.point_layer):
        df = pyogrio.read_dataframe(str(src.gdb), layer=lyr, columns=["SITE_PID"], read_geometry=False)
        out |= set(df["SITE_PID"].astype(str))
    return out


def _point_geometry(geom, rep_area: float):
    """Buffer every point of a (multi)point to share REP_AREA; None if no area."""
    if geom is None or geom.is_empty or not (rep_area > 0):
        return None
    pts = shapely.get_parts(geom)
    per = rep_area / len(pts)
    circles = [C.geodesic_circle(p.x, p.y, per) for p in pts]
    circles = [c for c in circles if c is not None]
    return C._polygonal(shapely.union_all(circles)) if circles else None


def standardise(poly: pd.DataFrame, pt: pd.DataFrame, q: C.Quality):
    """Raw WDPA rows -> curated columns, with completeness/referential checks.
    Returns (GeoDataFrame, quarantine DataFrame, raw counts per dataset_id)."""
    import geopandas as gpd

    poly_layer = poly.attrs.get("source_layer", "poly")
    point_layer = pt.attrs.get("source_layer", "point")
    poly = poly.assign(_layer="poly")
    pt = pt.assign(_layer="point")
    raw = pd.concat([poly, pt], ignore_index=True)
    rows, quarantine = [], []
    raw_counts = {"wdpa-mpa": 0, "wdpa-oecm": 0}

    for i, rec in enumerate(raw.to_dict("records")):
        # --- site type -> dataset
        st = rec["SITE_TYPE"]
        if C.is_blank(st) or st not in SITE_TYPES:
            oecm_hint = not C.is_blank(rec["OECM_ASMT"]) and rec["OECM_ASMT"] != "Not Applicable"
            st_fixed = "OECM" if oecm_hint else "PA"
        else:
            st_fixed = st
        dataset_id = "wdpa-oecm" if st_fixed == "OECM" else "wdpa-mpa"
        raw_counts[dataset_id] += 1

        pid = rec["SITE_PID"]
        if C.is_blank(pid):
            fid = f"wdpa:row{i}"
            q.add("completeness", "missing_site_pid", "quarantined", [fid], dataset_id)
            bad = dict(rec, feature_id=fid, dataset_id=dataset_id,
                       quarantine_reason="completeness:missing_site_pid")
            quarantine.append(bad)
            continue
        pid = str(pid).strip()
        fid = f"wdpa:{pid}"
        if st_fixed != st:
            q.add("completeness" if C.is_blank(st) else "referential_consistency",
                  "missing_site_type" if C.is_blank(st) else "unknown_site_type", "fixed", [fid],
                  dataset_id, f"inferred {st_fixed} from OECM_ASMT")
        attrs = {k: rec[k] for k in ATTR_COLUMNS if k in rec}
        attrs["source_layer"] = poly_layer if rec["_layer"] == "poly" else point_layer
        attrs["ISO3_raw"] = rec["ISO3"]

        # --- name
        name = rec["NAME"]
        if C.is_blank(name):
            if not C.is_blank(rec["NAME_ENG"]):
                name = rec["NAME_ENG"]
                q.add("completeness", "missing_name", "fixed", [fid], dataset_id, "from NAME_ENG")
            else:
                name = "Unnamed protected area"
                q.add("completeness", "missing_name", "fixed", [fid], dataset_id,
                      "filled with a placeholder name")
                attrs["name_missing"] = True

        # --- status
        status = rec["STATUS"]
        if C.is_blank(status):
            status = None
            q.add("completeness", "missing_status", "flagged", [fid], dataset_id,
                  "treated as not designated")
        elif status not in STATUS_VALUES:
            q.add("referential_consistency", "unknown_status", "flagged", [fid], dataset_id,
                  str(status))

        # --- designation
        desig = rec["DESIG_ENG"] if not C.is_blank(rec["DESIG_ENG"]) else rec["DESIG"]
        if C.is_blank(desig):
            desig = None
            q.add("completeness", "missing_designation", "flagged", [fid], dataset_id)

        # --- iso3
        pending = None
        valid, special, unknown = C.parse_iso3_list(rec["ISO3"])
        if unknown:
            pv, ps, _ = C.parse_iso3_list(rec["PRNT_ISO3"])
            if not valid and not special and (pv or ps):
                valid, special = pv, ps
                q.add("referential_consistency", "invalid_iso3", "fixed", [fid], dataset_id,
                      f"{rec['ISO3']} -> PRNT_ISO3 {rec['PRNT_ISO3']}")
            elif valid or special:
                q.add("referential_consistency", "invalid_iso3", "fixed", [fid], dataset_id,
                      f"unknown codes removed: {';'.join(unknown)}")
            else:
                pending = f"referential_consistency|invalid_iso3|ISO3={rec['ISO3']}"
            attrs["iso3_unknown_codes"] = unknown
        elif C.is_blank(rec["ISO3"]):
            pv, ps, _ = C.parse_iso3_list(rec["PRNT_ISO3"])
            if pv or ps:
                valid, special = pv, ps
                q.add("completeness", "missing_iso3", "fixed", [fid], dataset_id, "from PRNT_ISO3")
            else:
                pending = "completeness|missing_iso3|ISO3 and PRNT_ISO3 empty"
        if special:
            attrs["jurisdiction"] = special[0]

        # --- valid_from
        valid_from = C.partial_date(rec["STATUS_YR"])
        if valid_from is None:
            q.add("completeness", "status_year_not_reported", "flagged", [fid], dataset_id,
                  f"STATUS_YR={rec['STATUS_YR']}")

        # --- layer
        if dataset_id == "wdpa-oecm":
            layer = "wdpa.oecm"
        else:
            layer = "wdpa.mpa.proposed" if (status is None or status in NOT_DESIGNATED) else "wdpa.mpa.designated"
        if status == "Not Reported":
            attrs["coverage_note"] = "status Not Reported: put in wdpa.mpa.proposed (not designated)"

        if "biosphere" in str(rec["DESIG_ENG"] or "").lower() or "biosphere" in str(rec["DESIG"] or "").lower():
            attrs["coverage_exclusion"] = "unesco_mab"

        # --- geometry
        geom = rec["geometry"]
        kind = "polygon"
        rep_area = rec["REP_AREA"] if not C.is_blank(rec["REP_AREA"]) else 0.0
        if rec["_layer"] == "point":
            buffered = _point_geometry(geom, float(rep_area))
            if buffered is not None:
                attrs["geometry_source"] = "point_buffer"
                attrs["point_wkt"] = shapely.to_wkt(geom, rounding_precision=6)
                geom = buffered
            else:
                kind = "point"
                q.add("completeness", "point_without_reported_area", "flagged", [fid], dataset_id,
                      "kept as point, out of area maths")
        else:
            gis = rec.get("GIS_AREA")
            if not C.is_blank(gis) and gis > 1 and rep_area > 0:
                ratio = rep_area / gis
                if ratio > 10 or ratio < 0.1:
                    q.add("outliers", "reported_area_mismatch", "flagged", [fid], dataset_id,
                          f"REP_AREA/GIS_AREA={ratio:.3g}")
            if not C.is_blank(rec["REP_AREA"]) and rec["REP_AREA"] < 0:
                q.add("outliers", "negative_reported_area", "flagged", [fid], dataset_id)

        rows.append({
            "feature_id": fid, "dataset_id": dataset_id, "source_id": pid, "name": name,
            "category": "protected", "status": status, "designation": desig, "iso3": valid,
            "protection_level": None, "valid_from": valid_from, "layer_id": layer,
            "geometry_kind": kind, "attrs": C.attrs_json(attrs), "site_key": rec["SITE_ID"],
            "_iso3_pending": pending, "geometry": geom,
        })

    gdf = gpd.GeoDataFrame(pd.DataFrame(rows), geometry="geometry", crs="EPSG:4326")
    qdf = pd.DataFrame(quarantine)
    return gdf, qdf, raw_counts


def curate(poly: pd.DataFrame, pt: pd.DataFrame, q: C.Quality, units=None):
    """Full WDPA transform. Returns {dataset_id: (kept, quarantined)}, raw counts."""
    gdf, q0, raw_counts = standardise(poly, pt, q)
    gdf, q1 = C.clean_geometries(gdf, q)
    gdf, q2 = C.dedupe(gdf, q, ["dataset_id"], site_col="site_key")
    gdf, q3 = C.resolve_iso3(gdf, q, units)
    parts = [x for x in (q0, q1, q2, q3) if len(x)]
    quarantine = pd.concat(parts) if parts else pd.DataFrame()
    out = {}
    for ds in DATASETS:
        kept = gdf[gdf["dataset_id"] == ds]
        qd = quarantine[quarantine["dataset_id"] == ds] if len(quarantine) else quarantine
        out[ds] = (kept, qd)
    return out, raw_counts


def notes(poly: pd.DataFrame, pt: pd.DataFrame, q: C.Quality) -> None:
    raw = pd.concat([poly.assign(_l="poly"), pt.assign(_l="point")], ignore_index=True)
    is_oecm = raw["SITE_TYPE"] == "OECM"
    for ds, m in (("wdpa-mpa", ~is_oecm), ("wdpa-oecm", is_oecm)):
        sub = raw[m]
        p = sub[sub["_l"] == "poly"]
        gis, gis_m = p["GIS_AREA"].sum(), p["GIS_M_AREA"].sum()
        q.note(ds, f"raw rows: {int((sub['_l'] == 'poly').sum())} polygons, "
                   f"{int((sub['_l'] == 'point').sum())} points")
        if gis > 0:
            q.note(ds, f"land parts: GIS_AREA {gis:,.0f} km2 vs GIS_M_AREA (marine) {gis_m:,.0f} km2 "
                       f"({(1 - gis_m / gis):.1%} of polygon area is on land); not clipped here, "
                       "the unit overlay in pipeline/build clips to the EEZ x IHO sea pieces")
        q.note(ds, f"SITE_ID repeated on {int(sub['SITE_ID'].duplicated(keep=False).sum())} rows "
                   f"({sub['SITE_ID'][sub['SITE_ID'].duplicated()].nunique()} sites): parcels of one "
                   "site, not duplicates; SITE_PID is the key")
        multi = sub["ISO3"].astype(str).str.contains(";")
        q.note(ds, f"multi-country ISO3 (e.g. 'FRA;ITA;MCO'): {int(multi.sum())} rows, split to lists")
        abnj = sub["ISO3"].astype(str).str.contains("ABNJ")
        q.note(ds, f"ISO3 'ABNJ' (areas beyond national jurisdiction): {int(abnj.sum())} rows; "
                   "kept out of iso3, attrs.jurisdiction='ABNJ'")
        mab = sub["DESIG_ENG"].astype(str).str.contains("biosphere", case=False)
        if mab.any():
            q.note(ds, f"UNESCO-MAB / biosphere reserve rows: {int(mab.sum())}; "
                       "attrs.coverage_exclusion='unesco_mab'")
        notrep = sub["STATUS"] == "Not Reported"
        if notrep.any():
            q.note(ds, f"STATUS 'Not Reported': {int(notrep.sum())} rows, layer wdpa.mpa.proposed")


def run(raw_root=None) -> dict:
    src = locate(raw_root)
    poly, pt = read_raw(raw_root, src=src)
    meta = dict(COMMON_META, version=src.version, release_date=src.release_date,
                source_file=f"{src.gdb.name}: {src.poly_layer}, {src.point_layer}",
                citation=COMMON_META["citation"].format(year=(src.release_date or "")[:4], version=src.version))
    q = C.Quality()
    for ds in DATASETS:
        q.note(ds, f"source: {src.gdb.name}, layers {src.poly_layer} / {src.point_layer} (discovered)")
    notes(poly, pt, q)
    out, raw_counts = curate(poly, pt, q)
    results = []
    for ds, (kept, qd) in out.items():
        results.append(C.write_dataset(ds, kept, qd, q, raw_counts[ds]))

    def _src(d):
        return {
            "record_count": int(len(d)),
            "missing_name_count": int(d["NAME"].map(C.is_blank).sum()),
            "missing_iso3_count": int(d["ISO3"].map(C.is_blank).sum()),
            "duplicate_site_id_count": int(d["SITE_ID"].duplicated().sum()),
            "duplicate_site_pid_count": int(d["SITE_PID"].duplicated().sum()),
            "invalid_geometry_count": int((~shapely.is_valid(d.geometry.values)).sum()),
            "oecm_count": int((d["SITE_TYPE"] == "OECM").sum()),
            "proposed_count": int((d["STATUS"] == "Proposed").sum()),
        }

    source_counts = {"wdpa_polygons": _src(poly), "wdpa_points": _src(pt)}
    source_counts["wdpa_points"]["with_reported_area_count"] = int((pt["REP_AREA"] > 0).sum())
    return {"results": results, "source_counts": source_counts, "datasets": DATASETS, "meta": meta}

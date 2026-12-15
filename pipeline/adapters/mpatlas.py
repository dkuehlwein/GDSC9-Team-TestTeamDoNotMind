"""MPAtlas (2026-09-14 summary export) -> dataset `mpatlas`.

Field meaning from `READ ME.docx` and `Metadata 2026.xlsx`:
- `protection_mpaguide_level`: The MPA Guide level of protection, one of full / high /
  light / minimal / incompatible / unknown. Only implemented or actively managed zones
  get a level; designated-only zones are reported "unknown".
- `establishment_stage`: proposed/committed, designated, implemented, actively managed.
- `country` = ISO3 of the country or territory, `sovereign` = ISO3 of the sovereign.
- `zone_id` is the unique zone id (`assessment_id` is the assessment). `wdpa_pid` links
  to the WDPA parcel when there is one.

Kept: layer `MPA_zone_designated_implemented_poly`. Not kept (counted in
source_counts): proposed zones (their boundaries "must be considered estimated and are
not to be shared as official", Metadata 2026.xlsx) and the 25 zones without boundary.

Layers: full -> `mpatlas.full`, high -> `mpatlas.high`, unknown (no level yet) ->
`mpatlas.unassessed` (since 2026-12-13), light / minimal / incompatible -> `mpatlas.other`
(less protected). Since 2026-12-15 zones that share one identical polygon with a zone of a
conflicting level class (fully/highly vs lower or none) go to `mpatlas.unresolved` with their
original level kept (`mark_unresolved`).
"""
from __future__ import annotations

import json

import geopandas as gpd
import numpy as np
import pandas as pd
import pyogrio
import shapely

from . import common as C

SOURCE_ID = "mpatlas"
DATASET_ID = "mpatlas"
GDB = ("mpatlas_export_geo_w_tables_2026-09-14.gdb/"
       "mpatlas_published_summary_export_2026-09-14.gdb")
LAYER = "MPA_zone_designated_implemented_poly"
OTHER_LAYERS = ["MPA_zone_proposed_poly", "MPA_zone_proposed_point",
                "MPA_zone_designated_implemented_no_boundary"]
LEVELS = {"full", "high", "light", "minimal", "incompatible", "unknown"}
STAGES = {"proposed/committed", "designated", "implemented", "actively managed", "unknown"}
# WWF office hours 2026-11-12: fully/highly protected, less protected and unassessed apart.
# light, minimal and incompatible stay in "mpatlas.other" (less protected); a zone without a level
# ("unknown": designated only, or not rated) goes to "mpatlas.unassessed" (since 2026-12-13).
LAYER_FOR_LEVEL = {"full": "mpatlas.full", "high": "mpatlas.high", "unknown": "mpatlas.unassessed"}
# [Ours] 2026-12-15: zones in an identical-polygon group with conflicting level classes (mark_unresolved).
UNRESOLVED_LAYER = "mpatlas.unresolved"
ATTR_COLUMNS = [
    "assessment_id", "zone_id", "site_id", "wdpa_id", "wdpa_pid", "site_name", "designation", "name",
    "country", "sovereign", "zone_area", "zone_area_calc", "status", "site_status",
    "created_date", "modified_date", "affiliated_reports", "pa_type", "unprotected_water_column",
    "formally_recognized", "regulations_in_force", "establishment_stage", "proposed_date",
    "designated_date", "implemented_date", "degazetted_date", "protection_mpaguide_level",
]

DATASETS = {
    DATASET_ID: {
        "title": "MPAtlas: MPA zones assessed with The MPA Guide",
        "description": "How strongly MPA zones protect nature, rated with The MPA Guide: fully, highly, lightly or minimally protected. MPAtlas has assessed only part of the world's MPAs; elsewhere the level is not assessed.",
        "category": "protected",
        "layers": ["mpatlas.full", "mpatlas.high", "mpatlas.other", "mpatlas.unassessed", UNRESOLVED_LAYER],
        "caveats": ["mpatlas_partial_coverage", "mpatlas_unknown_level", "mpatlas_shared_zone_geometry",
                    "mpatlas_unresolved_shared_geometry",
                    "mpatlas_proposed_excluded", "licence_restricted_raw"],
    }
}
COMMON_META = {
    "source_id": SOURCE_ID,
    "source_url": "https://mpatlas.org",
    "licence": "MPAtlas Terms and Conditions (non-commercial; may be published if not downloadable, "
               "with attribution, month/year of release and a link to mpatlas.org)",
    "version": "2026-09-14",
    "release_date": "2026-09-14",
    "citation": "Marine Conservation Institute (2026). MPAtlas [On-line], September 2026. "
                "www.mpatlas.org",
}


def read_raw(raw_root=None, max_features: int | None = None) -> gpd.GeoDataFrame:
    kw = {"max_features": max_features} if max_features else {}
    return pyogrio.read_dataframe(str((raw_root or C.raw_dir()) / GDB), layer=LAYER, use_arrow=True, **kw)


def _lc(v):
    return None if C.is_blank(v) else str(v).strip().lower()


def curate(raw: pd.DataFrame, q: C.Quality, wdpa_pids: set[str] | None = None, units=None):
    rows, quarantine = [], []
    for i, rec in enumerate(raw.to_dict("records")):
        zid = rec.get("zone_id")
        if C.is_blank(zid):
            fid = f"mpatlas:row{i}"
            q.add("completeness", "missing_zone_id", "quarantined", [fid], DATASET_ID)
            quarantine.append(dict(rec, feature_id=fid, dataset_id=DATASET_ID,
                                   quarantine_reason="completeness:missing_zone_id"))
            continue
        sid = str(int(zid)) if isinstance(zid, float) and float(zid).is_integer() else str(zid)
        fid = f"mpatlas:{sid}"
        attrs = {k: rec.get(k) for k in ATTR_COLUMNS}

        name = rec.get("name")
        if C.is_blank(name):
            name = rec.get("site_name")
            if C.is_blank(name):
                name = "Unnamed MPA zone"
                q.add("completeness", "missing_name", "fixed", [fid], DATASET_ID, "filled with a placeholder name")
            else:
                q.add("completeness", "missing_name", "fixed", [fid], DATASET_ID, "from site_name")

        level = _lc(rec.get("protection_mpaguide_level"))
        if level is None:
            level = "unknown"
            q.add("completeness", "missing_protection_level", "fixed", [fid], DATASET_ID, "set to unknown")
        elif level not in LEVELS:
            q.add("referential_consistency", "unknown_protection_level", "flagged", [fid], DATASET_ID, level)
        stage = _lc(rec.get("establishment_stage"))
        if stage is None:
            q.add("completeness", "missing_establishment_stage", "flagged", [fid], DATASET_ID)
        elif stage not in STAGES:
            q.add("referential_consistency", "unknown_establishment_stage", "flagged", [fid], DATASET_ID, stage)
        if stage in ("designated", "proposed/committed") and level not in ("unknown", None):
            # README: only implemented / actively managed zones get a level
            q.add("referential_consistency", "level_on_unimplemented_zone", "flagged", [fid],
                  DATASET_ID, f"{stage} with level {level}")

        pending = None
        valid, special, unknown = C.parse_iso3_list(rec.get("country"))
        if unknown or (not valid and not special):
            sv, ss, _ = C.parse_iso3_list(rec.get("sovereign"))
            kind = "invalid_iso3" if unknown else "missing_iso3"
            cat = "referential_consistency" if unknown else "completeness"
            if sv and not valid:
                valid = sv
                q.add(cat, kind, "fixed", [fid], DATASET_ID, "from sovereign")
            elif valid or special:
                q.add(cat, kind, "fixed", [fid], DATASET_ID, f"unknown codes removed from {rec.get('country')}")
            else:
                pending = f"{cat}|{kind}|country={rec.get('country')}"
        if special:
            attrs["jurisdiction"] = special[0]

        if wdpa_pids is not None and not C.is_blank(rec.get("wdpa_pid")) \
                and str(rec["wdpa_pid"]).strip() not in wdpa_pids:
            q.add("referential_consistency", "wdpa_pid_not_in_wdpa", "flagged", [fid], DATASET_ID,
                  f"wdpa_pid {rec['wdpa_pid']}")

        valid_from = C.partial_date(rec.get("implemented_date")) or C.partial_date(rec.get("designated_date"))
        if not C.is_blank(rec.get("degazetted_date")):
            q.add("referential_consistency", "degazetted_zone", "flagged", [fid], DATASET_ID,
                  str(rec["degazetted_date"]))

        rows.append({
            "feature_id": fid, "dataset_id": DATASET_ID, "source_id": sid, "name": name,
            "category": "protected", "status": stage, "designation": rec.get("designation"),
            "iso3": valid, "protection_level": level, "valid_from": valid_from,
            "layer_id": LAYER_FOR_LEVEL.get(level, "mpatlas.other"), "geometry_kind": "polygon",
            "attrs": C.attrs_json(attrs), "site_key": rec.get("site_id"), "_iso3_pending": pending,
            "geometry": rec.get("geometry"),
        })
    gdf = gpd.GeoDataFrame(pd.DataFrame(rows), geometry="geometry", crs="EPSG:4326")
    gdf, q1 = C.clean_geometries(gdf, q)
    gdf, q2 = C.dedupe(gdf, q, ["dataset_id", "protection_level", "status", "iso3"], site_col="site_key")
    gdf = mark_unresolved(gdf, q)
    gdf, q3 = C.resolve_iso3(gdf, q, units)
    parts = [x for x in (pd.DataFrame(quarantine), q1, q2, q3) if len(x)]
    return gdf, (pd.concat(parts) if parts else pd.DataFrame())


def level_class(level: str | None) -> str:
    """S = full/high, L = light/minimal/incompatible, U = unknown (no level)."""
    if level in ("full", "high"):
        return "S"
    return "U" if level in (None, "unknown") else "L"


def shared_geometry_groups(geoms) -> list[list[int]]:
    """Positional index groups (size >= 2) of geometries that are exactly equal
    (shapely.equals: the same point set, whatever the vertex order or start point)."""
    geoms = np.asarray(geoms, dtype=object)
    polys = np.array([g is not None and not g.is_empty and g.geom_type in ("Polygon", "MultiPolygon")
                      for g in geoms])
    idx = np.flatnonzero(polys)
    if len(idx) < 2:
        return []
    sub = geoms[idx]
    a, b = shapely.STRtree(sub).query(sub, predicate="covers")
    keep = a < b
    a, b = a[keep], b[keep]
    eq = shapely.equals(sub[a], sub[b])
    parent = list(range(len(sub)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for i, j in zip(a[eq], b[eq]):
        ri, rj = find(int(i)), find(int(j))
        if ri != rj:
            parent[max(ri, rj)] = min(ri, rj)
    groups: dict[int, list[int]] = {}
    for k in range(len(sub)):
        groups.setdefault(find(k), []).append(int(idx[k]))
    return [sorted(g) for g in groups.values() if len(g) > 1]


def mark_unresolved(gdf: gpd.GeoDataFrame, q: C.Quality) -> gpd.GeoDataFrame:
    """[Ours] 2026-12-15 (scientific remediation, docs/wiki/architecture.md "MPAtlas levels"):
    zones that share one identical polygon but carry conflicting level classes (fully/highly
    vs lower or no level) cannot be placed: the source does not say which part of the shared
    shape is the no-take zone (e.g. S-H Wadden Sea zones 3859-3861, Bahía de Loreto 25-27).
    Every such record is kept with its original protection_level and provenance, moved to the
    layer `mpatlas.unresolved` and marked attrs.level_resolution = "unresolved_shared_geometry".
    Identical shapes with the same class stay as they are (dedupe handles exact copies)."""
    if gdf.empty:
        return gdf
    gdf = gdf.copy()
    pos = gdf.index
    cls = [level_class(v) for v in gdf["protection_level"]]
    groups = [g for g in shared_geometry_groups(gdf.geometry.values)
              if "S" in {cls[i] for i in g} and len({cls[i] for i in g}) > 1]
    if not groups:
        return gdf
    from pipeline.build.faces import geodesic_km2  # local: faces imports nothing from adapters
    km2 = 0.0
    for g in groups:
        fids = [gdf.at[pos[i], "feature_id"] for i in g]
        levels = [gdf.at[pos[i], "protection_level"] for i in g]
        area = geodesic_km2(gdf.geometry.values[g[0]])
        km2 += area
        q.add("referential_consistency", "unresolved_shared_geometry", "flagged", fids, DATASET_ID,
              [f"same polygon ({area:,.0f} km2) as {', '.join(x for x in fids if x != f)}; levels "
               f"{', '.join(f'{x}={lv}' for x, lv in zip(fids, levels))}: kept in mpatlas.unresolved" for f in fids])
        for i in g:
            ix = pos[i]
            attrs = json.loads(gdf.at[ix, "attrs"]) if gdf.at[ix, "attrs"] else {}
            attrs["level_resolution"] = "unresolved_shared_geometry"
            attrs["shared_geometry_with"] = [x for x in fids if x != gdf.at[ix, "feature_id"]]
            gdf.at[ix, "attrs"] = C.attrs_json(attrs)
            gdf.at[ix, "layer_id"] = UNRESOLVED_LAYER
    n = sum(len(g) for g in groups)
    q.note(DATASET_ID, f"unresolved_shared_geometry: {n} zones in {len(groups)} identical polygons with "
           f"conflicting levels (fully/highly vs lower or none), {km2:,.1f} km2 of distinct polygon area; kept "
           f"with their levels in layer {UNRESOLVED_LAYER}, counted neither as strict nor as lower (caveat "
           f"mpatlas_unresolved_shared_geometry)")
    q.stats[DATASET_ID] = {"unresolved_shared_geometry": {"records": n, "groups": len(groups),
                                                          "km2": round(km2, 3)}}
    return gdf


def run(raw_root=None, wdpa_pids: set[str] | None = None) -> dict:
    root = raw_root or C.raw_dir()
    raw = read_raw(root)
    q = C.Quality()
    counts = {LAYER: len(raw)}
    for lyr in OTHER_LAYERS:
        counts[lyr] = int(pyogrio.read_info(str(root / GDB), layer=lyr)["features"])
    q.note(DATASET_ID, f"kept layer {LAYER} ({len(raw)} zones); not kept: "
           + ", ".join(f"{k} ({v})" for k, v in counts.items() if k != LAYER)
           + " (proposed boundaries are estimates per the MPAtlas metadata; no-boundary zones have no shape)")
    q.note(DATASET_ID, f"countries (country field): {raw['country'].nunique()}; "
           f"protection levels: {raw['protection_mpaguide_level'].value_counts().to_dict()}")
    q.note(DATASET_ID, f"{int(raw['wdpa_pid'].isna().sum())} zones have no wdpa_pid (zones not in WDPA "
           "or drawn by MPAtlas)")
    gdf, qd = curate(raw, q, wdpa_pids)
    res = C.write_dataset(DATASET_ID, gdf, qd, q, len(raw))
    source_counts = {"mpatlas": {"record_count": len(raw), "layers": counts,
                                 "country_count": int(raw["country"].nunique())}}
    return {"results": [res], "source_counts": source_counts, "datasets": DATASETS, "meta": COMMON_META}

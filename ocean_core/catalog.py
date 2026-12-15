"""Datasets, quality reports and the starter-compatible summaries, from release/."""
from __future__ import annotations

import json
import threading
from collections import defaultdict

import pyarrow.parquet as pq

from .errors import NotFound
from .release import Release

WDPA_DATASETS = ("wdpa-mpa", "wdpa-oecm")
LEGACY_DATASET = {"wdpa-mpa": "WDPA", "wdpa-oecm": "WDPA", "ebsa": "EBSA", "imma": "IMMA", "kba": "KBA",
                  "isra": "ISRA", "gfw": "GFW", "mpatlas": "MPATLAS"}
REGION_TYPE = {"protected": "protected_area", "important": "important_area", "pressure": "pressure"}
STARTER_SOURCES = ("wdpa_polygons", "wdpa_points", "ebsa", "imma")
AREA_KEYS = ("area_km2", "GIS_M_AREA", "REP_M_AREA", "gis_m_area", "rep_m_area", "GIS_AREA", "REP_AREA")


def list_datasets(rel: Release) -> dict:
    return {"release": rel.release_id, "datasets": rel.datasets,
            "layers": [l.row | {"layer_id": l.layer_id} for l in rel.layers.values()]}


def get_dataset(rel: Release, dataset_id: str) -> dict:
    d = rel.datasets_by_id.get(dataset_id)
    if d is None:
        raise NotFound(f"Unknown dataset '{dataset_id}'", hint="See GET /api/datasets.", code="dataset_not_found")
    return d


def available_dataset_ids(rel: Release) -> list[str]:
    return [d["dataset_id"] for d in rel.datasets if d.get("status") == "available"]


def important_dataset_ids(rel: Release) -> list[str]:
    """Important-area datasets that are released now (feeds pct_important_protected and help).

    Prefer the dataset's own `category`; fall back to whether any of its layers is an
    `important` layer (so a release that tags layers but not datasets still works)."""
    out = []
    for d in rel.datasets:
        if d.get("status") not in (None, "available"):
            continue
        ds_id = d["dataset_id"]
        is_important = d.get("category") == "important"
        if not is_important:
            is_important = any(rel.layers.get(l) and rel.layers[l].category == "important"
                               for l in (d.get("layers") or []))
        if is_important and d.get("status") == "available":
            out.append(ds_id)
    return out


# -- STAC (derived at load time; release/ ships no stac/ folder) -------------
def _bbox_geom_list(rel: Release) -> list[float]:
    return [-180.0, -90.0, 180.0, 90.0]


def stac_catalog(rel: Release, base: str = "") -> dict:
    """Minimal STAC 1.0 Catalog built from datasets.json, one child Collection per
    available dataset. The release ships no stac/ folder, so this is derived."""
    base = base.rstrip("/")
    links = [{"rel": "self", "href": f"{base}/stac/catalog.json", "type": "application/json"},
             {"rel": "root", "href": f"{base}/stac/catalog.json", "type": "application/json"}]
    for ds in available_dataset_ids(rel):
        links.append({"rel": "child", "href": f"{base}/stac/collections/{ds}.json",
                      "type": "application/json", "title": (rel.datasets_by_id.get(ds) or {}).get("title")})
    return {"type": "Catalog", "stac_version": "1.0.0", "id": "ocean-protection-gaps",
            "title": "Ocean Protection Gaps", "description":
            "Versioned release of ocean protection and important-area datasets.", "links": links}


def stac_collection(rel: Release, dataset_id: str, base: str = "") -> dict:
    d = rel.datasets_by_id.get(dataset_id)
    if d is None or d.get("status") != "available":
        raise NotFound(f"No STAC collection for '{dataset_id}'",
                       hint="GET /stac/catalog.json lists the collections.", code="collection_not_found")
    base = base.rstrip("/")
    return {"type": "Collection", "stac_version": "1.0.0", "id": dataset_id,
            "title": d.get("title"), "description": d.get("title") or dataset_id,
            "license": "various", "keywords": d.get("caveats") or [],
            "extent": {"spatial": {"bbox": [_bbox_geom_list(rel)]},
                       "temporal": {"interval": [[None, None]]}},
            "providers": [{"name": d.get("source_id") or dataset_id, "url": d.get("source_url"),
                           "roles": ["producer"]}],
            "summaries": {"version": [d.get("version")] if d.get("version") else [],
                          "release": [rel.release_id]},
            "links": [{"rel": "root", "href": f"{base}/stac/catalog.json", "type": "application/json"},
                      {"rel": "parent", "href": f"{base}/stac/catalog.json", "type": "application/json"},
                      {"rel": "self", "href": f"{base}/stac/collections/{dataset_id}.json",
                       "type": "application/json"}]}


# -- caveat groups + help strings --------------------------------------------
def caveat_groups(rel: Release) -> dict:
    """GET /api/caveats payload: the {code: text} map plus `groups` (codes grouped by the
    dataset that carries them) and `high_impact` (caveats that change the headline number).
    Dates inside texts are already ISO YYYY-MM-DD in the release."""
    from .indicators import DEFAULT_CAVEATS
    texts = DEFAULT_CAVEATS | rel.caveats
    groups: dict[str, list[str]] = {}
    for d in rel.datasets:
        codes = [c for c in (d.get("caveats") or []) if c in texts]
        if codes:
            groups[d["dataset_id"]] = codes
    grouped = {c for codes in groups.values() for c in codes}
    groups["general"] = [c for c in texts if c not in grouped]
    # Caveats that change how the headline reads and must travel with any top-line number.
    high_impact = [c for c in (
        "mpatlas_partial_coverage", "mpatlas_unresolved_shared_geometry", "ebsa_no_iso3", "ebsa_high_seas", "imma_high_seas",
        "imma_not_protected_status", "kba_land_clip", "kba_not_protected_status", "isra_buffers_excluded", "isra_inland_clip", "important_areas_partial", "proposed_excluded",
        "wdpa_proposed_excluded_by_default", "indicative_only", "pressure_not_available_yet",
    ) if c in texts]
    return {"release": rel.release_id, "caveats": texts, "groups": groups, "high_impact": high_impact}


def _important_definition(rel: Release, imp: list[str]) -> str:
    """'Important areas are EBSA, IMMA and KBA (...)', from what the release actually holds."""
    names = [d.upper() for d in imp] or ["none yet"]
    listed = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
    from .glossary import _named
    text = f"Important areas are {listed}."
    if "kba" in imp:
        text += " KBAs also cover land: only their part at sea is used."
    upcoming = [d for d in rel.datasets if d.get("status") == "upcoming" and d.get("category") == "important"]
    if upcoming:
        text += " Added when released: " + ", ".join(
            _named(d) for d in upcoming) + "."
    return text


def help_strings(rel: Release) -> dict:
    """GET /api/help: one source for the UI's help text so the UI and the docs agree.
    Upload limits come from ocean_core.uploads; the important datasets are the ones
    actually released now (so the definitions update as datasets land)."""
    from .uploads import ALLOWED_EXTENSIONS, MAX_BYTES, MAX_FEATURES
    imp = important_dataset_ids(rel)
    imp_titles = [(rel.datasets_by_id.get(d) or {}).get("title", d) for d in imp]
    return {
        "release": rel.release_id,
        "upload": {
            "max_bytes": MAX_BYTES,
            "max_mb": MAX_BYTES // (1024 * 1024),
            "max_features": MAX_FEATURES,
            "formats": ["GeoJSON"],
            "extensions": list(ALLOWED_EXTENSIONS),
            "text": (f"Upload a GeoJSON FeatureCollection (EPSG:4326), up to "
                     f"{MAX_BYTES // (1024 * 1024)} MB and {MAX_FEATURES:,} features. "
                     "Uploads are private to you and expire after 24 hours."),
        },
        "indicators": {
            "pct_protected": "Share of ocean area inside a designated MPA or OECM (proposed sites excluded by default).",
            "pct_highly_protected": "Share of the sea area that MPAtlas records as fully or highly protected; "
                                    "data_coverage is the share of recorded protection whose level is known.",
            "pct_important_protected": ("Share of important-area ("
                                        + " + ".join(d.upper() for d in imp)
                                        + ") inside a protected area."),
            "pressure_level": ("Fishing pressure: AIS-tracked fishing hours per km2 per year (Global Fishing Watch), "
                               "with a level from low to very high; 'not available yet' in releases without GFW data."
                               if rel.unit_pressure is None else
                               "Fishing pressure: AIS-tracked fishing hours per km2 per year (Global Fishing Watch, "
                               "mean over the release window), with a level from low to very high. Untracked "
                               "fishing (vessels without AIS) is missing, so low values are not proof of no fishing."),
        },
        "important_datasets": imp,
        "important_dataset_titles": imp_titles,
        "important_areas": [d.upper() for d in imp],
        "definitions": {"important_areas": _important_definition(rel, imp)},
        "banner": ("A missing protection status does not mean an area is not important. Figures are "
                   "indicative only and not a recommendation to protect any area."),
        # Week-4 item 1: one glossary for the UI, REST, MCP (get_glossary) and /llms.txt.
        "glossary": _glossary(rel),
        # Eval 2026-12-02 #5: task guides naming the real UI controls (also MCP get_how_to, the chat).
        "how_to": _how_to(),
    }


def _how_to() -> list[dict]:
    from .howto import how_to
    return how_to()


def _glossary(rel: Release) -> list[dict]:
    from .glossary import glossary
    return glossary(rel)


def quality_reports(rel: Release, dataset: str | None = None) -> dict:
    if dataset:
        if dataset not in rel.quality:
            raise NotFound(f"No quality report for '{dataset}'",
                           hint=f"Reports exist for: {', '.join(rel.quality) or 'none'}", code="quality_not_found")
        reports = [rel.quality[dataset]]
    else:
        reports = list(rel.quality.values())
    return {"release": rel.release_id, "reports": reports}


# -- compat (starter shapes) ------------------------------------------------
_compat_lock = threading.Lock()


def _area_from_attrs(attrs: str | None) -> float:
    if not attrs:
        return 0.0
    try:
        a = json.loads(attrs)
    except (TypeError, ValueError):
        return 0.0
    for k in AREA_KEYS:
        v = a.get(k) if isinstance(a, dict) else None
        if isinstance(v, (int, float)):
            return float(v)
    return 0.0


def _wdpa_country_stats(rel: Release) -> dict:
    """{iso3: [count, area_km2]} over all WDPA records; computed once, then cached."""
    cached = getattr(rel, "_wdpa_stats", None)
    if cached is not None:
        return cached
    with _compat_lock:
        if getattr(rel, "_wdpa_stats", None) is None:
            stats: dict[str, list] = defaultdict(lambda: [0, 0.0])
            for ds in WDPA_DATASETS:
                p = rel.feature_table_path(ds)
                if p is None:
                    continue
                try:
                    cols = [c for c in ("iso3", "attrs", "area_km2") if c in pq.read_schema(p).names]
                    if "iso3" not in cols:
                        continue
                    t = pq.read_table(p, columns=cols).to_pydict()
                except Exception:  # noqa: BLE001 - unreadable table: skip it, never 500
                    continue
                areas = t.get("area_km2") or [None] * len(t["iso3"])
                attrs = t.get("attrs") or [None] * len(t["iso3"])
                for iso, area, at in zip(t["iso3"], areas, attrs):
                    a = float(area) if isinstance(area, (int, float)) else _area_from_attrs(at)
                    if isinstance(iso, str):
                        iso = [c for c in iso.replace(",", ";").split(";")]
                    for code in iso or []:
                        code = (code or "").strip().upper()
                        if code:
                            stats[code][0] += 1
                            stats[code][1] += a
            rel._wdpa_stats = dict(stats)
    return rel._wdpa_stats


def compat_countries(rel: Release) -> dict:
    stats = _wdpa_country_stats(rel)
    if stats:
        return {"countries": sorted(stats)}
    return {"countries": sorted({p.iso3 for p in rel.places.values() if p.kind == "country" and p.iso3})}


def compat_country_summary(rel: Release, iso3: str) -> dict | None:
    iso3 = iso3.upper()
    s = _wdpa_country_stats(rel).get(iso3)
    if s is None:
        return None
    return {"iso3": iso3, "protected_area_count": int(s[0]), "total_area_km2": round(float(s[1]), 2)}


def _int(v) -> int | None:
    return v if isinstance(v, int) and not isinstance(v, bool) else None


def _source_counts(rel: Release) -> dict[str, int]:
    sc = rel.source_counts if isinstance(rel.source_counts, dict) else {}
    src = sc.get("sources", sc)
    src = src if isinstance(src, dict) else {}
    out = {k: v for k, v in src.items() if _int(v) is not None}
    if not out:  # fall back to datasets.json raw counts
        for d in rel.datasets:
            if _int(d.get("raw_count")) is not None:
                out[d["dataset_id"]] = d["raw_count"]
    return out


def generated_at(rel: Release) -> str | None:
    sc = rel.source_counts if isinstance(rel.source_counts, dict) else {}
    v = sc.get("generated_at") or rel.manifest.get("created")
    return str(v) if v else None


def compat_stats_summary(rel: Release) -> dict:
    """Starter shape. The four starter sources are always present; a source not yet
    released (imma before 11-14) is 0, since these are raw record counts."""
    cached = rel.__dict__.get("_stats_summary")
    if cached is not None:
        return cached
    counts = _source_counts(rel)
    sc = rel.source_counts if isinstance(rel.source_counts, dict) else {}
    total = _int(sc.get("total_record_count"))
    if total is None:
        total = sum(counts.values())
    sources = {k: counts.get(k, 0) for k in STARTER_SOURCES}
    sources.update({k: v for k, v in counts.items() if k not in sources})  # later datasets (A-39)
    out = {"generated_at": generated_at(rel), "total_record_count": int(total), "sources": sources,
           "country_count": len(compat_countries(rel)["countries"])}
    rel.__dict__["_stats_summary"] = out
    return out


def _cat_count(rep: dict, cat: str, sub: str | None = None) -> int:
    cats = rep.get("categories") if isinstance(rep, dict) else None
    c = (cats or {}).get(cat) if isinstance(cats, dict) else None
    if not isinstance(c, dict):
        return 0
    by = c.get("by_check")
    if sub and isinstance(by, dict) and _int(by.get(sub)) is not None:
        return by[sub]
    return _int(c.get("count")) or 0


def compat_quality_report(rel: Release) -> dict:
    cached = rel.__dict__.get("_quality_report")
    if cached is not None:
        return cached
    reps = list(rel.quality.values())
    out = {"generated_at": generated_at(rel),
           "duplicate_record_count": sum(_cat_count(r, "uniqueness") for r in reps),
           "invalid_geometry_count": sum(_cat_count(r, "outliers", "invalid_geometry") for r in reps),
           "missing_required_field_count": sum(_cat_count(r, "completeness") for r in reps),
           "expected_record_count": compat_stats_summary(rel)["total_record_count"]}
    rel.__dict__["_quality_report"] = out
    return out


def _bbox_geometry(b):
    if not b or len(b) != 4:
        return None
    minx, miny, maxx, maxy = b

    def ring(x0, x1):
        return [[[x0, miny], [x1, miny], [x1, maxy], [x0, maxy], [x0, miny]]]

    if minx > maxx:  # crosses the antimeridian
        return {"type": "MultiPolygon", "coordinates": [ring(minx, 180.0), ring(-180.0, maxx)]}
    return {"type": "Polygon", "coordinates": ring(minx, maxx)}


def compat_regions(rel: Release, dataset: str | None = None, limit: int = 300) -> dict:
    """Starter /regions: a FeatureCollection. The server holds no geometry, so each
    feature is its bounding box (`geometry_kind: bbox`); the real shapes are in /tiles."""
    cache = rel.__dict__.setdefault("_regions_cache", {})
    key = (dataset or "").upper(), limit
    if key in cache:
        return cache[key]
    wanted = [ds for ds in rel.datasets_by_id if rel.feature_table_path(ds)]
    if dataset:
        d = dataset.upper()
        wanted = [ds for ds in wanted if LEGACY_DATASET.get(ds, ds.upper()) == d or ds.upper() == d]
    rows = []
    for ds in wanted:
        p = rel.feature_table_path(ds)
        names = pq.read_schema(p).names
        cols = [c for c in ("feature_id", "dataset_id", "name", "category", "iso3", "bbox", "attrs", "area_km2")
                if c in names]
        rows.extend(pq.read_table(p, columns=cols).to_pylist())
    if len(rows) > limit:  # deterministic, evenly spread sample
        step = len(rows) / limit
        rows = [rows[int(i * step)] for i in range(limit)]
    feats = []
    for r in rows:
        ds = r.get("dataset_id") or ""
        area = r.get("area_km2")
        feats.append({"type": "Feature", "geometry": _bbox_geometry(r.get("bbox")), "properties": {
            "region_id": r.get("feature_id"), "source_id": (r.get("feature_id") or "").split(":", 1)[-1],
            "name": r.get("name"), "region_type": REGION_TYPE.get(r.get("category"), r.get("category")),
            "dataset": LEGACY_DATASET.get(ds, ds.upper()), "dataset_id": ds,
            "iso3": ";".join(r.get("iso3") or []) or None,
            "area_km2": round(area if isinstance(area, (int, float)) else _area_from_attrs(r.get("attrs")), 3),
            "geometry_kind": "bbox"}})
    fc = {"type": "FeatureCollection", "features": feats}
    if len(cache) > 32:
        cache.clear()
    cache[key] = fc
    return fc

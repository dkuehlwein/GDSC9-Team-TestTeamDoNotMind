"""Gap status per important site (sites.parquet), filtered to a scope.

sites.parquet has no unit_ids in contract v1, so a site is matched to a scope by ISO3
(countries, regions) and by bbox (EEZs, seas, high seas). If the pipeline adds a
`unit_ids` column, it is used instead and matching becomes exact.
"""
from __future__ import annotations

from .errors import InvalidParameter
from .places import resolve_scope, split_ids
from .release import (GAP_MAX_SHARE, MPATLAS_LEVELS, WELL_PROTECTED_MIN_SHARE, Release, is_gap,
                      mpatlas_level)

ISO_KINDS = {"country", "region", "subregion"}
MAX_LIMIT = 500


def _lon_ranges(b):
    minx, maxx = b[0], b[2]
    return [(minx, 180.0), (-180.0, maxx)] if minx > maxx else [(minx, maxx)]


def bbox_intersects(a, b) -> bool:
    if not a or not b:
        return False
    if a[1] > b[3] or b[1] > a[3]:
        return False
    return any(x0 <= y1 and y0 <= x1 for x0, x1 in _lon_ranges(a) for y0, y1 in _lon_ranges(b))


def _scope_codes(rel: Release, places, units, include_territories) -> set[str]:
    codes: set[str] = set()
    for p in places:
        if p.kind == "country" and p.iso3:
            codes.add(p.iso3)
            if include_territories:
                for u in p.unit_ids:
                    un = rel.units.get(u)
                    if un and un.sovereigns == [p.iso3]:
                        codes.update(un.territories)
    if not codes or any(p.kind != "country" for p in places):
        for u in units:
            codes.update(rel.units[u].territories or rel.units[u].sovereigns)
    return codes


def get_site(rel: Release, dataset: str, site_id: str) -> dict:
    """One important-area site by dataset + id (contract item 3). Accepts dataset ids
    (`ebsa`) and layer ids; the site id is the id the vector tiles carry (feature_id)."""
    from .errors import NotFound
    # Map a layer id to its dataset id so both forms work.
    ds = dataset
    lay = rel.layers.get(dataset)
    if lay is not None and lay.dataset_id:
        ds = lay.dataset_id
    wanted = str(site_id)
    for s in rel.sites:
        if s.get("dataset_id") != ds and s.get("layer_id") != dataset:
            continue
        fid = s.get("feature_id")
        if fid == wanted or fid == f"{ds}:{wanted}" or str(fid).split(":", 1)[-1] == wanted:
            places = [{"id": rel.places[p].place_id, "name": rel.places[p].name}
                      for p in _site_place_ids(rel, s)]
            out = {"dataset": s.get("dataset_id"), "id": fid, "name": s.get("name"),
                   "area_km2": s.get("area_km2"), "bbox": s.get("bbox"),
                   "protected_share": s.get("protected_share"), "is_gap": s.get("is_gap"),
                   **_mpatlas_fields(s),
                   "fishing_hours": s.get("fishing_hours"), "fishing_intensity": s.get("fishing_intensity"),
                   "places": places, "release": rel.release_id}
            for k in ("designation", "iucn_cat", "status"):
                if s.get(k) is not None:
                    out[k] = s.get(k)
            return out
    # Week-4 item 3: an MPA/OECM (found with search_sites) opens the same site card.
    from .site_search import protected_site
    hit = protected_site(rel, dataset, site_id)
    if hit is not None:
        return hit
    # Seamounts and vent fields (v2 tables): same site card, ?site= link and species lookup.
    if dataset in ("seamounts", "vents", "seamount", "vent"):
        from .v2 import deep_sea_site
        try:
            hit = deep_sea_site(dataset, site_id, rel=rel)
        except Exception:  # noqa: BLE001 - no v2 release: treat as not found
            hit = None
        if hit is not None:
            return hit
    raise NotFound(f"Site '{site_id}' not found in dataset '{dataset}'",
                   hint="Site ids are the feature_id the vector tiles carry; see GET /api/gaps.",
                   code="site_not_found")


def _site_place_ids(rel: Release, site: dict) -> list[str]:
    """Country place ids a site overlaps, from its unit_ids (preferred) or its ISO3 list."""
    ids: list[str] = []
    for u in site.get("unit_ids") or []:
        un = rel.units.get(int(u)) if isinstance(u, (int, str)) and str(u).isdigit() else None
        if un:
            for iso in (un.territories or un.sovereigns):
                pid = f"country:{iso}"
                if pid in rel.places and pid not in ids:
                    ids.append(pid)
    if not ids:
        for iso in site.get("iso3") or []:
            pid = f"country:{iso}"
            if pid in rel.places and pid not in ids:
                ids.append(pid)
    return ids


def get_gaps(rel: Release, place_ids, dataset: str | None = None, include_territories: bool = True,
             only_gaps: bool = False, limit: int = 50, offset: int = 0, max_share: float | None = None,
             level: str | None = None, well_min_share: float | None = None, _rows: list | None = None,
             include_disputed: bool = False) -> dict:
    """max_share: a site is a gap when its protected_share is below it. Default GAP_MAX_SHARE
    (0.001), Tutorial 3's "no overlap" rule with our sliver tolerance; e.g. 0.3 = under 30% protected.
    level: keep only sites at this MPAtlas level (well_protected, not_well_protected,
    partly_assessed, not_assessed); well_min_share: the well-protected threshold (default 0.3)."""
    if limit < 1 or limit > MAX_LIMIT or offset < 0:
        raise InvalidParameter(f"limit must be 1..{MAX_LIMIT} and offset >= 0", hint="Page with offset=next_offset.")
    if max_share is not None and not (0 < max_share <= 1):
        raise InvalidParameter("max_share must be above 0 and at most 1",
                               hint="Use 0.001 for the Tutorial 3 no-overlap rule, 0.3 for under 30% protected.")
    threshold = GAP_MAX_SHARE if max_share is None else float(max_share)
    custom = threshold != GAP_MAX_SHARE
    levels = _check_levels(level)
    wp = _check_well_share(well_min_share)
    wp_custom = wp != WELL_PROTECTED_MIN_SHARE
    places, units = resolve_scope(rel, place_ids, include_territories, include_disputed)
    datasets = set(split_ids(dataset)) if dataset else None
    if datasets:
        known = {s.get("dataset_id") for s in rel.sites} | set(rel.datasets_by_id)
        unknown = datasets - known
        if unknown:
            raise InvalidParameter(f"Unknown dataset(s): {', '.join(sorted(unknown))}",
                                   hint="See GET /api/datasets for dataset ids.", code="unknown_dataset")
    unitset = set(units)
    codes = _scope_codes(rel, places, units, include_territories)
    bboxes = [p.bbox for p in places if p.bbox]
    iso_only = all(p.kind in ISO_KINDS for p in places)
    has_high_seas = any(rel.units[u].is_high_seas for u in units)
    exact = bool(rel.sites) and "unit_ids" in rel.sites[0]

    rows = []
    for s in rel.sites:
        if datasets and s.get("dataset_id") not in datasets:
            continue
        if custom:
            # Same site, gap flag under the requested rule (copy: rel.sites is shared).
            s = {**s, "is_gap": is_gap(s.get("protected_share"), s.get("is_gap"), threshold)}
        if wp_custom:
            s = {**s, **mpatlas_level(s, wp)}
        if only_gaps and not s.get("is_gap"):
            continue
        if exact:
            ok = bool(unitset.intersection(s.get("unit_ids") or []))
        else:
            iso = set(s.get("iso3") or [])
            in_box = any(bbox_intersects(s.get("bbox"), b) for b in bboxes)
            ok = (bool(iso & codes) and (iso_only or in_box)) or (not iso and in_box and (has_high_seas or not iso_only))
        if ok:
            rows.append(s)
    # level_counts cover the whole scope; level= only filters the listed sites (see mcp_server.py).
    level_counts = {lv: sum(1 for s in rows if s.get("mpatlas_level") == lv) for lv in MPATLAS_LEVELS}
    if levels:
        rows = [s for s in rows if s.get("mpatlas_level") in levels]
    if levels:  # MPAtlas level lists: best protected first
        rows.sort(key=lambda s: (-(s.get("highly_protected_share") or 0.0), -(s.get("area_km2") or 0.0)))
    else:
        rows.sort(key=lambda s: (not s.get("is_gap"), s.get("protected_share") or 0.0, -(s.get("area_km2") or 0.0)))
    if _rows is not None:
        _rows.extend(rows)
    page = rows[offset:offset + limit]
    nxt = offset + limit if offset + limit < len(rows) else None
    return {"scope": {"place_ids": [p.place_id for p in places], "include_territories": include_territories,
                      "include_disputed": include_disputed},
            "release": rel.release_id, "dataset": sorted(datasets) if datasets else None,
            "match_method": "unit_ids" if exact else "iso3+bbox (approximate)",
            "gap_rule": f"protected_share < {threshold:g}", "max_share": threshold,
            "total": len(rows), "gap_count": sum(1 for s in rows if s.get("is_gap")),
            "well_protected_rule": _well_rule(wp), "well_min_share": wp,
            "level_counts": level_counts,
            "limit": limit, "offset": offset, "next_offset": nxt, "sites": page}


# -- MPAtlas protection level (week-4 item 5) -------------------------------------------------

def _well_rule(min_share: float) -> str:
    return f"highly_protected_share >= {min_share:g} (MPAtlas fully/highly protected)"


def _mpatlas_fields(s: dict) -> dict:
    return {k: s.get(k) for k in ("highly_protected_km2", "highly_protected_share", "mpatlas_coverage",
                                  "mpatlas_level", "well_protected")}


def _check_levels(level) -> set[str] | None:
    levels = set(split_ids(level)) if level else None
    if levels and levels - set(MPATLAS_LEVELS):
        raise InvalidParameter(f"Unknown level(s): {', '.join(sorted(levels - set(MPATLAS_LEVELS)))}",
                               hint=f"Use one of: {', '.join(MPATLAS_LEVELS)}.", code="unknown_level")
    return levels


def _check_well_share(well_min_share) -> float:
    if well_min_share is None:
        return WELL_PROTECTED_MIN_SHARE
    if not (0 < well_min_share <= 1):
        raise InvalidParameter("well_min_share must be above 0 and at most 1",
                               hint="Default 0.3: at least 30% of the site MPAtlas fully/highly protected.")
    return float(well_min_share)


def well_protected(rel: Release, place_ids=None, dataset: str | None = None, include_territories: bool = True,
                   well_min_share: float | None = None, include_disputed: bool = False) -> dict:
    """Feature ids per MPAtlas level, for the map's "well protected" view (it filters the existing
    important-area tiles by feature_id), plus counts. place_ids default: the world."""
    rows: list[dict] = []
    res = get_gaps(rel, place_ids or ["world"], dataset, include_territories, limit=1,
                   well_min_share=well_min_share, _rows=rows, include_disputed=include_disputed)
    ids: dict[str, list[str]] = {lv: [] for lv in MPATLAS_LEVELS}
    for s in rows:
        ids[s.get("mpatlas_level") or "not_assessed"].append(str(s.get("feature_id")))
    return {"scope": res["scope"], "release": rel.release_id, "dataset": res["dataset"],
            "well_protected_rule": res["well_protected_rule"], "well_min_share": res["well_min_share"],
            "total": res["total"], "level_counts": res["level_counts"],
            "feature_ids": {lv: ids[lv] for lv in ("well_protected", "not_well_protected", "partly_assessed", "not_assessed")},
            "caveats": ["indicative_only", "mpatlas_partial_coverage", "well_protected_whole_site"]}

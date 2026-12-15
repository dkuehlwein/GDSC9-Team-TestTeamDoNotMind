"""Indicator maths over atomic units and faces (plan.md "Atomic units", "Indicators").

Every scope is a de-duplicated set of unit ids. For a scope we sum face areas per layer
bitmask once, then each indicator is a filter on that small {mask: km2} dict:

  pct_protected           = area(any protected layer) / area(scope units)
  pct_highly_protected    = area(MPAtlas full/high faces) / area(scope units): one denominator; each
                            face has a best MPAtlas level s > r (unresolved) > l > u > n and lies in or
                            out of WDPA protection (strict_breakdown, 10 cells). data_coverage = share of
                            recorded protection whose level is resolved (s or l).
  pct_important_protected = area(important & protected) / area(important)
  pressure_level          = fishing hours per km2 per year (GFW, ADR 0006) over the scope, with a level
                            (low..very_high) from the release's area-weighted thresholds and the share
                            of the fishing inside protected / highly protected layers.
                            not_available_yet when the release has no pressure tables.

A missing value is None with a status, never 0.
"""
from __future__ import annotations

from collections import defaultdict

from .errors import InvalidParameter
from .places import disputed_status, is_disputed, place_units, resolve_scope, split_ids
from .release import Release

METHOD = "atomic-units-geodesic"

DEFAULT_PROTECTED = ("wdpa.mpa.designated", "wdpa.oecm")
DEFAULT_HIGHLY = ("mpatlas.full", "mpatlas.high")
# Every important-area layer; known() keeps only the ones the release has (ISRA since release 2026-12-05.1).
DEFAULT_IMPORTANT = ("ebsa", "imma", "kba", "isra")
HIGHLY_CANDIDATES = {"mpatlas.full", "mpatlas.high"}

INDICATORS = ("pct_protected", "pct_highly_protected", "pct_important_protected", "pressure_level")

DEFAULT_CAVEATS = {
    "indicative_only": "Indicative figures computed from the hackathon release; not official statistics.",
    "proposed_excluded": "Proposed sites are left out of protected area unless the wdpa.mpa.proposed layer is selected.",
    "overlaps_counted_once": "Overlapping protected areas (e.g. an MPA and an OECM) are counted once.",
    "mpatlas_partial_coverage": "MPAtlas has rated the level of only part of the protection recorded here; the rest has no known level, so the strict share counts only what is confirmed (see data_coverage).",
    "strict_known_level_share": "data_coverage is the share of recorded protection (WDPA or MPAtlas) whose MPAtlas level is known; the strict share itself is over the whole scope area.",
    "mpatlas_unresolved_shared_geometry": "Some MPAtlas zones share one identical shape but carry conflicting levels (e.g. a no-take zone drawn with its whole park's boundary). That area is 'unresolved': not counted as strict, reported apart (share_unresolved, unresolved_records).",
    "mpatlas_strict_outside_wdpa": "MPAtlas records fully or highly protected zones here that the WDPA does not contain (e.g. a network the WDPA has not added yet). The two sources are measured independently; neither is capped at the other.",
    "no_protection_recorded": "No protected area is recorded in WDPA or MPAtlas in this scope. That is the absence of a record, not proof that no protection exists.",
    "no_important_areas_in_scope": "No important-area site (EBSA, IMMA or KBA) overlaps this scope, so the share cannot be computed.",
    "pressure_not_available_yet": "This release has no Global Fishing Watch pressure data yet.",
    "gfw_ais_coverage": "Fishing effort comes from AIS vessel tracking; most small vessels carry no AIS, so a low value can mean untracked fishing, not no fishing.",
    "gfw_no_fishing_recorded": "No AIS-tracked fishing was recorded in this scope over the window; the shares inside protected areas cannot be computed.",
    "empty_scope": "The scope contains no ocean area in this release.",
    "joint_zones_included": "Joint regimes count fully for every sovereign that shares them.",
    "disputed_excluded": "Waters claimed by more than one country (e.g. Falklands / Malvinas, Kuril Islands) are left out of country figures until there is an agreed convention.",
    "disputed_included": "Disputed waters are included and count fully for every country that claims them.",
    "disputed_only_waters": "All of this place's waters are claimed by another country too; they are counted here and also for the other claimant.",
}

# Week-4 items 5-7 (well protected sites, overlaps); kept apart to ease merges.
DEFAULT_CAVEATS.update({
    "well_protected_whole_site": "Well protected = MPAtlas rates at least 30% of the WHOLE site fully or highly protected (our threshold). Where a site's protected parts have no known MPAtlas level it is 'partly assessed' or 'not assessed', not unprotected.",
    "overlap_from_faces": "Overlap areas are sums of map pieces that lie in several layers at once; overlapping sites of the same type count once.",
    "no_overlap_layers_in_scope": "None of the chosen layers lies in this scope, so there is no overlap to measure (null, not 0).",
    "overlap_needs_two_types": "This release has fewer than two important-area types, so no overlap can be measured yet.",
    "overlap_by_category": "The chosen layers span several categories, so the overlap is between categories (any chosen layer of each).",
})

DEFINITIONS = {
    "pct_protected": {
        "title": "% of ocean area protected",
        "formula": "area(scope ∩ any protected layer) / area(scope)",
        "default_layers": list(DEFAULT_PROTECTED),
        "notes": "MPAs with status designated plus OECMs; proposed sites excluded by default. Overlaps counted once. "
                 "`share_mpa`, `share_oecm` and `share_mpa_and_oecm` report MPAs and OECMs apart (shares of the scope "
                 "area; the overlap is counted once in the total). Country scopes leave out disputed waters unless "
                 "include_disputed=true.",
    },
    "pct_highly_protected": {
        "title": "% highly or fully protected",
        "formula": "area(scope ∩ MPAtlas full/high, inside or outside WDPA) / area(scope)",
        "default_layers": list(DEFAULT_HIGHLY),
        "notes": "Uses MPAtlas MPA Guide levels over ONE denominator, the scope's sea area (since release "
                 "2026-12-15.1; before, a country proxy chose an 'assessed' denominator). Each spot counts once at "
                 "its best level: fully/highly > unresolved (MPAtlas zones sharing one identical shape with "
                 "conflicting levels, so the strict part cannot be placed) > less protected (lightly, minimally, "
                 "incompatible) > MPAtlas zone with no level > no MPAtlas record. `breakdown` gives the 10 cells in "
                 "km2 (wdpa_* inside WDPA designated MPAs or OECMs, other_* outside; _s/_r/_l/_u/_n the levels); "
                 "they add up to the scope area. Unresolved area is never counted as strict: see "
                 "`share_unresolved`, `unresolved_km2`, `unresolved_records`. `share_less_protected` and "
                 "`share_unassessed` are shares of the same scope area. `data_coverage` = share of the recorded "
                 "protection (WDPA or any MPAtlas zone) whose level is resolved (fully/highly or less protected); "
                 "status ok when >= 0.999, partial below, not_assessed (null) when protection is recorded but none "
                 "has a resolved level; with no protection recorded in either source the value is 0 (status ok, "
                 "caveat no_protection_recorded: no record, not proven absent). MPAtlas and WDPA are measured "
                 "independently: MPAtlas can record strict zones WDPA lacks (other_s), so pct_highly_protected can "
                 "exceed pct_protected.",
    },
    "pct_important_protected": {
        "title": "% of important areas protected",
        "formula": "area(scope ∩ important ∩ protected) / area(scope ∩ important)",
        "default_layers": list(DEFAULT_IMPORTANT),  # the computed set is these, minus any not released yet
        "notes": "Important areas are EBSAs, IMMAs, KBAs and ISRAs (KBAs and ISRAs: marine part only). Site-level gap status: GET /api/gaps.",
    },
    "pressure_level": {
        "title": "Pressure level",
        "formula": "fishing hours per year in scope / area(scope), in hours per km2 per year",
        "default_layers": [],
        "unit": "hours/km2/year",
        "notes": "Global Fishing Watch AIS apparent fishing effort, mean per year over the release's window "
                 "(pressure_meta.json). `level` is low / medium / high / very_high by area-weighted quantiles of "
                 "per-unit intensity (very_high = the most intensely fished 10% of the ocean area). "
                 "`share_in_protected` and `share_in_highly_protected` are the shares of the scope's fishing hours "
                 "inside the selected protected and MPAtlas full/high layers. Untracked (non-AIS) fishing is missing.",
    },
}

STATUSES = {
    "ok": "Value computed over the whole scope (for pct_highly_protected: the level of at least 99.9% of the recorded protection is known).",
    "partial": "Value computed, but part of the inputs is unknown; see data_coverage (for pct_highly_protected: the share of recorded protection with a known MPAtlas level).",
    "not_assessed": "No source assesses this scope; value is null, not 0.",
    "not_available_yet": "The data source has not been released yet; value is null.",
}


def _areas(rel: Release, units: tuple[int, ...]) -> tuple[float, tuple[tuple[int, float], ...]]:
    """Total unit area and {layer mask: km2} for a unit set, cached per release."""
    cache = rel.area_cache
    hit = cache.get(units)
    if hit is not None:
        return hit
    by_mask: dict[int, float] = defaultdict(float)
    total = 0.0
    for u in units:
        total += rel.units[u].area_km2
        for m, a in rel.unit_faces.get(u, ()):
            by_mask[m] += a
    res = (total, tuple(by_mask.items()))
    if len(cache) > 1024:
        cache.clear()
    cache[units] = res
    return res


def _expand_layer_ids(rel: Release, ids: list[str]) -> list[str]:
    """Accept both layer ids (`wdpa.mpa.designated`) and dataset ids (`wdpa-mpa`, `ebsa`):
    a dataset id expands to every layer that dataset registers. Order and dups preserved."""
    out: list[str] = []
    for lid in ids:
        if lid in rel.layers:
            if lid not in out:
                out.append(lid)
            continue
        ds_layers = [l.layer_id for l in rel.layers.values() if l.dataset_id == lid]
        if ds_layers:
            for l in ds_layers:
                if l not in out:
                    out.append(l)
        else:
            out.append(lid)  # unknown: kept so the validation below reports it
    return out


def _layer_sets(rel: Release, layers) -> dict[str, list[str]]:
    sel = _expand_layer_ids(rel, split_ids(layers))
    unknown = [lid for lid in sel if lid not in rel.layers]
    if unknown:
        raise InvalidParameter(f"Unknown layer id(s): {', '.join(unknown)}",
                               hint=f"Known layers: {', '.join(rel.layers)} (GET /api/datasets).",
                               code="unknown_layer")
    known = lambda ids: [i for i in ids if i in rel.layers]  # noqa: E731
    if not sel:
        return {"protected": known(DEFAULT_PROTECTED), "highly": known(DEFAULT_HIGHLY),
                "important": known(DEFAULT_IMPORTANT)}
    protected = [i for i in sel if rel.layers[i].category == "protected"
                 and rel.layers[i].dataset_id != "mpatlas" and not i.startswith("mpatlas.")]
    highly = [i for i in sel if i in HIGHLY_CANDIDATES]
    important = [i for i in sel if rel.layers[i].category == "important"]
    return {"protected": protected or known(DEFAULT_PROTECTED), "highly": highly or known(DEFAULT_HIGHLY),
            "important": important or known(DEFAULT_IMPORTANT)}


def _datasets(rel: Release, layer_ids) -> list[str]:
    out = []
    for lid in layer_ids:
        ds = rel.layers[lid].dataset_id
        if not ds:
            continue
        ver = (rel.datasets_by_id.get(ds) or {}).get("version")
        tag = f"{ds}-{ver}" if ver else ds
        if tag not in out:
            out.append(tag)
    return out


def _dataset_caveats(rel: Release, layer_ids) -> list[str]:
    out = []
    for lid in layer_ids:
        for c in (rel.datasets_by_id.get(rel.layers[lid].dataset_id) or {}).get("caveats") or []:
            if c not in out:
                out.append(c)
    return out


def _r(v: float | None, nd: int) -> float | None:
    return None if v is None else round(v, nd)


def _result(rel, name, value, num, den, coverage, status, scope, layer_ids, caveats) -> dict:
    cav = ["indicative_only"] + [c for c in caveats if c != "indicative_only"]
    for c in _dataset_caveats(rel, layer_ids):
        if c not in cav:
            cav.append(c)
    return {"indicator": name, "value": _r(value, 6), "numerator_km2": _r(num, 3), "denominator_km2": _r(den, 3),
            "data_coverage": _r(coverage, 6), "status": status, "scope": scope,
            "datasets": _datasets(rel, layer_ids), "release": rel.release_id, "method": METHOD, "caveats": cav}


# -- Strict protection: the face model (docs/wiki/architecture.md "Strict protection") ---------
# Every face has two dimensions: inside recorded WDPA protection (designated MPA or OECM: "wdpa")
# or not ("other"), and its best MPAtlas level in the precedence
#   s = fully/highly (the selected highly layers) > r = unresolved (mpatlas.unresolved: one
#   identical polygon, conflicting levels) > l = lower (light/minimal/incompatible) >
#   u = MPAtlas zone with no level > n = no MPAtlas record.
# other_n is "no protection recorded in either source" (absence of a record, not of protection).
STRICT_LEVELS = ("s", "r", "l", "u", "n")
BREAKDOWN_KEYS = tuple(f"{w}_{c}" for w in ("wdpa", "other") for c in STRICT_LEVELS)
UNRESOLVED_LAYER = "mpatlas.unresolved"
COVERAGE_OK = 0.999


def level_masks(rel: Release, H: int) -> tuple[int, int, int]:
    """(R, L, U) bitmasks. A full/high layer left out of the selected highly set counts as lower."""
    R = rel.mask_of([UNRESOLVED_LAYER])
    L = rel.mask_of(["mpatlas.other"]) | (rel.mask_of(sorted(HIGHLY_CANDIDATES)) & ~H)
    U = rel.mask_of(["mpatlas.unassessed"])
    return R, L, U


def face_level(m: int, H: int, R: int, L: int, U: int) -> str:
    return "s" if m & H else "r" if m & R else "l" if m & L else "u" if m & U else "n"


def strict_breakdown(rel: Release, by_mask, P: int, H: int) -> dict[str, float]:
    """The 10 cells (km2) of a scope's {mask: km2} faces; they add up to the scope area."""
    R, L, U = level_masks(rel, H)
    cells = dict.fromkeys(BREAKDOWN_KEYS, 0.0)
    for m, a in by_mask:
        cells[("wdpa_" if m & P else "other_") + face_level(m, H, R, L, U)] += a
    return cells


def unresolved_records(rel: Release, units) -> int:
    """Number of source records in mpatlas.unresolved that lie in these units."""
    us = set(units)
    return sum(1 for _, uids in getattr(rel, "unresolved_units", ()) if us.intersection(uids))


def strict_result(rel: Release, by_mask, total: float, P: int, H: int, scope: dict, layer_ids,
                  extra_cav: list[str], units) -> dict:
    """pct_highly_protected over ONE denominator, the scope's sea area (scientific remediation
    2026-12-15). value = s / area; data_coverage = share of recorded protection (WDPA or any
    MPAtlas zone) whose level is resolved (s or l); not_assessed when protection is recorded but
    none of it has a resolved level; 0 with status ok when no protection is recorded at all."""
    name = "pct_highly_protected"
    if total <= 0:
        return _result(rel, name, None, None, None, 0.0, "not_assessed", scope, layer_ids, ["empty_scope"])
    by_mask = tuple(by_mask)
    cells = strict_breakdown(rel, by_mask, P, H)
    # The denominator is the units' own area (as pct_protected); their faces add up to it within
    # the build's face-sum error (slivers under MIN_FACE_KM2 dropped). That residual lies outside
    # every recorded layer, so it belongs to other_n: then the 10 cells add up to the scope area.
    rest = sum(v for k, v in cells.items() if k != "other_n")
    cells["other_n"] = max(0.0, total - rest)
    s = cells["wdpa_s"] + cells["other_s"]
    r = cells["wdpa_r"] + cells["other_r"]
    low = cells["wdpa_l"] + cells["other_l"]
    unk = cells["wdpa_u"] + cells["other_u"]
    recorded = total - cells["other_n"]
    resolved = s + low
    cav = list(extra_cav)
    if recorded <= 1e-9:
        value, num, coverage, status = 0.0, 0.0, 1.0, "ok"
        cav.append("no_protection_recorded")
    elif resolved <= 0:
        value, num, coverage, status = None, None, 0.0, "not_assessed"
        cav.append("mpatlas_partial_coverage")
    else:
        value, num = s / total, s
        coverage = min(1.0, resolved / recorded)
        status = "ok" if coverage >= COVERAGE_OK else "partial"
        if status == "partial":
            cav += ["mpatlas_partial_coverage", "strict_known_level_share"]
    if r > 0:
        cav.append("mpatlas_unresolved_shared_geometry")
    if cells["other_s"] > 0:
        cav.append("mpatlas_strict_outside_wdpa")
    res = _result(rel, name, value, num, total, coverage, status, scope, layer_ids, cav)
    res.update({"share_less_protected": _r(low / total, 6), "share_unassessed": _r(unk / total, 6),
                "share_unresolved": _r(r / total, 6), "unresolved_km2": _r(r, 3),
                "unresolved_records": unresolved_records(rel, units) if r > 0 else 0,
                "breakdown": {k: _r(v, 3) for k, v in cells.items()}})
    return res


def _mpa_oecm_split(rel: Release, protected: list[str], by_mask, total: float) -> dict:
    """MPAs and OECMs reported apart (WWF office hours 2026-11-12): share of the scope in any MPA
    layer, in any OECM layer, and in both (the overlap pct_protected counts once)."""
    mpa = rel.mask_of([i for i in protected if i.startswith("wdpa.mpa")])
    oecm = rel.mask_of([i for i in protected if i.startswith("wdpa.oecm")])
    if not mpa or not oecm or total <= 0:
        return {}
    m = sum(a for k, a in by_mask if k & mpa)
    o = sum(a for k, a in by_mask if k & oecm)
    b = sum(a for k, a in by_mask if (k & mpa) and (k & oecm))
    return {"share_mpa": _r(m / total, 6), "share_oecm": _r(o / total, 6), "share_mpa_and_oecm": _r(b / total, 6)}


def disputed_caveats(dis: dict) -> list[str]:
    if dis["excluded"]:
        return ["disputed_excluded"] + (["disputed_only_waters"] if dis["only"] else [])
    if dis["only"]:
        return ["disputed_only_waters"]
    return ["disputed_included"] if dis["included"] else []


def joint_in(rel: Release, units) -> bool:
    """Any agreed joint regime (several sovereigns, not a disputed claim) in the units."""
    return any(len(rel.units[u].sovereigns) > 1 and not is_disputed(rel.units[u]) for u in units)


def compute_indicators(rel: Release, place_ids, layers=None, include_territories: bool = True,
                       indicators=None, include_disputed: bool = False) -> dict:
    places, units = resolve_scope(rel, place_ids, include_territories, include_disputed)
    dis = disputed_status(rel, places, include_territories, include_disputed)
    wanted = split_ids(indicators) or list(INDICATORS)
    bad = [i for i in wanted if i not in INDICATORS]
    if bad:
        raise InvalidParameter(f"Unknown indicator(s): {', '.join(bad)}", hint=f"Use one of {', '.join(INDICATORS)}",
                               code="unknown_indicator")
    ls = _layer_sets(rel, layers)
    total, by_mask = _areas(rel, units)
    P, H, I = rel.mask_of(ls["protected"]), rel.mask_of(ls["highly"]), rel.mask_of(ls["important"])
    scope = {"place_ids": [p.place_id for p in places], "include_territories": include_territories,
             "unit_count": len(units), "area_km2": round(total, 3),
             # distinct IHO sea pieces in THIS scope (respects include_territories)
             "sea_area_count": len({rel.units[u].iho_mrgid or rel.units[u].iho_sea for u in units
                                    if rel.units[u].iho_sea or rel.units[u].iho_mrgid}),
             # whether the territories toggle changes anything for these places
             "territories_available": any(p.kind == "country" and len(place_units(rel, p, False, include_disputed))
                                          < len(place_units(rel, p, True, include_disputed)) for p in places),
             "include_disputed": include_disputed,
             # whether the disputed-waters toggle changes anything here, and which pieces it concerns
             "disputed_available": dis["available"],
             "disputed_excluded": dis["excluded"], "disputed_included": dis["included"],
             "layers": ls}
    joint = joint_in(rel, units)
    base_cav = (["overlaps_counted_once"] + (["joint_zones_included"] if joint else [])
                + disputed_caveats(dis))
    if "wdpa.mpa.proposed" not in ls["protected"]:
        base_cav.append("proposed_excluded")

    out = []
    for name in wanted:
        if name == "pct_protected":
            num = sum(a for m, a in by_mask if m & P)
            if total > 0:
                res = _result(rel, name, num / total, num, total, 1.0, "ok", scope, ls["protected"], base_cav)
                res.update(_mpa_oecm_split(rel, ls["protected"], by_mask, total))
                out.append(res)
            else:
                out.append(_result(rel, name, None, None, None, 0.0, "not_assessed", scope, ls["protected"],
                                   ["empty_scope"]))
        elif name == "pct_highly_protected":
            out.append(strict_result(rel, by_mask, total, P, H, scope, ls["highly"], disputed_caveats(dis), units))
        elif name == "pct_important_protected":
            imp = sum(a for m, a in by_mask if m & I)
            if imp <= 0:
                out.append(_result(rel, name, None, None, 0.0 if total > 0 else None, 1.0 if total > 0 else 0.0,
                                   "not_assessed", scope, ls["important"] + ls["protected"],
                                   ["no_important_areas_in_scope"]))
            else:
                num = sum(a for m, a in by_mask if (m & I) and (m & P))
                out.append(_result(rel, name, num / imp, num, imp, 1.0, "ok", scope, ls["important"] + ls["protected"],
                                   base_cav))
        elif name == "pressure_level":
            out.append(_pressure(rel, units, total, P, H, scope))
    return {"scope": scope, "release": rel.release_id, "indicators": out}


def pressure_level_of(rel: Release, intensity: float | None) -> str | None:
    th = (rel.pressure_meta or {}).get("level_thresholds") or {}
    if intensity is None or not th:
        return None
    level = "low"
    for name in ("medium", "high", "very_high"):
        if name in th and intensity >= th[name]:
            level = name
    return level


def _pressure_hours(rel: Release, units: tuple[int, ...]) -> tuple[tuple[int, float], ...]:
    by_mask: dict[int, float] = defaultdict(float)
    for u in units:
        for m, h in (rel.unit_pressure or {}).get(u, ()):
            by_mask[m] += h
    return tuple(by_mask.items())


def _pressure(rel: Release, units: tuple[int, ...], total: float, P: int, H: int, scope: dict) -> dict:
    name = "pressure_level"
    if rel.unit_pressure is None:
        return _result(rel, name, None, None, None, None, "not_available_yet", scope, [],
                       ["pressure_not_available_yet"])
    gfw = rel.datasets_by_id.get("gfw") or {}
    ver = gfw.get("version")
    cav = [c for c in (gfw.get("caveats") or []) if c != "licence_restricted_raw"] or ["gfw_ais_coverage"]
    meta = rel.pressure_meta or {}
    if total <= 0:
        res = _result(rel, name, None, None, None, 0.0, "not_assessed", scope, [], ["empty_scope"])
        res.update(level=None, unit="hours/km2/year")
        return res
    by_mask = _pressure_hours(rel, units)
    hours = sum(h for _, h in by_mask)
    inten = hours / total
    if hours > 0:
        sp = sum(h for m, h in by_mask if m & P) / hours
        sh = sum(h for m, h in by_mask if m & H) / hours
    else:
        sp = sh = None
        cav = cav + ["gfw_no_fishing_recorded"]
    res = _result(rel, name, inten, None, total, 1.0, "ok", scope, [], cav)
    res["datasets"] = [f"gfw-{ver}" if ver else "gfw"]
    res.update(level=pressure_level_of(rel, inten), unit="hours/km2/year",
               fishing_hours_per_year=round(hours, 1),
               share_in_protected=_r(sp, 6), share_in_highly_protected=_r(sh, 6),
               window=meta.get("window"), level_thresholds=meta.get("level_thresholds"))
    return res


def compare_places(rel: Release, place_ids, indicator: str = "pct_protected", layers=None,
                   include_territories: bool = True, include_disputed: bool = False,
                   with_neighbours: bool = False) -> dict:
    """Each place on its own, ranked by one indicator. For the two protection shares every row
    also carries `target_30` (distance to the 30% goal, ocean_core.countries.target_30).
    with_neighbours: add the countries whose waters touch the first place (home waters first),
    the one-click "Compare with neighbours" (partner theme PT-3.1)."""
    from .countries import neighbour_ids, neighbours as _neighbours, target_30
    if indicator not in INDICATORS:
        raise InvalidParameter(f"Unknown indicator '{indicator}'", hint=f"Use one of {', '.join(INDICATORS)}",
                               code="unknown_indicator")
    ids = split_ids(place_ids)
    if len(ids) < 1:
        raise InvalidParameter("Give at least one place_id", hint="e.g. place_id=country:FRA&place_id=country:ESP")
    nb = None
    if with_neighbours:
        info = _neighbours(rel, ids[0], limit=50)
        added = [n for n in neighbour_ids(rel, ids[0]) if n not in ids] if info["status"] == "ok" else []
        ids = ids + added
        nb = {"of": ids[0], "status": info["status"], "added": added, "caveats": info["caveats"]}
    rows = []
    for pid in ids:
        res = compute_indicators(rel, [pid], layers, include_territories, [indicator],
                                 include_disputed)["indicators"][0]
        row = {"place_id": pid, "name": rel.places[res["scope"]["place_ids"][0]].name,
               "value": res["value"], "status": res["status"], "numerator_km2": res["numerator_km2"],
               "denominator_km2": res["denominator_km2"], "data_coverage": res["data_coverage"]}
        if indicator in ("pct_protected", "pct_highly_protected"):
            row["target_30"] = target_30(res)
        rows.append(row)
    rows.sort(key=lambda r: (r["value"] is None, -(r["value"] or 0)))
    for i, r in enumerate(rows, 1):
        r["rank"] = i if r["value"] is not None else None
    out = {"indicator": indicator, "release": rel.release_id, "include_territories": include_territories,
           "include_disputed": include_disputed, "rows": rows}
    if nb is not None:
        out["neighbours"] = nb
    return out


def explain_indicator(rel: Release | None, indicator: str) -> dict:
    if indicator not in DEFINITIONS:
        raise InvalidParameter(f"Unknown indicator '{indicator}'", hint=f"Use one of {', '.join(INDICATORS)}",
                               code="unknown_indicator")
    caveats = rel.caveats if rel else {}
    d = dict(DEFINITIONS[indicator])
    if rel is not None:  # only the layers this release has (ISRA appears when released)
        d["default_layers"] = [i for i in d["default_layers"] if i in rel.layers]
    d.update(indicator=indicator, method=METHOD, statuses=STATUSES,
             caveats={k: caveats.get(k, v) for k, v in DEFAULT_CAVEATS.items()},
             result_fields=["indicator", "value", "numerator_km2", "denominator_km2", "data_coverage", "status",
                            "scope", "datasets", "release", "method", "caveats"])
    if indicator == "pct_highly_protected":
        d["result_fields"] += ["share_less_protected", "share_unassessed", "share_unresolved", "unresolved_km2",
                               "unresolved_records", "breakdown"]
        d["breakdown_keys"] = list(BREAKDOWN_KEYS)
    return d

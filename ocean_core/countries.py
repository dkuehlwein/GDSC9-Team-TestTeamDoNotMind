"""Comparing and prioritizing countries (partner theme 3, docs/wiki/partner-themes.md PT-3).

- `target_30(result)`: distance to the 30% goal for one pct_protected / pct_highly_protected
  result: share points and km² still missing (0 when met), never a number for a missing value.
- `neighbours(rel, place_id)`: the countries whose waters touch a place, from
  release/v2/tables/unit_neighbours.parquet (pipeline/v2/build/neighbours.py, 0.1 degree grid).
  Neighbours of the home waters come first (France: UK, Spain, Italy, ...), then those met only
  through overseas waters (France: Brazil via French Guiana), each ordered by shared boundary.
- `country_drivers(rel, place_id)`: "What holds this country back": six plain checks on real
  figures (protection, strict protection, wildlife areas, fishing pressure, rule of law, illegal
  fishing risk), each with its value, our threshold and a sentence. No composite score and no
  country league table (product-vision.md §4): a factor either holds the place back by its own
  stated rule, does not, or is not measured.

A missing value is None with a status, never 0.
"""
from __future__ import annotations

import threading
from collections import defaultdict
from pathlib import Path

import pyarrow.parquet as pq

from .errors import InvalidParameter
from .places import get_place, place_units
from .release import Release

TARGET_SHARE = 0.30
TARGET_YEAR = 2030
NEIGHBOUR_KINDS = ("country", "territory", "eez")
MAX_NEIGHBOURS = 8

# Our thresholds for "holds back" (stated in every factor's `rule`; docs/wiki/partner-themes.md).
STRICT_MIN = 0.10      # under 10% of its waters fully or highly protected (whole area)
IMPORTANT_MIN = 0.30   # under 30% of important wildlife areas protected
PRESSURE_LEVELS = ("high", "very_high")
WGI_RL_MAX = 0.0       # rule of law estimate below the world average (0 on a -2.5..2.5 scale)
IUU_MIN = 3.0          # illegal fishing risk score 3 or worse (1 best - 5 worst)

DRIVER_CAVEATS = {
    "drivers_our_thresholds": "Each check uses a fixed threshold we chose and state as its rule; it is a "
                              "pointer for discussion, not an official assessment.",
    "drivers_no_score": "The checks are not added up: there is no overall score or country ranking.",
    "neighbours_grid": "Neighbours share a boundary on the 0.1 degree sea grid (cells of about 11 km); waters "
                       "closer than one cell can count as touching.",
}


def _pct(v):
    return None if v is None else round(float(v), 6)


def target_30(res: dict | None) -> dict:
    """Distance to 30% for a pct_protected or pct_highly_protected result."""
    if not res or res.get("value") is None or not res.get("denominator_km2"):
        return {"target_share": TARGET_SHARE, "status": (res or {}).get("status") or "not_assessed",
                "value": None, "gap_share": None, "gap_km2": None, "met": None}
    v = float(res["value"])
    den = float(res["denominator_km2"])
    num = float(res.get("numerator_km2") if res.get("numerator_km2") is not None else v * den)
    gap = max(0.0, TARGET_SHARE - v)
    return {"target_share": TARGET_SHARE, "status": res.get("status") or "ok", "value": _pct(v),
            "gap_share": _pct(gap), "gap_km2": round(max(0.0, TARGET_SHARE * den - num), 1),
            "met": v >= TARGET_SHARE, "denominator_km2": round(den, 1),
            "data_coverage": res.get("data_coverage")}


# -- neighbours ------------------------------------------------------------------------------
_lock = threading.Lock()
_ADJ: dict = {}
_OWNERS: dict = {}


def _table(rel: Release) -> Path:
    return rel.root / "v2" / "tables" / "unit_neighbours.parquet"


def _adjacency(rel: Release) -> dict[int, dict[int, int]] | None:
    path = _table(rel)
    if not path.exists():
        return None
    key = (str(path), path.stat().st_mtime_ns)
    with _lock:
        adj = _ADJ.get(key)
        if adj is None:
            t = pq.read_table(path).to_pydict()
            adj = defaultdict(dict)
            for a, b, n in zip(t["unit_a"], t["unit_b"], t["shared_cells"]):
                adj[int(a)][int(b)] = int(n)
                adj[int(b)][int(a)] = int(n)
            _ADJ.clear()
            _ADJ[key] = adj = dict(adj)
        return adj


def _owners(rel: Release) -> dict[int, list[str]]:
    """unit -> sovereign country place ids (same unit rule as every figure: place_units)."""
    with _lock:
        hit = _OWNERS.get(id(rel))
        if hit is None:
            hit = defaultdict(list)
            for pid, p in rel.places.items():
                if p.kind == "country":
                    for u in place_units(rel, p):
                        hit[u].append(pid)
            _OWNERS.clear()
            _OWNERS[id(rel)] = hit = dict(hit)
        return hit


def _own_countries(rel: Release, p, units: set[int]) -> set[str]:
    """The place itself and the countries its own waters belong to (a territory's sovereign),
    not every country of a joint zone it shares (Aruba keeps Venezuela as a neighbour)."""
    if p.kind == "country":
        return {p.place_id}
    owners = _owners(rel)
    own = {p.place_id}
    for u in units:
        un = rel.units.get(u)
        if un and (not p.iso3 or p.iso3 in (un.territories or [])) and len(un.sovereigns or []) == 1:
            own.update(owners.get(u, ()))
    return own


def neighbours(rel: Release, place_id: str, limit: int = MAX_NEIGHBOURS) -> dict:
    """Countries whose waters touch the place (home waters first), for "Compare with neighbours"."""
    p = get_place(rel, place_id)
    if p.kind not in NEIGHBOUR_KINDS:
        raise InvalidParameter(f"Neighbours are only listed for countries, territories and EEZs, not '{p.kind}'",
                               hint="e.g. place_id=country:FRA", code="neighbours_not_applicable")
    head = {"place_id": p.place_id, "name": p.name, "release": rel.release_id,
            "caveats": ["neighbours_grid"], "caveat_texts": {"neighbours_grid": DRIVER_CAVEATS["neighbours_grid"]}}
    adj = _adjacency(rel)
    if adj is None:
        return head | {"status": "not_available_yet", "neighbours": [],
                       "message": "The neighbour table arrives with the next data release."}
    units = set(place_units(rel, p))
    home = set(rel._home_units(p)) if p.kind == "country" else units
    skip = _own_countries(rel, p, units)
    owners = _owners(rel)
    total: dict[str, int] = defaultdict(int)
    via_home: dict[str, int] = defaultdict(int)
    for u in units:
        for v, n in adj.get(u, {}).items():
            if v in units:
                continue
            for c in owners.get(v, ()):
                if c in skip:
                    continue
                total[c] += n
                if u in home:
                    via_home[c] += n
    rows = [{"place_id": c, "name": rel.places[c].name, "shared_cells": total[c],
             "via": "home_waters" if via_home.get(c) else "overseas"} for c in total]
    rows.sort(key=lambda r: (r["via"] != "home_waters", -r["shared_cells"], r["name"]))
    return head | {"status": "ok", "total": len(rows), "neighbours": rows[:max(1, min(limit, 50))]}


def neighbour_ids(rel: Release, place_id: str, limit: int = 6) -> list[str]:
    """Home-water neighbours for a one-click comparison; overseas ones only when there are none."""
    res = neighbours(rel, place_id, limit=50)
    rows = res["neighbours"]
    home = [r for r in rows if r["via"] == "home_waters"]
    return [r["place_id"] for r in (home or rows)[:limit]]


# -- what holds a country back ---------------------------------------------------------------
def _fmt_pct(v: float) -> str:
    x = v * 100
    if 0 < x < 0.1:
        return "under 0.1%"
    return f"{x:.1f}%" if x < 10 else f"{x:.0f}%"


def _km2(v: float) -> str:
    return f"{v:,.0f} km²"


def _metric(ctx: dict | None, metric_id: str) -> dict | None:
    for card in (ctx or {}).get("cards", {}).values():
        for m in card.get("metrics") or []:
            if m.get("metric_id") == metric_id:
                return m
    return None


def _factor(fid, label, rule, value, status, holds_back, sentence, unit, source, link=None):
    return {"id": fid, "label": label, "rule": rule, "value": value, "unit": unit,
            "status": status if value is not None else (status if status not in ("ok", "available") else "not_assessed"),
            "holds_back": holds_back if value is not None else None, "sentence": sentence, "source": source,
            "methods_link": link}


def _strict_sentence(res: dict, v: float) -> str:
    """The little_strict_protection sentence, from the indicator's breakdown only: it says that
    most protection allows extraction only when the less protected area outweighs the strict
    area among protection with a known level (scientific remediation 2026-12-15)."""
    b = res.get("breakdown") or {}
    s = (b.get("wdpa_s") or 0.0) + (b.get("other_s") or 0.0)
    low = (b.get("wdpa_l") or 0.0) + (b.get("other_l") or 0.0)
    out = f"{_fmt_pct(v).capitalize()} of its waters are fully or highly protected (MPAtlas)."
    if v < STRICT_MIN and low > s:
        out += " Most protection with a known level still allows fishing or other extraction."
    cov = res.get("data_coverage")
    if cov is not None and cov < 0.999:
        out += f" The MPAtlas level of {_fmt_pct(1 - cov)} of its recorded protection is not known."
    if (res.get("unresolved_km2") or 0) > 0:
        out += (f" {_km2(res['unresolved_km2'])} could not be placed (zones that share one shape with "
                "conflicting levels).")
    return out


def country_drivers(rel: Release, place_id: str, include_territories: bool = True) -> dict:
    """Plain checks on real figures that say what holds a place back from 30x30."""
    from .indicators import compute_indicators
    p = get_place(rel, place_id)
    ind = {r["indicator"]: r for r in compute_indicators(rel, [place_id], None, include_territories)["indicators"]}
    ctx = None
    v2_release = None
    try:
        from .v2 import place_context
        ctx = place_context(place_id, include_territories, rel=rel)
        v2_release = ctx.get("v2_release")
    except Exception:  # noqa: BLE001 - no v2 release or no context for this place: governance not measured
        ctx = None
    name = p.name
    t_all = target_30(ind.get("pct_protected"))
    t_strict = target_30(ind.get("pct_highly_protected"))
    factors = []

    v = t_all["value"]
    factors.append(_factor(
        "protection_below_30", "Protected area below 30%", "% of waters protected (MPAs + OECMs) under 30%",
        v, t_all["status"], None if v is None else not t_all["met"],
        None if v is None else (
            f"{_fmt_pct(v)} of its waters are protected; {_km2(t_all['gap_km2'])} more would reach 30%."
            if not t_all["met"] else f"{_fmt_pct(v)} of its waters are protected, above the 30% goal."),
        "share", "pct_protected", "/methods#m-protected"))

    v = t_strict["value"]
    factors.append(_factor(
        "little_strict_protection", "Little strict protection",
        f"under {STRICT_MIN:.0%} of its waters fully or highly protected (MPAtlas)",
        v, t_strict["status"], None if v is None else v < STRICT_MIN,
        None if v is None else _strict_sentence(ind.get("pct_highly_protected") or {}, v),
        "share", "pct_highly_protected", "/methods#m-strict"))

    r = ind.get("pct_important_protected") or {}
    v = r.get("value")
    factors.append(_factor(
        "wildlife_areas_unprotected", "Wildlife areas left unprotected",
        f"under {IMPORTANT_MIN:.0%} of important wildlife areas (EBSA, IMMA, KBA, ISRA) protected",
        _pct(v), r.get("status") or "not_assessed", None if v is None else v < IMPORTANT_MIN,
        None if v is None else (
            f"Only {_fmt_pct(v)} of its important wildlife areas are protected." if v < IMPORTANT_MIN else
            f"{_fmt_pct(v)} of its important wildlife areas are protected."),
        "share", "pct_important_protected", "/methods#m-important"))

    r = ind.get("pressure_level") or {}
    v = r.get("value")
    lvl = r.get("level")
    sp = r.get("share_in_protected")
    outside = None if sp is None else 1 - sp
    sentence = None
    if v is not None:
        words = {"low": "low", "medium": "medium", "high": "high", "very_high": "very high"}.get(lvl or "", lvl)
        sentence = f"Tracked fishing pressure is {words}"
        sentence += (f"; {_fmt_pct(outside)} of the fishing hours fall outside protected areas."
                     if outside is not None else ".")
    factors.append(_factor(
        "fishing_pressure", "High fishing pressure", "Global Fishing Watch level high or very high (AIS-tracked "
        "fishing hours per km² per year)", None if v is None else round(float(v), 6), r.get("status") or "not_assessed",
        None if v is None else lvl in PRESSURE_LEVELS, sentence, "hours/km2/year", "pressure_level",
        "/methods#m-fishing"))

    m = _metric(ctx, "wgi.rl") or {}
    v = m.get("value") if m.get("status") == "available" else None
    factors.append(_factor(
        "weak_rule_of_law", "Weak rule of law", "World Bank rule of law estimate below the world average (0); "
        "an estimate with a margin of error, so small differences are not meaningful",
        None if v is None else round(float(v), 3), m.get("status") or "not_available_yet",
        None if v is None else v < WGI_RL_MAX,
        None if v is None else (
            f"Rule of law is below the world average (estimate {v:+.2f}), which makes enforcing protection harder."
            if v < WGI_RL_MAX else f"Rule of law is at or above the world average (estimate {v:+.2f})."),
        "estimate", "wgi.rl"))

    m = _metric(ctx, "iuu.overall") or {}
    v = m.get("value") if m.get("status") == "available" else None
    factors.append(_factor(
        "illegal_fishing_risk", "Illegal fishing risk", "IUU Fishing Risk Index score 3 or worse (1 best - 5 worst)",
        None if v is None else round(float(v), 2), m.get("status") or "not_available_yet",
        None if v is None else v >= IUU_MIN,
        None if v is None else (
            f"Illegal, unreported and unregulated fishing risk is high (score {v:.1f} of 5)." if v >= IUU_MIN else
            f"Illegal fishing risk score is {v:.1f} of 5 (1 is best, 5 worst)."),
        "score 1-5", "iuu.overall"))

    back = [f for f in factors if f["holds_back"]]
    if back:
        summary = f"What holds {name} back: " + ", ".join(f["label"].lower() for f in back) + "."
    elif any(f["holds_back"] is False for f in factors):
        summary = f"None of these six checks flags {name}."
    else:
        summary = f"These checks are not measured for {name}."
    missing = [f["label"] for f in factors if f["holds_back"] is None]
    return {"place_id": p.place_id, "name": name, "kind": p.kind, "release": rel.release_id,
            "v2_release": v2_release, "include_territories": include_territories,
            "target": {"share": TARGET_SHARE, "year": TARGET_YEAR, "protected": t_all, "highly_protected": t_strict},
            "factors": factors, "holds_back": [f["id"] for f in back], "not_measured": missing,
            "summary": summary, "composite_score": None,
            "caveats": ["drivers_our_thresholds", "drivers_no_score", "indicative_only"],
            "caveat_texts": {k: DRIVER_CAVEATS[k] for k in ("drivers_our_thresholds", "drivers_no_score")}}


def reset() -> None:
    with _lock:
        _ADJ.clear()
        _OWNERS.clear()

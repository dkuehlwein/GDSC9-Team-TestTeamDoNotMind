"""Protection over the years and the pace toward 30% by 2030 (partner theme PT-2,
docs/wiki/partner-themes.md).

`protection_progress(rel, place_ids)` gives, for a scope (default the whole ocean), two series:

- "protected": the share designated as protected (MPAs + OECMs, as pct_protected) at the end of
  each year, by WDPA designation year (STATUS_YR);
- "highly": the share confirmed fully or highly protected (MPAtlas full + high), over the whole
  scope like the home page's strict tile, by MPAtlas implementation date (else designation date).

Each ends at today's value, which is the indicator's own figure, so the curve and the tiles agree.
Area whose source has no year is reported as `no_year_share`: it is in today's value and in no
earlier year (never guessed). The pace is the average yearly gain over the last five complete years;
the projection extends it to 2030 and `needed_per_year` is what reaching 30% by 2030 would take.
Each pace also gives the same in km² of the scope (`per_year_km2`, `needed_per_year_km2`,
`remaining_km2` to 30%), and the dated growth after the pace window, i.e. in the release year
(`since_to_year_share`, `since_to_year_km2`): in today's value, not in the pace. For any scope but the
whole ocean the caveat `progress_global_benchmark` says 30% by 2030 is a global goal, not a national one.

Data: release/v2/tables/progress_units.parquet (pipeline/v2/build/progress.py: per unit and year,
overlaps counted once on the 0.1 degree grid). A release without that table falls back to an
estimate from the feature tables (each feature's area by its year, scaled to today's value):
status "estimate", since overlapping parks are then shared out by area, not counted once.

A missing value is None with a status, never 0.
"""
from __future__ import annotations

import threading
from collections import defaultdict
from pathlib import Path

import pyarrow.parquet as pq

from .indicators import DEFAULT_HIGHLY, DEFAULT_PROTECTED, compute_indicators
from .places import resolve_scope
from .release import Release

TARGET_SHARE = 0.30
TARGET_YEAR = 2030
FIRST_YEAR = 2000
PACE_YEARS = 5
GROUPS = {
    "protected": {"label": "Designated as protected", "indicator": "pct_protected",
                  "datasets": ("wdpa-mpa", "wdpa-oecm"), "layers": DEFAULT_PROTECTED},
    "highly": {"label": "Confirmed fully or highly protected", "indicator": "pct_highly_protected",
               "datasets": ("mpatlas",), "layers": DEFAULT_HIGHLY},
}

PROGRESS_CAVEATS = {
    "progress_by_designation_year": "Each area counts from the year its record says it was designated "
                                    "(WDPA STATUS_YR); MPAtlas zones from the year their rules came into "
                                    "force, else their designation year.",
    "progress_no_removals": "The past is drawn from today's parks: parks that were removed, shrunk or "
                            "downgraded are not in today's WDPA, so earlier years can be too low or too high.",
    "progress_no_year": "Area whose record has no year is in today's value only, never spread over "
                        "earlier years.",
    "progress_today_levels": "Full or high protection is MPAtlas' assessment today, drawn back to the "
                             "year the zone came into force; MPAtlas has rated the level of only part of "
                             "the recorded protection, and zones whose level cannot be placed are left out.",
    "progress_overlaps_once": "Overlapping parks count once, in the year of the older one (0.1 degree grid).",
    "progress_estimate": "Estimate: this release has no yearly table yet, so overlapping parks are shared "
                         "out by area instead of counted once. Totals for today are exact.",
    "progress_pace": "The pace is the average yearly gain of the last five complete years; a few very "
                     "large remote parks make most of the growth, so the pace jumps from year to year.",
    "progress_global_benchmark": "30% by 2030 is the global goal (Kunming-Montreal Global Biodiversity "
                                 "Framework, Target 3), counted over the whole ocean; it is used here as a "
                                 "benchmark, not as a binding target for this place's own waters.",
}

_lock = threading.Lock()
_CACHE: dict = {}


def _table(rel: Release) -> Path:
    return rel.root / "v2" / "tables" / "progress_units.parquet"


def _unit_years(rel: Release) -> dict | None:
    """{group: {unit_id: {year or None: km2}}} from progress_units.parquet, None if absent."""
    key = ("units", id(rel))
    with _lock:
        if key in _CACHE:
            return _CACHE[key]
        p = _table(rel)
        out = None
        if p.exists():
            d = pq.read_table(p, columns=["unit_id", "group", "year", "area_km2"]).to_pydict()
            out = defaultdict(lambda: defaultdict(dict))
            for u, g, y, a in zip(d["unit_id"], d["group"], d["year"], d["area_km2"]):
                yy = None if y is None else int(y)
                out[g][int(u)][yy] = out[g][int(u)].get(yy, 0.0) + float(a)
        _CACHE[key] = out
        return out


def _feature_years(rel: Release, group: str) -> list[tuple[int | None, float, frozenset]]:
    """(year, km2, iso3 set) per feature of the group's layers, for the estimate."""
    key = ("features", id(rel), group)
    with _lock:
        if key in _CACHE:
            return _CACHE[key]
    rows = []
    spec = GROUPS[group]
    for ds in spec["datasets"]:
        p = rel.feature_table_path(ds)
        if p is None:
            continue
        names = set(pq.read_schema(p).names)
        cols = [c for c in ("layer_id", "valid_from", "area_km2", "iso3", "geometry_kind", "status",
                            "protection_level") if c in names]
        d = pq.read_table(p, columns=cols).to_pydict()
        n = len(d.get("valid_from") or ())
        for i in range(n):
            vf, a, iso = d["valid_from"][i], (d.get("area_km2") or [None] * n)[i], (d.get("iso3") or [None] * n)[i]
            if "layer_id" in d:
                lid = d["layer_id"][i]
            elif ds == "mpatlas":  # older tables: the layer from the MPA Guide level
                lid = f"mpatlas.{d.get('protection_level', [None] * n)[i]}"
            elif ds == "wdpa-oecm":
                lid = "wdpa.oecm"
            else:
                lid = "wdpa.mpa.proposed" if d.get("status", [None] * n)[i] == "Proposed" else "wdpa.mpa.designated"
            kind = d["geometry_kind"][i] if "geometry_kind" in d else None
            if lid not in spec["layers"] or kind == "point" or not a:
                continue
            y = int(vf[:4]) if vf and str(vf)[:4].isdigit() else None
            rows.append((y, float(a), frozenset(iso or ())))
    with _lock:
        _CACHE[key] = rows
    return rows


def _scope_years(rel: Release, group: str, units: tuple[int, ...]) -> tuple[dict, str]:
    """{year or None: km2} for the scope, and "ok" (yearly table) or "estimate"."""
    table = _unit_years(rel)
    if table is not None:
        by_year: dict = defaultdict(float)
        g = table.get(group, {})
        for u in units:
            for y, a in g.get(u, {}).items():
                by_year[y] += a
        return dict(by_year), "ok"
    whole = len(units) >= 0.99 * len(rel.units)
    codes = set()
    for u in units:
        codes.update(rel.units[u].territories or ())
        codes.update(rel.units[u].sovereigns or ())
    by_year = defaultdict(float)
    for y, a, iso in _feature_years(rel, group):
        if whole or iso & codes:
            by_year[y] += a
    return dict(by_year), "estimate"


def _r(v, nd=6):
    return None if v is None else round(float(v), nd)


def _series(group: str, by_year: dict, today_km2: float | None, total: float, status: str,
            first_year: int, last_year: int) -> dict:
    spec = GROUPS[group]
    base = {"group": group, "label": spec["label"], "indicator": spec["indicator"]}
    if today_km2 is None or total <= 0:
        return {**base, "status": "not_assessed", "today": None, "points": [], "no_year_share": None,
                "pace": None}
    raw = sum(by_year.values())
    k = today_km2 / raw if raw > 0 else 0.0
    dated = sorted((y, a * k) for y, a in by_year.items() if y is not None)
    no_year = by_year.get(None, 0.0) * k if raw > 0 else today_km2
    cum, i, points = 0.0, 0, []
    for year in range(first_year, last_year + 1):
        while i < len(dated) and dated[i][0] <= year:
            cum += dated[i][1]
            i += 1
        points.append({"year": year, "share": _r(cum / total), "km2": round(cum, 1)})
    while i < len(dated):  # years after the release year (data errors): count them in the last point
        cum += dated[i][1]
        i += 1
    today = today_km2 / total
    at = {p["year"]: p["share"] for p in points}
    end = last_year - 1  # the release year is not complete
    start = end - PACE_YEARS
    pace = None
    if start in at and end in at:
        per_year = (at[end] - at[start]) / PACE_YEARS
        left = max(TARGET_YEAR - last_year, 0)
        projected = today + per_year * left
        needed = (max(TARGET_SHARE - today, 0.0) / left) if left else None
        # Dated growth after the pace window (the release year): in today's value, not in the pace.
        since = at[last_year] - at[end] if last_year in at else 0.0
        pace = {"from_year": start, "to_year": end, "per_year": _r(per_year),
                "projected_share": _r(min(projected, 1.0)), "projected_year": TARGET_YEAR,
                "needed_per_year": _r(needed), "on_track": projected >= TARGET_SHARE,
                "times_faster_needed": _r(needed / per_year, 2) if needed and per_year > 0 else None,
                # The same in km² of the scope, for places where a ratio means little (pace near 0).
                "per_year_km2": round(per_year * total, 1),
                "needed_per_year_km2": None if needed is None else round(needed * total, 1),
                "remaining_km2": round(max(TARGET_SHARE * total - today_km2, 0.0), 1),
                "since_to_year_share": _r(since), "since_to_year_km2": round(since * total, 1)}
    return {**base, "status": status, "today": {"share": _r(today), "km2": round(today_km2, 1)},
            "no_year_share": _r(no_year / total), "points": points, "pace": pace}


def protection_progress(rel: Release, place_ids=None, include_territories: bool = True,
                        include_disputed: bool = False, first_year: int = FIRST_YEAR) -> dict:
    ids = place_ids or ["world"]
    places, units = resolve_scope(rel, ids, include_territories, include_disputed)
    ind = compute_indicators(rel, ids, include_territories=include_territories, include_disputed=include_disputed,
                             indicators="pct_protected,pct_highly_protected")
    by = {r["indicator"]: r for r in ind["indicators"]}
    total = float(ind["scope"]["area_km2"] or 0.0)
    try:
        last_year = int(str(rel.release_id)[:4])
    except (TypeError, ValueError):
        last_year = TARGET_YEAR - 4
    first_year = max(1900, min(int(first_year), last_year))
    series, statuses = [], set()
    for group, spec in GROUPS.items():
        res = by.get(spec["indicator"]) or {}
        num = res.get("numerator_km2") if res.get("value") is not None else None
        by_year, status = _scope_years(rel, group, units)
        s = _series(group, by_year, None if num is None else float(num), total, status, first_year, last_year)
        series.append(s)
        statuses.add(s["status"])
    caveats = ["progress_by_designation_year", "progress_no_year", "progress_no_removals", "progress_pace",
               "progress_today_levels"]
    caveats.append("progress_estimate" if "estimate" in statuses else "progress_overlaps_once")
    if [p.place_id for p in places] != ["world"]:
        caveats.append("progress_global_benchmark")
    status = "estimate" if "estimate" in statuses else ("ok" if "ok" in statuses else "not_assessed")
    return {"scope": {"place_ids": [p.place_id for p in places], "area_km2": round(total, 1),
                      "include_territories": include_territories, "include_disputed": include_disputed},
            "release": rel.release_id, "status": status,
            "method": "yearly table, 0.1 degree grid" if status == "ok" else (
                "estimate from feature areas by year" if status == "estimate" else None),
            "target": {"share": TARGET_SHARE, "year": TARGET_YEAR},
            "first_year": first_year, "last_year": last_year, "series": series,
            "caveats": caveats + ["indicative_only"],
            "caveat_texts": {c: PROGRESS_CAVEATS[c] for c in caveats}}

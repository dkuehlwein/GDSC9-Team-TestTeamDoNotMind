"""Unified 3-pillar priority leaderboard for /plan and MCP `rank_priorities` (product-vision.md §4).

Ranks items within one scope at a time:
- `sites`: important wildlife sites (EBSA, IMMA, KBA, ISRA) — shortlistable
- `ecosystems`: 269 marine ecoregions & pelagic provinces (MEOW/PPOW) — governance context only
- `deep_sea`: seamounts & hydrothermal vents — filterable by ISA mining claims

Rules:
- Never turn missing values into 0: missing metrics inside a pillar are skipped and remaining
  weights are re-normalized with an honest `"based on X of Y datasets"` note.
- Never average governance across countries: multi-country areas show each country's band and
  rank using the weakest-link country; High Seas areas show International waters (BBNJ / RFMOs / ISA)
  and rank on Wildlife value + Human use only.
- Ecosystems span dozens of countries, so Governance is excluded from ranking in that scope.
"""
from __future__ import annotations

import bisect
import math
from typing import Any, Literal

from .briefs import list_briefs
from .errors import InvalidParameter
from .gaps import _site_place_ids, bbox_intersects
from .places import resolve_scope, split_ids
from .release import Release, get_release, is_gap
from .v2 import (
    AVAILABLE,
    NOT_AVAILABLE_YET,
    V2Release,
    _bioregion_meta,
    _bioregion_stats,
    _country_name,
    _ctx,
    _head,
    _r,
    _sovereigns,
    _units_of,
    search_deep_sea,
)

SCOPES = ("sites", "ecosystems", "deep_sea")
STRATEGIES = ("balanced", "urgent_threats", "easier_to_enforce", "wildlife_first", "custom")
HUMAN_MODES = ("threat", "conflict")
GOV_MODES = ("enforce", "support")

HIGH_SEAS_GOV_LABEL = "International waters (UN High Seas Treaty / BBNJ, regional fisheries & ISA)"

PRESETS: dict[str, dict[str, Any]] = {
    "balanced": {
        "label": "Balanced 30×30",
        "desc": "Equal weight across Wildlife value, Human use, and Governance.",
        "w_wildlife": 1.0,
        "w_human": 1.0,
        "w_governance": 1.0,
        "human_mode": "threat",
        "gov_mode": "enforce",
    },
    "urgent_threats": {
        "label": "Urgent Threats",
        "desc": "Prioritize unprotected habitats facing intense fishing or mining, and places needing support.",
        "w_wildlife": 1.0,
        "w_human": 2.0,
        "w_governance": 0.5,
        "human_mode": "threat",
        "gov_mode": "support",
    },
    "easier_to_enforce": {
        "label": "Easier to Enforce",
        "desc": "Favor areas with stronger governance capacity and lower user conflict.",
        "w_wildlife": 1.0,
        "w_human": 0.5,
        "w_governance": 1.5,
        "human_mode": "conflict",
        "gov_mode": "enforce",
    },
    "wildlife_first": {
        "label": "Wildlife First",
        "desc": "Focus primarily on unprotected wildlife value and habitat size.",
        "w_wildlife": 2.0,
        "w_human": 0.25,
        "w_governance": 0.25,
        "human_mode": "threat",
        "gov_mode": "enforce",
    },
}

DATASET_DEFS: dict[str, list[dict[str, Any]]] = {
    "sites": [
        {"id": "protection_gap", "pillar": "wildlife", "label": "Unprotected share", "default_weight": 1.0},
        {"id": "area_km2", "pillar": "wildlife", "label": "Site area (km²)", "default_weight": 0.5},
        {"id": "strict_gap", "pillar": "wildlife", "label": "Lacks strict protection (MPAtlas)", "default_weight": 0.5},
        {"id": "fishing_intensity", "pillar": "human", "label": "Industrial fishing intensity (GFW)", "default_weight": 1.0},
        {"id": "fishing_hours", "pillar": "human", "label": "Total fishing hours (GFW)", "default_weight": 0.5},
        {"id": "wgi.rl", "pillar": "governance", "label": "Rule of law (WGI)", "default_weight": 1.0},
        {"id": "iuu.overall", "pillar": "governance", "label": "Illegal fishing risk (IUU)", "default_weight": 0.5},
        {"id": "dark_fleet_share", "pillar": "governance", "label": "Unmonitored fishing (SAR)", "default_weight": 0.5},
    ],
    "ecosystems": [
        {"id": "protection_gap", "pillar": "wildlife", "label": "Unprotected share", "default_weight": 1.0},
        {"id": "coral_km2", "pillar": "wildlife", "label": "Coral reef area (km²)", "default_weight": 0.4},
        {"id": "seamount_count", "pillar": "wildlife", "label": "Seamount count", "default_weight": 0.4},
        {"id": "area_km2", "pillar": "wildlife", "label": "Ecosystem area (km²)", "default_weight": 0.5},
        {"id": "fishing_intensity", "pillar": "human", "label": "Industrial fishing intensity (GFW)", "default_weight": 1.0},
    ],
    "deep_sea": [
        {"id": "protection_gap", "pillar": "wildlife", "label": "Unprotected share", "default_weight": 1.0},
        {"id": "size_or_activity", "pillar": "wildlife", "label": "Seamount size / active vent", "default_weight": 0.5},
        {"id": "in_mining_claim", "pillar": "human", "label": "Inside seabed mining claim (ISA)", "default_weight": 1.0},
        {"id": "wgi.rl", "pillar": "governance", "label": "Rule of law (WGI)", "default_weight": 1.0},
        {"id": "iuu.overall", "pillar": "governance", "label": "Illegal fishing risk (IUU)", "default_weight": 0.5},
        {"id": "dark_fleet_share", "pillar": "governance", "label": "Unmonitored fishing (SAR)", "default_weight": 0.5},
    ],
}

MAX_LIMIT = 200


def _gov_band(wgi_rl: float | None) -> str | None:
    if wgi_rl is None:
        return None
    if wgi_rl >= 1.0:
        return "High"
    if wgi_rl >= 0.0:
        return "Moderate-high"
    if wgi_rl >= -0.5:
        return "Moderate-low"
    return "Low"


def _parse_dataset_weights(raw: dict[str, float] | str | None, scope: str) -> dict[str, float]:
    out = {d["id"]: float(d["default_weight"]) for d in DATASET_DEFS[scope]}
    if not raw:
        return out
    if isinstance(raw, str):
        for pair in raw.split(","):
            pair = pair.strip()
            if ":" not in pair:
                continue
            k, v = pair.split(":", 1)
            k = k.strip()
            if k in out:
                try:
                    out[k] = max(0.0, min(3.0, float(v)))
                except ValueError:
                    pass
    elif isinstance(raw, dict):
        for k, v in raw.items():
            if k in out and v is not None:
                try:
                    out[k] = max(0.0, min(3.0, float(v)))
                except (TypeError, ValueError):
                    pass
    return out


def _country_gov_lookup(rel: Release, v2: V2Release) -> dict[str, dict[str, Any]]:
    """Build {iso3: {iso3, name, wgi_rl, wgi_se, band, iuu_overall, dark_share}} from context_places."""
    def load():
        t, _ = v2.context()
        if t is None:
            return {}
        wanted = {"wgi.rl", "iuu.overall", "dark.dark_fleet_share_2017_2025", "dark.dark_fleet_share"}
        rows = t.to_pylist()
        by_iso: dict[str, dict[str, Any]] = {}
        for r in rows:
            pid = r.get("place_id") or ""
            mid = r.get("metric_id") or ""
            if not pid.startswith("country:") or mid not in wanted:
                continue
            iso = pid.split(":", 1)[1]
            entry = by_iso.setdefault(
                iso,
                {"iso3": iso, "name": _country_name(rel, iso), "wgi_rl": None, "wgi_se": None,
                 "band": None, "iuu_overall": None, "dark_share": None},
            )
            if r.get("status") != AVAILABLE or r.get("value") is None:
                continue
            val = float(r["value"])
            if mid == "wgi.rl":
                entry["wgi_rl"] = _r(val, 3)
                entry["wgi_se"] = _r(r.get("se"), 3)
                entry["band"] = _gov_band(val)
            elif mid == "iuu.overall":
                entry["iuu_overall"] = _r(val, 3)
            elif mid in ("dark.dark_fleet_share_2017_2025", "dark.dark_fleet_share") and entry["dark_share"] is None:
                entry["dark_share"] = _r(val, 4)
        return by_iso

    return v2._get("priorities:gov_lookup", load)


def _gov_summary(
    rel: Release,
    gov_map: dict[str, dict[str, Any]],
    sovereigns: list[str],
    includes_high_seas: bool,
    *,
    context_only: bool = False,
) -> dict[str, Any]:
    """Summarize governance for a place/site without averaging across countries."""
    if not sovereigns:
        return {
            "scope": "high_seas",
            "label": HIGH_SEAS_GOV_LABEL,
            "note": "International waters · ranked on Wildlife value and Human use only",
            "countries": [],
            "includes_high_seas": True,
            "wgi_rl": None,
            "wgi_se": None,
            "band": None,
            "iuu_overall": None,
            "dark_share": None,
            "in_ranking": False,
        }
    countries = [
        gov_map.get(
            iso,
            {"iso3": iso, "name": _country_name(rel, iso), "wgi_rl": None, "wgi_se": None,
             "band": None, "iuu_overall": None, "dark_share": None},
        )
        for iso in sorted(set(sovereigns))
    ]
    wgi_vals = [c["wgi_rl"] for c in countries if c["wgi_rl"] is not None]
    iuu_vals = [c["iuu_overall"] for c in countries if c["iuu_overall"] is not None]
    dark_vals = [c["dark_share"] for c in countries if c["dark_share"] is not None]
    weakest_c = min(
        (c for c in countries if c["wgi_rl"] is not None),
        key=lambda c: c["wgi_rl"],
        default=countries[0],
    )
    multi = len(countries) > 1
    if context_only:
        note = "Spanning multiple waters — shown for context only" if multi or includes_high_seas else "Shown for context only"
    elif multi:
        note = "Shared area · uses lowest national band"
    elif includes_high_seas:
        note = "Partially in international waters"
    else:
        note = None
    return {
        "scope": "multi_country" if multi else "single_country",
        "label": ", ".join(c["name"] for c in countries) + (" + International waters" if includes_high_seas else ""),
        "note": note,
        "countries": countries[:8],
        "country_count": len(countries),
        "includes_high_seas": includes_high_seas,
        "wgi_rl": weakest_c["wgi_rl"] if wgi_vals else None,
        "wgi_se": weakest_c["wgi_se"] if wgi_vals else None,
        "band": weakest_c["band"] if wgi_vals else None,
        "iuu_overall": max(iuu_vals) if iuu_vals else None,
        "dark_share": max(dark_vals) if dark_vals else None,
        "in_ranking": not context_only,
    }


def _evidence_counts_by_place() -> dict[str, int]:
    try:
        from backend.evidence import web as ev_web
        store = ev_web.get_store()
        return {p["place_id"].lower(): int(p["n"]) for p in store.places()}
    except Exception:  # noqa: BLE001
        return {}


def _briefs_index() -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    by_site: dict[str, list[str]] = {}
    by_place: dict[str, list[str]] = {}
    try:
        for b in list_briefs()["briefs"]:
            bid = b["id"]
            for sid in b.get("site_ids") or []:
                by_site.setdefault(sid, []).append(bid)
            for pid in b.get("place_ids") or []:
                by_place.setdefault(pid.lower(), []).append(bid)
    except Exception:  # noqa: BLE001
        pass
    return by_site, by_place


def _percentiles(values: list[float | None]) -> list[float | None]:
    """Compute [0, 1] percentile ranks over non-None entries (midpoint for ties)."""
    clean = sorted(v for v in values if v is not None)
    n = len(clean)
    if n == 0:
        return [None] * len(values)
    if n == 1:
        return [0.5 if v is not None else None for v in values]
    out: list[float | None] = []
    for v in values:
        if v is None:
            out.append(None)
            continue
        lo = bisect.bisect_left(clean, v)
        hi = bisect.bisect_right(clean, v) - 1
        mid = 0.5 * (lo + hi)
        out.append(mid / (n - 1))
    return out


def _build_sites_items(rel: Release, v2: V2Release, gov_map: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for s in rel.sites:
        fid = str(s.get("feature_id") or "")
        ds = str(s.get("dataset_id") or "")
        area = s.get("area_km2")
        prot = s.get("protected_share")
        hp = s.get("highly_protected_share")
        cov = s.get("mpatlas_coverage")
        strict_gap = (1.0 - float(hp)) if (hp is not None and cov is not None and float(cov) > 0) else None
        fh = s.get("fishing_hours")
        fi = s.get("fishing_intensity")
        uids = [int(u) for u in (s.get("unit_ids") or []) if int(u) in rel.units]
        sov: set[str] = set()
        has_hs = False
        for u in uids:
            un = rel.units[u]
            if un.is_high_seas or not un.sovereigns:
                has_hs = True
            sov.update(un.sovereigns or [])
        if not uids and s.get("iso3"):
            sov.update(str(c) for c in (s.get("iso3") or []) if c)
        if not sov and not uids:
            has_hs = True
        place_ids = _site_place_ids(rel, s)
        places = [{"place_id": pid, "name": rel.places[pid].name} for pid in place_ids if pid in rel.places]
        if has_hs and not sov:
            places.append({"place_id": "highseas:all", "name": "High seas"})
        gov = _gov_summary(rel, gov_map, sorted(sov), has_hs, context_only=False)
        items.append({
            "id": fid,
            "kind": "site",
            "dataset": ds,
            "name": s.get("name") or fid,
            "shortlistable": True,
            "high_seas": has_hs and not sov,
            "is_gap": bool(s.get("is_gap")),
            "area_km2": _r(area, 2),
            "protected_share": _r(prot, 6),
            "highly_protected_share": _r(hp, 6),
            "mpatlas_level": s.get("mpatlas_level"),
            "fishing_intensity": _r(fi, 4),
            "fishing_hours": _r(fh, 1),
            "in_mining_claim": None,
            "mining_types": [],
            "bbox": s.get("bbox"),
            "places": places,
            "place_ids": [p["place_id"] for p in places],
            "iso3": sorted(sov),
            "unit_ids": set(uids),
            "governance": gov,
            "raw_metrics": {
                "protection_gap": (1.0 - float(prot)) if prot is not None else None,
                "area_km2": math.log10(float(area) + 1.0) if area is not None and float(area) > 0 else None,
                "strict_gap": strict_gap,
                "fishing_intensity": float(fi) if fi is not None else None,
                "fishing_hours": math.log10(float(fh) + 1.0) if fh is not None and float(fh) > 0 else None,
                "wgi.rl": gov["wgi_rl"],
                "iuu.overall": gov["iuu_overall"],
                "dark_fleet_share": gov["dark_share"],
            },
        })
    return items


def _build_ecosystem_items(rel: Release, v2: V2Release, gov_map: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    meta = _bioregion_meta(v2)
    stats = _bioregion_stats(rel, v2)
    built = stats is not None and any(b["built"] for b in meta)
    items: list[dict[str, Any]] = []
    for b in meta:
        bid = b["bioregion_id"]
        t = (b.get("type") or "").upper()
        kind = "coastal" if t == "MEOW" else "open_ocean" if t == "PPOW" else "other"
        per = (stats or {}).get("per", {}).get(bid) if built else None
        area = float(per[0]) if per and per[0] else (float(b["area_km2"]) if b.get("area_km2") else None)
        prot_share = (float(per[1]) / area) if (per and area and area > 0) else None
        hp_share = (float(per[2]) / area) if (per and area and area > 0) else None
        fi = (float(per[3]) / area) if (per and per[3] is not None and area and area > 0) else None
        fh = float(per[3]) if (per and per[3] is not None) else None
        uids = [int(u) for u in (b.get("unit_ids") or []) if int(u) in rel.units]
        sov: set[str] = set()
        has_hs = False
        for u in uids:
            un = rel.units[u]
            if un.is_high_seas or not un.sovereigns:
                has_hs = True
            sov.update(un.sovereigns or [])
        gov = _gov_summary(rel, gov_map, sorted(sov), has_hs, context_only=True)
        pid = b.get("place_id") or f"bioregion:{bid}"
        coral = b.get("coral_km2")
        sm_count = b.get("seamount_count")
        items.append({
            "id": str(pid),
            "bioregion_id": bid,
            "kind": kind,
            "dataset": t.lower() or "bioregion",
            "name": b["name"],
            "realm": b.get("realm"),
            "shortlistable": False,
            "high_seas": has_hs and not sov,
            "is_gap": is_gap(prot_share) if prot_share is not None else None,
            "area_km2": _r(area, 2),
            "protected_share": _r(prot_share, 6),
            "highly_protected_share": _r(hp_share, 6),
            "coral_km2": _r(coral, 2),
            "seamount_count": sm_count,
            "fishing_intensity": _r(fi, 4),
            "fishing_hours": _r(fh, 1),
            "in_mining_claim": None,
            "mining_types": [],
            "bbox": b.get("bbox"),
            "places": [{"place_id": pid, "name": b["name"]}] if b.get("place_id") else [],
            "place_ids": [pid] if b.get("place_id") else [],
            "iso3": sorted(sov),
            "unit_ids": set(uids),
            "governance": gov,
            "raw_metrics": {
                "protection_gap": (1.0 - prot_share) if prot_share is not None else None,
                "coral_km2": math.log10(float(coral) + 1.0) if coral is not None and float(coral) > 0 else None,
                "seamount_count": math.log10(float(sm_count) + 1.0) if sm_count is not None and float(sm_count) > 0 else None,
                "area_km2": math.log10(area + 1.0) if area is not None and area > 0 else None,
                "fishing_intensity": fi,
            },
        })
    return items


def _build_deep_sea_items(rel: Release, v2: V2Release, gov_map: dict[str, dict[str, Any]], kind: str | None) -> list[dict[str, Any]]:
    kinds = ["seamount", "vent"] if not kind or kind == "all" else [kind.rstrip("s")]
    items: list[dict[str, Any]] = []
    for k in kinds:
        if k not in ("seamount", "vent"):
            continue
        res = search_deep_sea(k, limit=500, offset=0, rel=rel, v2=v2)
        if res.get("status") == NOT_AVAILABLE_YET and not res["rows"]:
            continue
        # Note: if >500 seamounts/vents exist, iterate pages
        rows = list(res["rows"])
        off = res.get("next_offset")
        while off is not None:
            nxt = search_deep_sea(k, limit=500, offset=off, rel=rel, v2=v2)
            rows.extend(nxt["rows"])
            off = nxt.get("next_offset")
        for r in rows:
            iso = [c for c in (r.get("iso3") or []) if c]
            hs = bool(r.get("high_seas")) or (not iso)
            gov = _gov_summary(rel, gov_map, [] if (hs and not iso) else iso, hs, context_only=False)
            prot = r.get("protected_share")
            area = r.get("area_km2")
            act = r.get("active")
            size_act = (
                math.log10(float(area) + 1.0) if k == "seamount" and area is not None and float(area) > 0
                else (1.0 if act is True else 0.5 if act is False else None) if k == "vent"
                else None
            )
            mc = r.get("in_mining_claim")
            place_ids = [f"country:{c}" for c in iso if f"country:{c}" in rel.places]
            if hs and not iso:
                place_ids.append("highseas:all")
            items.append({
                "id": r["feature_id"],
                "kind": k,
                "dataset": "seamounts" if k == "seamount" else "vents",
                "name": r.get("name") or r["feature_id"],
                "shortlistable": False,
                "high_seas": hs and not iso,
                "is_gap": r.get("is_gap"),
                "area_km2": _r(area, 2),
                "depth_m": r.get("depth_m"),
                "peak_depth_m": r.get("peak_depth_m"),
                "active": act,
                "protected_share": _r(prot, 6),
                "highly_protected_share": None,
                "fishing_intensity": None,
                "fishing_hours": None,
                "in_mining_claim": mc,
                "mining_types": r.get("mining_types") or [],
                "bbox": r.get("bbox"),
                "places": [{"place_id": pid, "name": rel.places[pid].name if pid in rel.places else pid}
                           for pid in place_ids],
                "place_ids": place_ids,
                "place_names": r.get("place_names") or [],
                "iso3": iso,
                "unit_ids": set(),
                "governance": gov,
                "raw_metrics": {
                    "protection_gap": (1.0 - float(prot)) if prot is not None else None,
                    "size_or_activity": size_act,
                    "in_mining_claim": (1.0 if mc else 0.0) if mc is not None else None,
                    "wgi.rl": gov["wgi_rl"],
                    "iuu.overall": gov["iuu_overall"],
                    "dark_fleet_share": gov["dark_share"],
                },
            })
    return items


def _attach_percentiles(items: list[dict[str, Any]], scope: str) -> None:
    for d in DATASET_DEFS[scope]:
        mid = d["id"]
        pcts = _percentiles([it["raw_metrics"].get(mid) for it in items])
        for it, p in zip(items, pcts):
            it.setdefault("pct_metrics", {})[mid] = p


def _score_item(
    it: dict[str, Any],
    scope: str,
    w_wildlife: float,
    w_human: float,
    w_governance: float,
    human_mode: str,
    gov_mode: str,
    ds_weights: dict[str, float],
) -> tuple[float, dict[str, Any]]:
    pcts = it["pct_metrics"]
    by_pillar: dict[str, list[tuple[str, float, float]]] = {"wildlife": [], "human": [], "governance": []}
    enabled_counts = {"wildlife": 0, "human": 0, "governance": 0}

    for d in DATASET_DEFS[scope]:
        mid = d["id"]
        pil = d["pillar"]
        w = ds_weights.get(mid, 0.0)
        if w <= 0:
            continue
        enabled_counts[pil] += 1
        val = pcts.get(mid)
        if val is None:
            continue
        # Orient percentile so 1.0 = higher priority under current direction toggles
        if pil == "human" and human_mode == "conflict":
            val = 1.0 - val
        elif pil == "governance":
            if mid == "wgi.rl":
                if gov_mode == "support":
                    val = 1.0 - val
            else:  # iuu.overall or dark_fleet_share: higher = worse governance
                if gov_mode == "enforce":
                    val = 1.0 - val
        by_pillar[pil].append((mid, val, w))

    pillars_out: dict[str, dict[str, Any]] = {}
    for pil in ("wildlife", "human", "governance"):
        tot = enabled_counts[pil]
        if pil == "governance" and not it["governance"]["in_ranking"]:
            pillars_out[pil] = {
                "score": None,
                "datasets_used": 0,
                "datasets_total": tot,
                "note": it["governance"].get("note"),
            }
            continue
        entries = by_pillar[pil]
        used = len(entries)
        if used == 0:
            pillars_out[pil] = {
                "score": None,
                "datasets_used": 0,
                "datasets_total": tot,
                "note": "No data in this pillar" if tot > 0 else None,
            }
            continue
        wsum = sum(w for _, _, w in entries)
        pscore = sum(v * w for _, v, w in entries) / wsum
        note = f"based on {used} of {tot} datasets" if used < tot else None
        pillars_out[pil] = {
            "score": round(pscore, 6),
            "datasets_used": used,
            "datasets_total": tot,
            "note": note,
        }

    pw = {"wildlife": w_wildlife, "human": w_human, "governance": w_governance}
    if scope == "ecosystems" or not it["governance"]["in_ranking"]:
        pw["governance"] = 0.0

    active = [(p, pillars_out[p]["score"], w) for p, w in pw.items() if w > 0 and pillars_out[p]["score"] is not None]
    if not active:
        return -1.0, pillars_out
    tot_pw = sum(w for _, _, w in active)
    total = sum(s * w for _, s, w in active) / tot_pw
    return round(total, 6), pillars_out


def _rank_order(
    items: list[dict[str, Any]],
    scope: str,
    w_wildlife: float,
    w_human: float,
    w_governance: float,
    human_mode: str,
    gov_mode: str,
    ds_weights: dict[str, float],
) -> tuple[dict[str, int], dict[str, tuple[float, dict[str, Any]]]]:
    scored: list[tuple[float, float, str, dict[str, Any]]] = []
    details: dict[str, tuple[float, dict[str, Any]]] = {}
    for it in items:
        sc, pinfo = _score_item(it, scope, w_wildlife, w_human, w_governance, human_mode, gov_mode, ds_weights)
        details[it["id"]] = (sc, pinfo)
        scored.append((sc, float(it.get("area_km2") or 0.0), it["id"], it))
    scored.sort(key=lambda r: (-r[0], -r[1], r[2]))
    ranks = {r[2]: idx + 1 for idx, r in enumerate(scored)}
    return ranks, details


def rank_priorities(
    scope: str = "sites",
    strategy: str = "balanced",
    w_wildlife: float | None = None,
    w_human: float | None = None,
    w_governance: float | None = None,
    human_mode: str | None = None,
    gov_mode: str | None = None,
    dataset_weights: dict[str, float] | str | None = None,
    place_id: str | None = None,
    dataset: str | None = None,
    unprotected: bool | None = None,
    mining: bool | None = None,
    high_seas: bool | None = None,
    kind: str | None = None,
    q: str | None = None,
    include_territories: bool = True,
    limit: int = 50,
    offset: int = 0,
    *,
    rel: Release | None = None,
    v2: V2Release | None = None,
) -> dict[str, Any]:
    """Unified 3-pillar priority leaderboard across sites, ecosystems, or deep-sea features."""
    rel, v2 = _ctx(rel, v2)
    scope = (scope or "sites").lower()
    if scope not in SCOPES:
        raise InvalidParameter(f"Unknown scope '{scope}'", hint=f"Use one of {', '.join(SCOPES)}")
    strategy = (strategy or "balanced").lower()
    if strategy not in STRATEGIES:
        raise InvalidParameter(f"Unknown strategy '{strategy}'", hint=f"Use one of {', '.join(STRATEGIES)}")
    preset = PRESETS.get(strategy, PRESETS["balanced"])

    ww = float(preset["w_wildlife"] if w_wildlife is None else w_wildlife)
    wh = float(preset["w_human"] if w_human is None else w_human)
    wg = float(preset["w_governance"] if w_governance is None else w_governance)
    for label, val in (("w_wildlife", ww), ("w_human", wh), ("w_governance", wg)):
        if not (0.0 <= val <= 3.0):
            raise InvalidParameter(f"{label} must be between 0 and 3")
    hm = (human_mode or preset["human_mode"]).lower()
    gm = (gov_mode or preset["gov_mode"]).lower()
    if hm not in HUMAN_MODES:
        raise InvalidParameter(f"Unknown human_mode '{hm}'", hint="Use threat or conflict")
    if gm not in GOV_MODES:
        raise InvalidParameter(f"Unknown gov_mode '{gm}'", hint="Use enforce or support")

    limit = max(1, min(int(limit or 50), MAX_LIMIT))
    offset = max(0, int(offset or 0))
    ds_weights = _parse_dataset_weights(dataset_weights, scope)
    gov_map = _country_gov_lookup(rel, v2)

    if scope == "sites":
        all_items = _build_sites_items(rel, v2, gov_map)
    elif scope == "ecosystems":
        all_items = _build_ecosystem_items(rel, v2, gov_map)
    else:
        all_items = _build_deep_sea_items(rel, v2, gov_map, kind)

    _attach_percentiles(all_items, scope)

    # Filter items
    filtered = list(all_items)
    if place_id:
        places, units = resolve_scope(rel, [place_id], include_territories)
        uset = set(units)
        bboxes = [p.bbox for p in places if p.bbox]
        codes = {iso for p in places if p.iso3 for iso in [p.iso3]}
        for u in units:
            codes.update(rel.units[u].territories or rel.units[u].sovereigns)
        kept = []
        for it in filtered:
            if it["unit_ids"]:
                if uset & it["unit_ids"]:
                    kept.append(it)
            elif it["iso3"] and codes & set(it["iso3"]):
                kept.append(it)
            elif it.get("bbox") and any(bbox_intersects(it["bbox"], b) for b in bboxes):
                kept.append(it)
        filtered = kept

    if dataset and scope == "sites":
        wanted_ds = set(split_ids(dataset))
        filtered = [it for it in filtered if it["dataset"] in wanted_ds]
    if kind and scope == "ecosystems" and kind.lower() in ("meow", "ppow"):
        want_k = "coastal" if kind.lower() == "meow" else "open_ocean"
        filtered = [it for it in filtered if it["kind"] == want_k]
    if unprotected is not None:
        filtered = [it for it in filtered if it.get("is_gap") is bool(unprotected)]
    if mining is not None and scope == "deep_sea":
        filtered = [it for it in filtered if it.get("in_mining_claim") is bool(mining)]
    if high_seas is not None:
        filtered = [it for it in filtered if bool(it.get("high_seas")) is bool(high_seas)]
    if q and q.strip():
        ql = q.strip().lower()
        filtered = [
            it for it in filtered
            if ql in (it["name"] or "").lower()
            or ql in (it["dataset"] or "").lower()
            or any(ql in p["name"].lower() for p in it.get("places") or [])
        ]

    # Compute sensitivity across all 4 strategy presets on the filtered scope
    n_filtered = len(filtered)
    top_k = max(1, min(350, math.ceil(n_filtered * 0.2))) if n_filtered >= 4 else 0
    preset_ranks: dict[str, dict[str, int]] = {}
    for pid, pcfg in PRESETS.items():
        ranks_p, _ = _rank_order(
            filtered, scope, pcfg["w_wildlife"], pcfg["w_human"], pcfg["w_governance"],
            pcfg["human_mode"], pcfg["gov_mode"], ds_weights,
        )
        preset_ranks[pid] = ranks_p

    cur_ranks, cur_details = _rank_order(filtered, scope, ww, wh, wg, hm, gm, ds_weights)
    ordered = sorted(filtered, key=lambda it: cur_ranks[it["id"]])

    by_site, by_place = _briefs_index()
    ev_counts = _evidence_counts_by_place()

    page = ordered[offset:offset + limit]
    out_rows: list[dict[str, Any]] = []
    for it in page:
        iid = it["id"]
        rank = cur_ranks[iid]
        bal_rank = preset_ranks["balanced"][iid]
        top_pick = bool(top_k and all(preset_ranks[p][iid] <= top_k for p in PRESETS))
        score, pinfo = cur_details[iid]

        b_ids: list[str] = []
        for b in by_site.get(iid, []):
            if b not in b_ids:
                b_ids.append(b)
        for pid in it["place_ids"]:
            for b in by_place.get(pid.lower(), []):
                if b not in b_ids:
                    b_ids.append(b)
        ev_n = sum(ev_counts.get(pid.lower(), 0) for pid in set(it["place_ids"]))

        row = {k: v for k, v in it.items() if k not in ("raw_metrics", "pct_metrics", "unit_ids")}
        row.update({
            "rank": rank,
            "score": None if score < 0 else score,
            "rank_delta_vs_balanced": bal_rank - rank,
            "top_pick_across_strategies": top_pick,
            "pillars": pinfo,
            "brief_ids": b_ids,
            "evidence_count": ev_n,
        })
        out_rows.append(row)

    return _head(rel, v2) | {
        "scope": scope,
        "strategy": strategy,
        "weights": {"wildlife": ww, "human": wh, "governance": wg},
        "human_mode": hm,
        "gov_mode": gm,
        "dataset_weights": ds_weights,
        "datasets": DATASET_DEFS[scope],
        "presets": PRESETS,
        "governance_in_ranking": scope != "ecosystems",
        "top_pick_threshold": top_k,
        "total": n_filtered,
        "limit": limit,
        "offset": offset,
        "next_offset": offset + limit if offset + limit < n_filtered else None,
        "rows": out_rows,
    }

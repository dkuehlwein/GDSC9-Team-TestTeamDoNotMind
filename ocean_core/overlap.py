"""Where layers overlap (week-4 items 6 and 7; plan.md "Overlap of important-area types").

Faces are unit pieces with one layer combination (faces.parquet), so an overlap is a sum of face
areas, like the indicators. The chosen layers form GROUPS:
  - if they span two or more categories (protected, important, ...): one group per category
    ("where the chosen categories overlap", e.g. MPA or OECM, and EBSA or KBA);
  - else one group per dataset ("where the chosen types overlap", e.g. EBSA and KBA).
mode two_or_more: area in at least two groups (default; the "2+ important-area types" view).
mode all: area in every group (the "only the overlap" layer mode).
The map draws the same areas from tiles/overlap.pmtiles (one 1-flag per dataset on each face).
"""
from __future__ import annotations

from itertools import combinations

from .errors import InvalidParameter
from .indicators import DEFAULT_IMPORTANT, METHOD, _areas, _expand_layer_ids
from .places import resolve_scope, split_ids
from .release import Release

MODES = ("two_or_more", "all")
CATEGORY_LABELS = {"protected": "Already protected", "important": "Should be protected", "pressure": "Pressure"}


def overlap_groups(rel: Release, layers=None) -> tuple[str, list[dict]]:
    """(group_by, groups) for the chosen layer/dataset ids; default every important dataset."""
    ids = split_ids(layers)
    sel = _expand_layer_ids(rel, ids) if ids else [
        l.layer_id for l in rel.layers.values() if l.dataset_id in DEFAULT_IMPORTANT or l.layer_id in DEFAULT_IMPORTANT]
    unknown = [lid for lid in sel if lid not in rel.layers]
    if unknown:
        raise InvalidParameter(f"Unknown layer id(s): {', '.join(unknown)}",
                               hint=f"Known layers: {', '.join(rel.layers)} (GET /api/datasets).", code="unknown_layer")
    cats = list(dict.fromkeys(rel.layers[l].category or "other" for l in sel))
    group_by = "category" if len(cats) >= 2 else "dataset"
    groups: dict[str, dict] = {}
    for lid in sel:
        lay = rel.layers[lid]
        key = (lay.category or "other") if group_by == "category" else (lay.dataset_id or lid)
        g = groups.setdefault(key, {"id": key, "label": CATEGORY_LABELS.get(key, key) if group_by == "category"
                                    else _short(rel, key), "layers": [], "datasets": []})
        g["layers"].append(lid)
        if lay.dataset_id and lay.dataset_id not in g["datasets"]:
            g["datasets"].append(lay.dataset_id)
    return group_by, list(groups.values())


def _short(rel: Release, dataset_id: str) -> str:
    d = rel.datasets_by_id.get(dataset_id) or {}
    return d.get("short_name") or dataset_id.upper()


def compute_overlap(rel: Release, place_ids, layers=None, mode: str = "two_or_more",
                    include_territories: bool = True, include_disputed: bool = False) -> dict:
    if mode not in MODES:
        raise InvalidParameter(f"Unknown mode '{mode}'", hint=f"Use one of: {', '.join(MODES)}.", code="unknown_mode")
    group_by, groups = overlap_groups(rel, layers)
    if len(groups) < 2 and split_ids(layers):
        raise InvalidParameter("An overlap needs two or more datasets or categories",
                               hint="e.g. layers=ebsa,kba (types) or layers=wdpa-mpa,ebsa (categories).",
                               code="overlap_needs_two")
    places, units = resolve_scope(rel, place_ids, include_territories, include_disputed)
    total, by_mask = _areas(rel, units)
    masks = [rel.mask_of(g["layers"]) for g in groups]
    need = 2 if mode == "two_or_more" else len(groups)
    per_group = [0.0] * len(groups)
    pairs = {pair: 0.0 for pair in combinations(range(len(groups)), 2)}
    by_count: dict[int, float] = {}
    union = overlap = 0.0
    for m, a in by_mask:
        hit = [i for i, gm in enumerate(masks) if m & gm]
        if not hit:
            continue
        union += a
        for i in hit:
            per_group[i] += a
        for pair in combinations(hit, 2):
            pairs[pair] += a
        if len(hit) >= 2:
            by_count[len(hit)] = by_count.get(len(hit), 0.0) + a
        if len(hit) >= need:
            overlap += a
    r = lambda v, nd=3: None if v is None else round(v, nd)  # noqa: E731
    assessed = union > 0 and len(groups) >= 2  # one important dataset only: nothing can overlap yet
    caveats = ["indicative_only", "overlap_from_faces"]
    if len(groups) < 2:
        caveats.append("overlap_needs_two_types")
    elif not assessed:
        caveats.append("no_overlap_layers_in_scope")
    if group_by == "category":
        caveats.append("overlap_by_category")
    return {
        "scope": {"place_ids": [p.place_id for p in places], "include_territories": include_territories,
                  "include_disputed": include_disputed, "unit_count": len(units), "area_km2": r(total)},
        "release": rel.release_id, "method": METHOD, "mode": mode, "group_by": group_by,
        "rule": (f"area in at least 2 of the {len(groups)} {group_by} groups" if mode == "two_or_more"
                 else f"area in all {len(groups)} {group_by} groups"),
        "groups": [{**g, "area_km2": r(per_group[i])} for i, g in enumerate(groups)],
        "status": "ok" if assessed else "not_assessed",
        # null (not 0) when no chosen layer touches the scope: there is nothing to overlap.
        "overlap_km2": r(overlap) if assessed else None,
        "union_km2": r(union) if assessed else None,
        "share_of_union": r(overlap / union, 6) if assessed else None,
        "share_of_scope": r(overlap / total, 6) if assessed and total > 0 else None,
        "by_count": {str(k): r(v) for k, v in sorted(by_count.items())},
        "pairs": [{"groups": [groups[i]["id"], groups[j]["id"]], "area_km2": r(a)}
                  for (i, j), a in sorted(pairs.items(), key=lambda kv: -kv[1])],
        "caveats": caveats,
    }

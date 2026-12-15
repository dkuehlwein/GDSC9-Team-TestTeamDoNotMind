"""Place search and scope resolution (places -> de-duplicated atomic unit ids)."""
from __future__ import annotations

from collections.abc import Iterable

from .errors import InvalidParameter, NotFound
from .release import Place, Release
from .text import norm

KIND_ORDER = {"country": 0, "eez": 1, "iho": 2, "region": 3, "subregion": 4, "highseas": 5, "world": 6}
MAX_PLACES_PER_QUERY = 50


def split_ids(values: Iterable[str] | str | None) -> list[str]:
    """Accept repeated params and/or comma-separated values; keep order, drop dups."""
    if values is None:
        return []
    if isinstance(values, str):
        values = [values]
    out: list[str] = []
    for v in values:
        for part in str(v).split(","):
            part = part.strip()
            if part and part not in out:
                out.append(part)
    return out


def _adjective_match(p: Place, qn: str) -> bool:
    """A demonym query ('Spanish') matches the country AND its EEZ by its adjective form,
    so 'Spain' / 'Spanish' also surfaces 'Spanish Exclusive Economic Zone'. The query must
    match the adjective (exact or as a leading word), never just the place name."""
    from .aliases import adjective_norms
    if not qn:
        return False
    adjs = adjective_norms(p.iso3) if p.iso3 else []
    return any(adj and (adj == qn or adj.startswith(qn) or qn.startswith(adj)) for adj in adjs)


def _country_names(rel: Release) -> dict[str, set[str]]:
    """iso3 -> normalised country name and aliases ('norway', 'kingdom of norway', ...)."""
    return {p.iso3: {p.norm_name, *p.norm_aliases} for p in rel.places.values() if p.kind == "country" and p.iso3}


def _score(p: Place, q: str, q_upper: str, countries: dict[str, set[str]] | None = None) -> int:
    if p.iso3 and q_upper == p.iso3.upper():
        return 100 if p.kind == "country" else 95
    if q == p.norm_name:
        return 90
    if q in p.norm_aliases:
        return 85
    if q == norm(p.place_id) or q_upper == p.place_id.upper():
        return 80
    if p.norm_name.startswith(q):
        return 70
    if any(a.startswith(q) for a in p.norm_aliases):
        return 65
    # 'Norway' finds the Norwegian EEZs (named by adjective), ahead of joint regimes that
    # only mention Norway in their name.
    if countries and p.kind == "eez" and p.iso3 and q in countries.get(p.iso3, ()):
        return 60
    words = p.norm_name.split()
    if any(w.startswith(q) for w in words):
        return 55
    if _adjective_match(p, q):
        return 50
    if q in p.norm_name:
        return 40
    if any(q in a for a in p.norm_aliases):
        return 35
    return 0


def _fuzzy_score(p: Place, qn: str) -> float:
    """Best typo similarity 0-1 of the query against the place name and its aliases/words
    (difflib ratio). Used only for `did_you_mean` when nothing matched exactly."""
    import difflib
    cands = [p.norm_name, *p.norm_aliases, *p.norm_name.split()]
    best = 0.0
    for c in cands:
        if not c:
            continue
        r = difflib.SequenceMatcher(None, qn, c).ratio()
        if r > best:
            best = r
    return best


def _candidates(rel: Release, kinds):
    for p in rel.places.values():
        if kinds and p.kind not in kinds:
            continue
        yield p


def search_places(rel: Release, q: str | None = None, kind: str | None = None, limit: int = 10) -> list[dict]:
    return search_places_result(rel, q, kind, limit)["places"]


def search_places_result(rel: Release, q: str | None = None, kind: str | None = None, limit: int = 10) -> dict:
    """Fuzzy, accent/case-insensitive place search.

    - exact/prefix/substring/alias/adjective hits are ranked and returned in `places`,
      sorted by match score then by kind group (country, eez, sea, region, ...);
    - when nothing matches, `did_you_mean` carries the closest few names by typo distance.
    """
    limit = max(1, min(int(limit or 10), 500))
    kinds = set(split_ids(kind)) if kind else None
    qn = norm(q)
    q_upper = (q or "").strip().upper()
    rows = []
    countries = _country_names(rel) if qn else None
    for p in _candidates(rel, kinds):
        s = _score(p, qn, q_upper, countries) if qn else 1
        if s:
            rows.append((-s, KIND_ORDER.get(p.kind, 9), p.name, p))
    rows.sort(key=lambda r: r[:3])
    places = [r[3].brief() for r in rows[:limit]]

    did_you_mean: list[dict] = []
    if not places and qn:
        scored = [(_fuzzy_score(p, qn), p) for p in _candidates(rel, kinds)]
        scored = [(r, p) for r, p in scored if r >= 0.6]
        scored.sort(key=lambda rp: (-rp[0], KIND_ORDER.get(rp[1].kind, 9), rp[1].name))
        did_you_mean = [{"place_id": p.place_id, "kind": p.kind, "name": p.name} for _, p in scored[:5]]
    return {"places": places, "did_you_mean": did_you_mean}


def get_place(rel: Release, place_id: str) -> Place:
    p = rel.places.get(place_id)
    if p is None:
        # tolerate case differences in the prefix/ISO3 ("Country:fra")
        low = place_id.lower()
        p = next((x for x in rel.places.values() if x.place_id.lower() == low), None)
    if p is None and ":" not in place_id:
        # bare ISO3 ("FRA") -> country:FRA; bare "world" -> the world place
        bare = place_id.strip().upper()
        if bare == "WORLD":
            p = rel.places.get("world")
        else:
            p = rel.places.get(f"country:{bare}")
    if p is None:
        raise NotFound(f"Unknown place_id '{place_id}'",
                       hint="Find ids with GET /api/places?q=<name or ISO3> (MCP: search_places).",
                       code="place_not_found")
    return p


def place_detail(rel: Release, place_id: str) -> dict:
    p = get_place(rel, place_id)
    d = p.brief()
    with_terr = place_units(rel, p, include_territories=True)
    without_terr = place_units(rel, p, include_territories=False)
    area_with = round(sum(rel.units[u].area_km2 for u in with_terr), 3)
    area_without = round(sum(rel.units[u].area_km2 for u in without_terr), 3)
    # "sea areas" = the distinct IHO sea pieces this place covers (one unit = one EEZ x IHO piece)
    sea_areas = len({rel.units[u].iho_mrgid or rel.units[u].iho_sea for u in with_terr
                     if rel.units[u].iho_sea or rel.units[u].iho_mrgid})
    territories_included = (p.kind == "country" and len(with_terr) > len(without_terr))
    disputed = disputed_status(rel, [p], True, False)
    d.update(
        disputed_available=disputed["available"], disputed_excluded=disputed["excluded"],
        unit_count=len(p.unit_ids), parent_ids=p.parent_ids, aliases=p.aliases,
        area_km2=area_with,
        sea_area_count=sea_areas,
        territories_included=territories_included,
        area_km2_with_territories=area_with,
        area_km2_without_territories=area_without,
    )
    if territories_included:
        # Frame the home waters, not every overseas territory: Denmark's North Sea, not Greenland.
        d["home_bbox"] = home_bbox(rel, without_terr)
    return d


def home_bbox(rel: Release, units: list[int]) -> list[float] | None:
    """The country's main waters: its plain "<X> Exclusive Economic Zone" (no "(Clipperton
    Island)", "(Alaska)", overlapping claims or joint regimes), plus the other home pieces that
    touch it. Falls back to all home pieces when no EEZ has a plain name."""
    def plain(u: int) -> bool:
        n = rel.units[u].eez_name or ""
        return "(" not in n and not n.startswith(("Overlapping claim", "Joint regime"))

    boxes = {u: rel.unit_bbox[u] for u in units if u in rel.unit_bbox}
    anchor = [u for u in boxes if plain(u)]
    if not anchor:
        return union_bbox(list(boxes.values()))
    core = union_bbox([boxes[u] for u in anchor])
    if core is None or core[2] < core[0]:
        return core
    w, s_, e, n = core[0] - 2, core[1] - 2, core[2] + 2, core[3] + 2
    near = [b for u, b in boxes.items() if u not in anchor and b[0] <= b[2]
            and b[0] <= e and b[2] >= w and b[1] <= n and b[3] >= s_]
    return union_bbox([core, *near])


def union_bbox(boxes: list[list[float]]) -> list[float] | None:
    """Union of [w, s, e, n] boxes, choosing the narrower of the -180..180 and the 0..360
    framing (the same rule as the map's unionBBox), so a Pacific country does not span the globe."""
    boxes = [[b[0], b[1], b[2] + 360 if b[2] < b[0] else b[2], b[3]] for b in boxes if b]
    if not boxes:
        return None

    def merge(bs):
        return [min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs)]

    a = merge(boxes)
    b = merge([[x[0] + 360, x[1], x[2] + 360, x[3]] if x[0] < 0 else x for x in boxes])
    best = b if b[2] - b[0] < a[2] - a[0] else a
    if best[2] - best[0] >= 359:
        return [-180.0, best[1], 180.0, best[3]]
    if best[2] > 180:  # back to -180..180 with west > east across the antimeridian
        best = [best[0] - 360 if best[0] > 180 else best[0], best[1], best[2] - 360, best[3]]
    return [round(v, 4) for v in best]


DISPUTED_PREFIX = "Overlapping claim"


def is_disputed(unit) -> bool:
    """A Marine Regions "Overlapping claim" piece: waters two or more countries claim
    (Falklands / Malvinas, Kuril Islands, Senkaku, ...). Joint regimes are agreed, not disputed."""
    return (unit.eez_name or "").startswith(DISPUTED_PREFIX)


def place_units(rel: Release, p: Place, include_territories: bool = True,
                include_disputed: bool = False) -> list[int]:
    """The unit ids a place covers. A country or territory leaves out disputed waters by
    default (WWF office hours 2026-11-12: exclude them until there is a clear convention),
    unless every one of its pieces is disputed (Taiwan, Ukraine, Western Sahara): then it keeps
    them, with the `disputed_only_waters` caveat, rather than becoming empty."""
    units = [u for u in p.unit_ids if u in rel.units]
    if p.kind == "country" and not include_territories and p.iso3:
        iso = p.iso3.upper()
        units = [u for u in units if iso in (rel.units[u].territories or rel.units[u].sovereigns)]
    if p.kind in ("country", "territory") and not include_disputed:
        kept = [u for u in units if not is_disputed(rel.units[u])]
        if kept:
            units = kept
    return units


def disputed_status(rel: Release, places, include_territories: bool, include_disputed: bool) -> dict:
    """Which disputed pieces the country/territory places in scope have, and what happened to them:
    {available (the toggle changes the result), excluded: [eez names], included: [...],
    only: bool (some place's waters are all disputed)}."""
    excluded: list[str] = []
    included: list[str] = []
    only = False
    changes = False
    for p in places:
        if p.kind not in ("country", "territory"):
            continue
        all_u = place_units(rel, p, include_territories, include_disputed=True)
        disp = [u for u in all_u if is_disputed(rel.units[u])]
        if not disp:
            continue
        names = sorted({rel.units[u].eez_name or "" for u in disp})
        changes = changes or len(disp) < len(all_u)
        if include_disputed:
            included += names
        elif len(disp) == len(all_u):
            only = True
            included += names
        else:
            excluded += names
    return {"available": changes, "excluded": sorted(set(excluded)),
            "included": sorted(set(included)), "only": only}


def resolve_scope(rel: Release, place_ids, include_territories: bool = True,
                  include_disputed: bool = False) -> tuple[list[Place], tuple[int, ...]]:
    ids = split_ids(place_ids)
    if not ids:
        raise InvalidParameter("At least one place_id is required",
                               hint="e.g. place_id=country:FRA; find ids with GET /api/places?q=France")
    if len(ids) > MAX_PLACES_PER_QUERY:
        raise InvalidParameter(f"Too many place_ids ({len(ids)} > {MAX_PLACES_PER_QUERY})",
                               hint="Split the request or use a region place such as region:europe.")
    places = [get_place(rel, i) for i in ids]
    units: set[int] = set()
    for p in places:
        units.update(place_units(rel, p, include_territories, include_disputed))
    return places, tuple(sorted(units))

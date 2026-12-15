"""Find sites by name (week-4 item 3: zoom to a named MPA or important site).

Important sites (EBSA, IMMA, KBA, ...) come from sites.parquet, already in memory.
MPAs and OECMs come from the WDPA feature tables: a small name index (id, name, bbox,
area, status) is read once per release on first use (~18k rows), and one MPA's details are
read from its table on demand, so the server never holds the WDPA attributes in memory.
"""
from __future__ import annotations

import json
import threading

import pyarrow.parquet as pq

from .errors import InvalidParameter
from .places import split_ids
from .release import Release
from .text import norm

PROTECTED_SEARCH = ("wdpa-mpa", "wdpa-oecm")  # MPAtlas zones repeat WDPA names: not searched
MAX_LIMIT = 50
_lock = threading.Lock()


def _protected_index(rel: Release) -> list[tuple]:
    """[(norm_name, feature_id, name, dataset_id, bbox, area_km2, status, iso3)], cached on rel."""
    idx = rel.__dict__.get("_protected_name_index")
    if idx is not None:
        return idx
    with _lock:
        idx = rel.__dict__.get("_protected_name_index")
        if idx is not None:
            return idx
        idx = []
        for ds in PROTECTED_SEARCH:
            p = rel.feature_table_path(ds)
            if p is None:
                continue
            try:
                names = pq.read_schema(p).names
                cols = [c for c in ("feature_id", "name", "bbox", "area_km2", "status", "iso3") if c in names]
                t = pq.read_table(p, columns=cols).to_pydict()
            except Exception:  # noqa: BLE001 - unreadable table: no MPA search, never a 500
                continue
            n = len(t.get("feature_id") or [])
            col = lambda k: t.get(k) or [None] * n  # noqa: E731
            for fid, name, bbox, area, status, iso in zip(col("feature_id"), col("name"), col("bbox"),
                                                         col("area_km2"), col("status"), col("iso3")):
                if fid and name:
                    idx.append((norm(name), str(fid), str(name), ds, list(bbox) if bbox else None,
                                float(area) if isinstance(area, (int, float)) else None, status,
                                list(iso) if isinstance(iso, (list, tuple)) else None))
        rel.__dict__["_protected_name_index"] = idx
    return idx


def searchable_datasets(rel: Release) -> list[str]:
    from .catalog import important_dataset_ids
    out = list(important_dataset_ids(rel))
    out += [ds for ds in PROTECTED_SEARCH if rel.feature_table_path(ds) is not None]
    return out


def _score(n: str, q: str, words: list[str]) -> int | None:
    """0 exact, 1 prefix, 2 a word starts with the query, 3 every query word appears; None = no match."""
    if n == q:
        return 0
    if n.startswith(q):
        return 1
    if f" {q}" in f" {n}":
        return 2
    if all(w in n for w in words):
        return 3
    return None


def search_sites(rel: Release, q: str, dataset: str | None = None, limit: int = 10) -> dict:
    """Important sites, MPAs and OECMs whose name matches `q` (case/accent-insensitive).
    Best match first (exact, prefix, word, contains), then larger sites first."""
    nq = norm(q)
    if len(nq) < 2:
        raise InvalidParameter("q must have at least 2 letters or digits", hint="e.g. q=coral or q=great barrier")
    if limit < 1 or limit > MAX_LIMIT:
        raise InvalidParameter(f"limit must be 1..{MAX_LIMIT}")
    allowed = searchable_datasets(rel)
    wanted = set(split_ids(dataset)) if dataset else set(allowed)
    unknown = wanted - set(allowed)
    if unknown:
        raise InvalidParameter(f"Unknown or unsearchable dataset(s): {', '.join(sorted(unknown))}",
                               hint=f"Searchable: {', '.join(allowed)}.", code="unknown_dataset")
    hits = _match(rel, nq, wanted)
    relaxed = None
    if not hits:
        # "Great Barrier Reef Marine Park" -> "great barrier reef": names in WDPA often lack the
        # generic words people add (eval 2026-12-06b: the chat needed a second search_sites call).
        core = " ".join(w for w in nq.split() if w not in GENERIC_WORDS)
        if len(core) >= 2 and core != nq:
            hits = _match(rel, core, wanted)
            relaxed = core if hits else None
    if not hits:
        # Second try, only when the first found nothing (so earlier matches never change):
        # "Parc National de Taza MPA in Algeria" -> "taza" (eval 2026-12-07c: the chat said it
        # could not find Taza). Drops a trailing "in <place>" and French/Spanish/Italian/
        # Portuguese generic words.
        words = nq.split()
        if "in" in words[1:]:
            cut = len(words) - 1 - words[::-1].index("in")
            if cut > 0:
                words = words[:cut]
        core2 = " ".join(w for w in words if w not in GENERIC_WORDS and w not in FOREIGN_GENERIC_WORDS)
        if len(core2) >= 2 and core2 != nq:
            hits = _match(rel, core2, wanted)
            relaxed = core2 if hits else None
    hits.sort(key=lambda h: (h[0], h[1], h[2]["name"] or ""))
    out = {"query": q, "release": rel.release_id, "datasets": sorted(wanted), "total": len(hits),
           "sites": [h[2] for h in hits[:limit]]}
    if relaxed:
        out["matched_without_generic_words"] = relaxed
    return out


# Words people add to a protected-area name that the official name often lacks.
GENERIC_WORDS = frozenset(
    "the of marine park parks protected area areas mpa mpas national reserve reserves sanctuary "
    "conservation nature natural site sites zone".split())

# The same words in other languages, plus their articles ("Parc naturel marin d'Iroise").
# Used only in the second try, so English names that matched before are untouched.
FOREIGN_GENERIC_WORDS = frozenset(
    "parc parque parco nacional nationale nazionale naturel naturelle naturale marin marina marino "
    "reserva riserva aire protegee protegida protegido de du des la le les el del d l".split())


def _match(rel: Release, nq: str, wanted: set[str]) -> list[tuple]:
    words = nq.split()
    hits: list[tuple] = []
    for s in rel.sites:
        ds = s.get("dataset_id")
        if ds not in wanted:
            continue
        sc = _score(norm(s.get("name")), nq, words)
        if sc is not None:
            hits.append((sc, -(s.get("area_km2") or 0.0), {
                "dataset": ds, "id": s.get("feature_id"), "name": s.get("name"), "kind": "important",
                "area_km2": s.get("area_km2"), "bbox": s.get("bbox"), "protected_share": s.get("protected_share"),
                "is_gap": s.get("is_gap"), "iso3": list(s.get("iso3") or [])}))
    if wanted & set(PROTECTED_SEARCH):
        for n, fid, name, ds, bbox, area, status, iso in _protected_index(rel):
            if ds not in wanted:
                continue
            sc = _score(n, nq, words)
            if sc is not None:
                hits.append((sc, -(area or 0.0), {
                    "dataset": ds, "id": fid, "name": name, "kind": "protected", "area_km2": area, "bbox": bbox,
                    "status": status, "iso3": iso or []}))
    return hits


def protected_site(rel: Release, dataset: str, site_id: str) -> dict | None:
    """One MPA/OECM by id in the same shape as gaps.get_site, or None. Lets the site card,
    ?site= links and get_site open an MPA found with search_sites."""
    ds = dataset
    lay = rel.layers.get(dataset)
    if lay is not None and lay.dataset_id:
        ds = lay.dataset_id
    if ds not in PROTECTED_SEARCH:
        return None
    p = rel.feature_table_path(ds)
    if p is None:
        return None
    wanted = str(site_id)
    ids = list({wanted, f"wdpa:{wanted}", f"{ds}:{wanted}"})
    try:
        names = pq.read_schema(p).names
        cols = [c for c in ("feature_id", "name", "bbox", "area_km2", "status", "designation", "iso3", "attrs")
                if c in names]
        rows = pq.read_table(p, columns=cols, filters=[("feature_id", "in", ids)]).to_pylist()
    except Exception:  # noqa: BLE001
        return None
    if not rows:
        return None
    r = rows[0]
    attrs = {}
    try:
        attrs = json.loads(r.get("attrs") or "{}") or {}
    except (TypeError, ValueError):
        pass
    area = r.get("area_km2")
    if not isinstance(area, (int, float)):
        from .catalog import _area_from_attrs
        area = _area_from_attrs(r.get("attrs")) or None
    places = []
    for iso in r.get("iso3") or []:
        pid = f"country:{iso}"
        if pid in rel.places:
            places.append({"id": pid, "name": rel.places[pid].name})
    # kind=protected: this IS an MPA/OECM, so protected_share/is_gap do not apply (null, not unknown).
    out = {"dataset": ds, "id": r.get("feature_id"), "name": r.get("name"), "area_km2": area,
           "bbox": r.get("bbox"), "kind": "protected", "protected_share": None, "is_gap": None, "places": places,
           "release": rel.release_id}
    for k, v in (("designation", r.get("designation")), ("status", r.get("status")),
                 ("iucn_cat", attrs.get("IUCN_CAT") if isinstance(attrs, dict) else None)):
        if v not in (None, ""):
            out[k] = v
    return out

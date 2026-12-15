"""Marine species ("What lives here") for v2:

Three honest layers, each labelled for what it really is:
1. Known for (`known_for`): qualifying species named by IUCN IMMAs (marine mammals) and
   ISRAs (sharks, rays and chimaeras). Read lightly from `features_imma.parquet` and
   `features_isra.parquet` (`attrs` only, no geometries loaded).
2. Recorded here (`recorded`): precomputed per-place and per-site summaries from OBIS's
   gridded species dataset (`speciesgrids`, OBIS + GBIF) in `release/v2/tables/`. Returns
   `status: "not_available_yet"` cleanly when the laptop build has not run yet.
3. Drawn areas (`species_for_area`): queries OBIS API v3 checklist live through our server
   with strict timeout, polygon simplification, and a bounded LRU+TTL cache. Labelled
   "Live from OBIS"; on failure returns `status: "unavailable"`, never 0.

No per-species IUCN assessment year is shown (speciesgrids carries Red List categories
from the 2023-1 snapshot, not assessment years).
"""
from __future__ import annotations

from collections import OrderedDict
import hashlib
import json
import math
from pathlib import Path
import re
import threading
import time
from typing import Any, Callable
from urllib.parse import quote

import pyarrow.parquet as pq
from shapely.geometry import shape as shp_shape
from shapely.ops import unary_union

from .errors import InvalidParameter, NotFound
from .gaps import get_gaps
from .places import resolve_scope
from .release import Release, get_release

# ---------------------------------------------------------------- Plain groups & Red List

PLAIN_GROUPS: tuple[tuple[str, str], ...] = (
    ("fish", "Fish"),
    ("sharks_rays", "Sharks & rays"),
    ("mammals", "Whales, dolphins & seals"),
    ("seabirds", "Seabirds"),
    ("turtles", "Turtles"),
    ("corals", "Corals & anemones"),
    ("cephalopods", "Octopus & squid"),
    ("invertebrates", "Crabs, worms & shellfish"),
    ("other", "Other marine life"),
)
GROUP_LABELS: dict[str, str] = dict(PLAIN_GROUPS)

GROUP_PRIORITY: dict[str, int] = {
    "mammals": 0,
    "sharks_rays": 1,
    "turtles": 2,
    "seabirds": 3,
    "fish": 4,
    "corals": 5,
    "cephalopods": 6,
    "invertebrates": 7,
    "other": 8,
}

REDLIST_LABELS: dict[str, str] = {
    "CR": "Critically endangered",
    "EN": "Endangered",
    "VU": "Vulnerable",
    "NT": "Near threatened",
    "LC": "Least concern",
    "DD": "Data deficient",
}
THREATENED_CATS = frozenset({"CR", "EN", "VU"})
REDLIST_RANK: dict[str, int] = {"CR": 0, "EN": 1, "VU": 2, "NT": 3, "DD": 4, "LC": 5}

CAVEAT_RECORDED = (
    "Recorded means someone saw it here at least once. It does not mean it lives here all year, "
    "or that unlisted animals are absent. Red List status is for the whole species worldwide."
)

DATA_SNAPSHOT = {
    "speciesgrids": "20261014",
    "obis": "2023-10",
    "gbif": "2024-05",
    "redlist": "2023-1",
}

TYPO_FIXES = {
    "Phoca vitulinavitulina": "Phoca vitulina",
}

# Preferred everyday English names where WoRMS returns archaic/alphabetical synonyms first
# (e.g. "bunch whale" for humpback whale, "grampus" for orca, "blue rorqual" for blue whale).
PREFERRED_COMMON_NAMES: dict[str, str] = {
    "Balaenoptera acutorostrata": "Common minke whale",
    "Balaenoptera bonaerensis": "Antarctic minke whale",
    "Balaenoptera borealis": "Sei whale",
    "Balaenoptera edeni": "Bryde's whale",
    "Balaenoptera musculus": "Blue whale",
    "Balaenoptera physalus": "Fin whale",
    "Megaptera novaeangliae": "Humpback whale",
    "Eubalaena australis": "Southern right whale",
    "Eubalaena glacialis": "North Atlantic right whale",
    "Eubalaena japonica": "North Pacific right whale",
    "Balaena mysticetus": "Bowhead whale",
    "Physeter macrocephalus": "Sperm whale",
    "Orcinus orca": "Orca (killer whale)",
    "Delphinus delphis": "Common dolphin",
    "Tursiops truncatus": "Bottlenose dolphin",
    "Tursiops aduncus": "Indo-Pacific bottlenose dolphin",
    "Stenella longirostris": "Spinner dolphin",
    "Stenella coeruleoalba": "Striped dolphin",
    "Stenella attenuata": "Pantropical spotted dolphin",
    "Globicephala melas": "Long-finned pilot whale",
    "Globicephala macrorhynchus": "Short-finned pilot whale",
    "Grampus griseus": "Risso's dolphin",
    "Phocoena phocoena": "Harbour porpoise",
    "Phocoena sinus": "Vaquita",
    "Halichoerus grypus": "Grey seal",
    "Phoca vitulina": "Harbour seal",
    "Monachus monachus": "Mediterranean monk seal",
    "Neomonachus schauinslandi": "Hawaiian monk seal",
    "Dugong dugon": "Dugong",
    "Trichechus manatus": "West Indian manatee",
    "Odobenus rosmarus": "Walrus",
    "Delphinapterus leucas": "Beluga whale",
    "Monodon monoceros": "Narwhal",
    "Eschrichtius robustus": "Grey whale",
    "Ziphius cavirostris": "Cuvier's beaked whale",
    "Cetorhinus maximus": "Basking shark",
    "Rhincodon typus": "Whale shark",
    "Carcharodon carcharias": "Great white shark",
    "Galeorhinus galeus": "Tope shark",
    "Dipturus batis": "Common skate",
    "Dipturus intermedius": "Flapper skate",
    "Sphyrna lewini": "Scalloped hammerhead",
    "Sphyrna mokarran": "Great hammerhead",
    "Mobula birostris": "Giant manta ray",
    "Mobula alfredi": "Reef manta ray",
    "Pristis pristis": "Largetooth sawfish",
    "Somniosus microcephalus": "Greenland shark",
    "Squalus acanthias": "Spurdog",
    "Alopias vulpinus": "Common thresher shark",
    "Isurus oxyrinchus": "Shortfin mako",
    "Prionace glauca": "Blue shark",
    "Gadus morhua": "Atlantic cod",
    "Melanogrammus aeglefinus": "Haddock",
    "Fratercula arctica": "Atlantic puffin",
    "Rissa tridactyla": "Black-legged kittiwake",
    "Alosa alosa": "Allis shad",
    "Chelonia mydas": "Green sea turtle",
    "Caretta caretta": "Loggerhead sea turtle",
    "Eretmochelys imbricata": "Hawksbill sea turtle",
    "Dermochelys coriacea": "Leatherback sea turtle",
}

MAX_SPECIES_LIMIT = 200
_OBIS_BASE = "https://api.obis.org/v3"
_OBIS_TIMEOUT_S = 8.0
_OBIS_CACHE_MAX = 128
_OBIS_CACHE_TTL_S = 3600.0
_MAX_WKT_CHARS = 3500

_cache_lock = threading.Lock()
_obis_cache: OrderedDict[str, tuple[float, dict[str, Any]]] = OrderedDict()

_names_cache: dict[str, dict[str, Any]] | None = None
_known_for_cache: dict[str, dict[str, tuple[str, list[str]]]] = {}
_v2_summary_cache: dict[str, Any] = {}  # path -> (_Summaries, catalog) | None


def clean_latin(name: str) -> str:
    s = re.sub(r"\s+", " ", str(name or "").strip())
    s = TYPO_FIXES.get(s, s)
    s = re.sub(r"\s+spp?\.?$", "", s, flags=re.IGNORECASE).strip()
    return s


def classify_group(
    class_name: str | None = None,
    order_name: str | None = None,
    phylum_name: str | None = None,
    fallback: str = "other",
) -> str:
    c = (class_name or "").strip().lower()
    o = (order_name or "").strip().lower()
    p = (phylum_name or "").strip().lower()

    if c in ("elasmobranchii", "holocephali", "chondrichthyes"):
        return "sharks_rays"
    if c == "mammalia":
        return "mammals"
    if c == "aves":
        return "seabirds"
    if o == "testudines" or c in ("reptilia", "testudines"):
        return "turtles"
    if c in ("teleostei", "actinopteri", "actinopterygii", "myxini", "petromyzonti", "coelacanthi", "dipneusti"):
        return "fish"
    if c == "anthozoa" or (p == "cnidaria" and c in ("hydrozoa", "anthozoa")):
        return "corals"
    if c == "cephalopoda":
        return "cephalopods"
    if p in ("arthropoda", "mollusca", "annelida", "echinodermata", "porifera", "bryozoa", "brachiopoda", "cnidaria"):
        return "invertebrates"
    return fallback if fallback in GROUP_LABELS else "other"


def wikimedia_thumb_url(filename: str | None, width: int = 320) -> str | None:
    if not filename:
        return None
    clean = str(filename).strip().replace(" ", "_")
    if not clean:
        return None
    if clean.startswith("File:"):
        clean = clean[5:]
    return f"https://commons.wikimedia.org/wiki/Special:FilePath/{quote(clean)}?width={int(width)}"


def obis_taxon_url(aphia_id: int | None) -> str | None:
    return f"https://obis.org/taxon/{int(aphia_id)}" if aphia_id else None


def iucn_search_url(scientific_name: str | None) -> str | None:
    if not scientific_name:
        return None
    return f"https://www.iucnredlist.org/search?query={quote(scientific_name)}&searchType=species"


def survey_effort(
    record_count: int | None,
    cells_sampled: int | None = None,
    cells_total: int | None = None,
    first_year: int | None = None,
    last_year: int | None = None,
) -> dict[str, Any] | None:
    if record_count is None:
        return None
    rec = max(0, int(record_count))
    cov: float | None = None
    if cells_sampled is not None and cells_total and cells_total > 0:
        cov = min(1.0, max(0.0, float(cells_sampled) / float(cells_total)))

    if rec < 100 or (cov is not None and cov < 0.03 and rec < 500):
        level = "barely_surveyed"
        label = "Barely surveyed"
        detail = f"Fewer than 100 records ({rec:,})" if rec < 100 else f"{rec:,} records across {round(cov * 100)}% of sea cells"
    elif (rec >= 1000 and (cov is None or cov >= 0.25)) or rec >= 5000:
        level = "well_surveyed"
        label = "Well surveyed"
        if cov is not None:
            detail = f"{rec:,} records · {round(cov * 100)}% of sea cells sampled"
        else:
            detail = f"{rec:,} records"
    else:
        level = "moderately_surveyed"
        label = "Moderately surveyed"
        if cov is not None:
            detail = f"{rec:,} records · {round(cov * 100)}% of sea cells sampled"
        else:
            detail = f"{rec:,} records"

    if first_year and last_year:
        years = f"{first_year}–{last_year}" if first_year != last_year else str(last_year)
        detail = f"{detail} ({years})"

    return {
        "level": level,
        "label": label,
        "detail": detail,
        "record_count": rec,
        "cells_sampled": cells_sampled,
        "cells_total": cells_total,
        "cell_coverage": round(cov, 4) if cov is not None else None,
        "first_year": first_year,
        "last_year": last_year,
    }


def is_headline_eligible(item: dict[str, Any]) -> bool:
    """Hide single-record pre-1950 observations from headline cards (still kept in full list)."""
    recs = item.get("records")
    last_year = item.get("last_year")
    if recs is not None and int(recs) <= 1 and last_year is not None and int(last_year) < 1950:
        return False
    return True


def headline_sort_key(item: dict[str, Any]) -> tuple:
    """Headline order for non-experts: animals with a common name first, then threatened ones,
    then familiar groups (mammals, sharks & rays, turtles, seabirds...), then Red List rank and
    records. Without the first key, obscure threatened fish with Latin names only filled the cards."""
    unnamed = 0 if item.get("common_name") else 1
    cat = (item.get("redlist_category") or "").upper()
    is_threat = 0 if cat in THREATENED_CATS else 1
    rl_rank = REDLIST_RANK.get(cat, 9)
    grp_rank = GROUP_PRIORITY.get(item.get("group") or "other", 9)
    recs = -(int(item.get("records") or 0))
    name = (item.get("common_name") or item.get("scientific_name") or "").lower()
    return (unnamed, is_threat, grp_rank, rl_rank, recs, name)


# ---------------------------------------------------------------- Common names & Known-for index

def _load_common_names() -> dict[str, dict[str, Any]]:
    global _names_cache
    if _names_cache is not None:
        return _names_cache
    path = Path(__file__).parent / "species_names.json"
    if path.exists():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            _names_cache = raw.get("species", {}) if isinstance(raw, dict) else {}
        except Exception:
            _names_cache = {}
    else:
        _names_cache = {}
    return _names_cache


def _nice_common_name(sci: str, raw_common: str | None) -> str | None:
    if sci in PREFERRED_COMMON_NAMES:
        return PREFERRED_COMMON_NAMES[sci]
    if not raw_common:
        return None
    s = raw_common.strip()
    if not s:
        return None
    # Sentence-case all-lowercase WoRMS names ("basking shark" -> "Basking shark")
    if s == s.lower():
        return s[0].upper() + s[1:]
    return s


def lookup_species_meta(scientific_name: str, fallback_group: str = "other") -> dict[str, Any]:
    sci = clean_latin(scientific_name)
    entry = _load_common_names().get(sci) or {}
    grp = entry.get("group") or fallback_group
    if grp not in GROUP_LABELS:
        grp = fallback_group if fallback_group in GROUP_LABELS else "other"
    aphia_id = entry.get("aphia_id")
    return {
        "scientific_name": sci,
        "common_name": _nice_common_name(sci, entry.get("common")),
        "aphia_id": int(aphia_id) if aphia_id else None,
        "group": grp,
        "group_label": GROUP_LABELS[grp],
        "obis_url": obis_taxon_url(aphia_id),
        "redlist_url": iucn_search_url(sci),
    }


def _load_known_for_index(rel: Release) -> dict[str, tuple[str, list[str]]]:
    """Map feature_id -> (dataset_id, [clean scientific names]) for IMMAs and ISRAs.

    Reads only `feature_id` and `attrs` columns (skips geometry), keeping memory tiny.
    """
    key = str(rel.root)
    if key in _known_for_cache:
        return _known_for_cache[key]

    idx: dict[str, tuple[str, list[str]]] = {}
    tables = rel.root / "tables"

    imma_p = tables / "features_imma.parquet"
    if imma_p.exists():
        t = pq.read_table(imma_p, columns=["feature_id", "attrs"])
        for fid, raw_attrs in zip(t["feature_id"].to_pylist(), t["attrs"].to_pylist()):
            try:
                attrs = json.loads(raw_attrs) if isinstance(raw_attrs, str) else (raw_attrs or {})
            except Exception:
                attrs = {}
            qsp = attrs.get("Qualifying Sp") or ""
            seen: list[str] = []
            for part in str(qsp).split(","):
                c = clean_latin(part)
                if c and c not in seen:
                    seen.append(c)
            if seen:
                idx[str(fid)] = ("imma", seen)

    isra_p = tables / "features_isra.parquet"
    if isra_p.exists():
        t = pq.read_table(isra_p, columns=["feature_id", "attrs"])
        for fid, raw_attrs in zip(t["feature_id"].to_pylist(), t["attrs"].to_pylist()):
            try:
                attrs = json.loads(raw_attrs) if isinstance(raw_attrs, str) else (raw_attrs or {})
            except Exception:
                attrs = {}
            sp = attrs.get("Species") or []
            if isinstance(sp, str):
                sp = [p.strip() for p in sp.split(",") if p.strip()]
            seen = []
            for part in sp:
                c = clean_latin(str(part))
                if c and c not in seen:
                    seen.append(c)
            if seen:
                idx[str(fid)] = ("isra", seen)

    _known_for_cache[key] = idx
    return idx


def known_for_site(rel: Release, site_id: str, include_isra: bool = True) -> dict[str, Any]:
    idx = _load_known_for_index(rel)
    hit = idx.get(site_id)
    if not hit:
        # Try matching bare id suffix if user passed without prefix
        for fid, val in idx.items():
            if fid.split(":", 1)[-1] == site_id:
                hit = val
                site_id = fid
                break
    if not hit:
        return {"status": "available", "species": [], "sources": [], "site_count": 0}
    ds, names = hit
    if ds == "isra" and not include_isra:
        return {"status": "available", "species": [], "sources": [], "site_count": 0}
    fallback_group = "mammals" if ds == "imma" else "sharks_rays"
    species = []
    for sci in names:
        meta = lookup_species_meta(sci, fallback_group=fallback_group)
        species.append({
            **meta,
            "sources": [ds],
            "site_count": 1,
        })
    return {
        "status": "available",
        "species": species,
        "sources": [ds],
        "site_count": 1,
        "isra_included": ds == "isra",
    }


def known_for_place(
    rel: Release,
    place_id: str,
    include_territories: bool = True,
    include_isra: bool = True,
) -> dict[str, Any]:
    known_ds = {s.get("dataset_id") for s in rel.sites} | set(rel.datasets_by_id)
    wanted = [d for d in ("imma", "isra") if (d != "isra" or include_isra) and d in known_ds]
    if not wanted:
        return {"status": "available", "species": [], "sources": [], "site_count": 0, "isra_included": False}
    gaps = get_gaps(rel, [place_id], dataset=",".join(wanted), include_territories=include_territories, limit=500)
    idx = _load_known_for_index(rel)

    by_sci: dict[str, dict[str, Any]] = {}
    sources_used: set[str] = set()
    matching_sites = 0

    for s in gaps.get("sites") or []:
        fid = s.get("id")
        hit = idx.get(fid)
        if not hit:
            continue
        ds, names = hit
        if ds == "isra" and not include_isra:
            continue
        matching_sites += 1
        sources_used.add(ds)
        fallback_group = "mammals" if ds == "imma" else "sharks_rays"
        for sci in names:
            rec = by_sci.get(sci)
            if rec is None:
                meta = lookup_species_meta(sci, fallback_group=fallback_group)
                rec = {**meta, "sources": {ds}, "site_count": 1}
                by_sci[sci] = rec
            else:
                rec["sources"].add(ds)
                rec["site_count"] += 1

    rows = []
    for rec in by_sci.values():
        rows.append({**rec, "sources": sorted(rec["sources"])})
    rows.sort(key=lambda r: (-r["site_count"], (r["common_name"] or r["scientific_name"]).lower()))

    return {
        "status": "available",
        "species": rows,
        "sources": sorted(sources_used),
        "site_count": matching_sites,
        "isra_included": "isra" in sources_used,
    }


# ---------------------------------------------------------------- Precomputed Recorded-here (v2 tables)

def _v2_root(rel: Release) -> Path:
    return rel.root / "v2" / "tables"


class _Summaries:
    """species_summaries.parquet read one entity at a time (filter pushdown) with a small LRU.

    Since 2026-12-13 the table also has a row per MPA, OECM, seamount and vent field (~33,000
    rows); held as Python dicts that was ~230 MB, too much for the 512 MB server, so rows are
    read on demand like species_lists.parquet."""

    MAX = 512

    def __init__(self, path: Path):
        self.path = path
        self._lru: OrderedDict[str, dict[str, Any] | None] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, entity_id: str) -> dict[str, Any] | None:
        with self._lock:
            if entity_id in self._lru:
                self._lru.move_to_end(entity_id)
                return self._lru[entity_id]
        rows = pq.read_table(self.path, filters=[("entity_id", "==", entity_id)]).to_pylist()
        row = rows[0] if rows else None
        with self._lock:
            self._lru[entity_id] = row
            while len(self._lru) > self.MAX:
                self._lru.popitem(last=False)
        return row


def _load_v2_species_tables(
    rel: Release,
) -> tuple[_Summaries, dict[int, dict[str, Any]]] | None:
    tdir = _v2_root(rel)
    key = str(tdir)
    if key in _v2_summary_cache:
        return _v2_summary_cache[key]

    sum_p = tdir / "species_summaries.parquet"
    cat_p = tdir / "species_catalog.parquet"
    if not sum_p.exists() or not cat_p.exists():
        _v2_summary_cache[key] = None
        return None

    cat_rows = pq.read_table(cat_p).to_pylist()
    catalog: dict[int, dict[str, Any]] = {}
    for r in cat_rows:
        aid = int(r["aphia_id"])
        catalog[aid] = r

    _v2_summary_cache[key] = (_Summaries(sum_p), catalog)
    return _v2_summary_cache[key]


def _format_catalog_species(
    cat_row: dict[str, Any],
    records: int | None = None,
    first_year: int | None = None,
    last_year: int | None = None,
) -> dict[str, Any]:
    aid = int(cat_row["aphia_id"])
    sci = cat_row.get("scientific_name") or ""
    grp = cat_row.get("group") or "other"
    rl = (cat_row.get("redlist_category") or "").upper() or None
    photo_file = cat_row.get("photo_file") or None
    return {
        "aphia_id": aid,
        "scientific_name": sci,
        "common_name": cat_row.get("common_name") or None,
        "group": grp,
        "group_label": GROUP_LABELS.get(grp, "Other marine life"),
        "redlist_category": rl,
        "redlist_label": REDLIST_LABELS.get(rl, rl) if rl else None,
        "is_threatened": bool(rl in THREATENED_CATS),
        "records": int(records) if records is not None else None,
        "first_year": int(first_year) if first_year is not None else None,
        "last_year": int(last_year) if last_year is not None else None,
        "photo": {
            "url": wikimedia_thumb_url(photo_file, 320),
            "author": cat_row.get("photo_author") or None,
            "licence": cat_row.get("photo_licence") or None,
        } if photo_file else None,
        "obis_url": obis_taxon_url(aid),
        "redlist_url": iucn_search_url(sci),
    }


def _query_entity_species_list(
    rel: Release,
    entity_id: str,
    catalog: dict[int, dict[str, Any]],
    group: str | None = None,
    threatened_only: bool = False,
    q: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[int, list[dict[str, Any]]]:
    """Read an entity's species list on demand from Parquet (never loads full table in RAM)."""
    list_p = _v2_root(rel) / "species_lists.parquet"
    if not list_p.exists():
        return 0, []
    t = pq.read_table(list_p, filters=[("entity_id", "==", entity_id)])
    rows = t.to_pylist()
    q_low = (q or "").strip().lower()

    matched: list[dict[str, Any]] = []
    for r in rows:
        cat_row = catalog.get(int(r["aphia_id"]))
        if not cat_row:
            continue
        item = _format_catalog_species(
            cat_row,
            records=r.get("records"),
            first_year=r.get("first_year"),
            last_year=r.get("last_year"),
        )
        if group and item["group"] != group:
            continue
        if threatened_only and not item["is_threatened"]:
            continue
        if q_low:
            hay = f"{item['common_name'] or ''} {item['scientific_name']} {item['group_label']}".lower()
            if q_low not in hay:
                continue
        matched.append(item)

    matched.sort(key=headline_sort_key)
    total = len(matched)
    return total, matched[offset : offset + limit]


def get_species(
    rel: Release | None = None,
    *,
    place_id: str | None = None,
    site_id: str | None = None,
    group: str | None = None,
    threatened_only: bool = False,
    q: str | None = None,
    include_isra: bool = True,
    include_territories: bool = True,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """Return Known-for + Recorded-here marine species for a place or important site."""
    rel = rel or get_release()
    if bool(place_id) == bool(site_id):
        raise InvalidParameter(
            "Pass either place_id or site_id (not both).",
            hint="Example: /api/v2/species?place_id=iho:north-sea or ?site_id=imma:...",
        )
    if group and group not in GROUP_LABELS:
        raise InvalidParameter(
            f"Unknown species group '{group}'.",
            hint=f"Valid groups: {', '.join(GROUP_LABELS.keys())}",
        )
    limit = max(1, min(int(limit), MAX_SPECIES_LIMIT))
    offset = max(0, int(offset))

    entity_id: str
    entity_name: str
    entity_kind: str

    if site_id:
        # One site key for every client: "<layer or dataset>:<id>" (docs/wiki/architecture.md).
        # The same resolver as GET /api/sites, so MPAs/OECMs (`wdpa-mpa:<id>`), seamounts and
        # vents get their real name, never the raw key (2026-12-13: "Wildlife in wdpa-mpa:555637887").
        site = resolve_site(rel, site_id)
        entity_id = site["key"]
        entity_name = site["name"] or site_id
        entity_kind = f"site:{site['dataset']}" if site["dataset"] else "site"
        kf = known_for_site(rel, entity_id, include_isra=include_isra)
    else:
        assert place_id is not None
        places, _ = resolve_scope(rel, [place_id], include_territories=include_territories)
        p = places[0]
        entity_id = p.place_id
        entity_name = p.name
        entity_kind = p.kind
        kf = known_for_place(rel, p.place_id, include_territories=include_territories, include_isra=include_isra)

    v2_rel = _v2_release_id(rel)
    tables = _load_v2_species_tables(rel)

    if tables is None:
        recorded: dict[str, Any] = {
            "status": "not_available_yet",
            "source": "speciesgrids",
            "source_label": "Precomputed from OBIS + GBIF",
            "species_count": None,
            "threatened_count": None,
            "redlist_counts": None,
            "survey_effort": None,
            "groups": {},
            "headline": [],
            "total": 0,
            "items": [],
            "snapshot": DATA_SNAPSHOT,
            "note": (
                "Recorded species summaries are not built into this release yet. "
                "Known-for species from IMMAs and ISRAs are shown above, and drawn areas query OBIS live."
            ),
        }
    else:
        summaries, catalog = tables
        row = summaries.get(entity_id)
        if row is None and site_id:
            recorded = _not_measured(
                "This release has no recorded-species count for this site. Places, important wildlife "
                "areas, protected areas, seamounts and vent fields are counted from the 2026-12-13 "
                "species build on; older releases count only places and important wildlife areas."
            )
        elif row is None:
            recorded = {
                "status": "not_assessed",
                "source": "speciesgrids",
                "source_label": "Precomputed from OBIS + GBIF",
                "species_count": None,
                "threatened_count": None,
                "redlist_counts": None,
                "survey_effort": None,
                "groups": {},
                "headline": [],
                "total": 0,
                "items": [],
                "snapshot": DATA_SNAPSHOT,
                "note": "No OBIS gridded species summary was computed for this area.",
            }
        else:
            effort = survey_effort(
                row.get("record_count"),
                row.get("cells_sampled"),
                row.get("cells_total"),
                row.get("first_year"),
                row.get("last_year"),
            )
            raw_headline = row.get("headline_json") or "[]"
            try:
                hl_entries = json.loads(raw_headline) if isinstance(raw_headline, str) else list(raw_headline)
            except Exception:
                hl_entries = []
            headline: list[dict[str, Any]] = []
            for he in hl_entries:
                cat_row = catalog.get(int(he["aphia_id"]))
                if not cat_row:
                    continue
                item = _format_catalog_species(
                    cat_row,
                    records=he.get("records"),
                    first_year=he.get("first_year"),
                    last_year=he.get("last_year"),
                )
                if is_headline_eligible(item):
                    headline.append(item)

            raw_groups = row.get("groups_json") or "{}"
            try:
                groups = json.loads(raw_groups) if isinstance(raw_groups, str) else dict(raw_groups)
            except Exception:
                groups = {}

            total_filtered, items = _query_entity_species_list(
                rel,
                entity_id,
                catalog,
                group=group,
                threatened_only=threatened_only,
                q=q,
                limit=limit,
                offset=offset,
            )
            # Fall back to headline if species_lists.parquet is omitted
            if not items and not (_v2_root(rel) / "species_lists.parquet").exists():
                filtered_hl = [
                    x for x in headline
                    if (not group or x["group"] == group)
                    and (not threatened_only or x["is_threatened"])
                    and (not q or q.lower() in f"{x['common_name'] or ''} {x['scientific_name']}".lower())
                ]
                total_filtered = len(filtered_hl)
                items = filtered_hl[offset : offset + limit]

            recorded = {
                "status": "available",
                "source": "speciesgrids",
                "source_label": "Precomputed from OBIS + GBIF",
                "species_count": int(row.get("species_count") or 0),
                "threatened_count": int(row.get("threatened_count") or 0),
                "redlist_counts": {
                    "CR": int(row.get("cr_count") or 0),
                    "EN": int(row.get("en_count") or 0),
                    "VU": int(row.get("vu_count") or 0),
                },
                "survey_effort": effort,
                "groups": groups,
                "headline": headline[:12],
                "total": total_filtered,
                "items": items,
                "snapshot": DATA_SNAPSHOT,
                "note": None,
            }

    return {
        "release": rel.release_id,
        "v2_release": v2_rel,
        "scope": "site" if site_id else "place",
        "entity_id": entity_id,
        "name": entity_name,
        "kind": entity_kind,
        "known_for": kf,
        "recorded": recorded,
        "groups_meta": [{"id": gid, "label": glabel} for gid, glabel in PLAIN_GROUPS],
        "caveat": CAVEAT_RECORDED,
    }


def _not_measured(note: str) -> dict[str, Any]:
    """`recorded` for an entity the release has no summary for: null counts, never 0."""
    return {
        "status": "not_assessed",
        "source": "speciesgrids",
        "source_label": "Precomputed from OBIS + GBIF",
        "species_count": None,
        "threatened_count": None,
        "redlist_counts": None,
        "survey_effort": None,
        "groups": {},
        "headline": [],
        "total": 0,
        "items": [],
        "snapshot": DATA_SNAPSHOT,
        "note": note,
    }


def resolve_site(rel: Release, site_id: str) -> dict[str, Any]:
    """`{key, dataset, name}` for a site key. Accepts `<layer>:<id>` (`wdpa-mpa:555637887`), the
    tile id (`ebsa:WC_13`, `seamounts:S1`) and the tiles' shared `wdpa:<id>`. `key` is the id
    the release tables use (`species_summaries.entity_id`, `sites.feature_id`) for important
    sites, else the layer-named key. Unknown sites keep the raw key and a null name."""
    from .gaps import get_site

    raw = str(site_id).strip()
    if ":" not in raw:
        hit = next((s for s in rel.sites if str(s.get("feature_id", "")).split(":", 1)[-1] == raw), None)
        if hit:
            return {"key": hit["feature_id"], "dataset": hit.get("dataset_id"), "name": hit.get("name")}
        return {"key": raw, "dataset": None, "name": None}
    prefix, rest = raw.split(":", 1)
    candidates = ["wdpa-mpa", "wdpa-oecm"] if prefix == "wdpa" else [prefix]
    for ds in candidates:
        try:
            s = get_site(rel, ds, rest)
        except NotFound:
            continue
        dataset = s.get("dataset") or ds
        fid = str(s.get("id") or raw)
        # Important sites are keyed by their feature_id; MPAs/OECMs by "<layer>:<id>".
        key = f"{dataset}:{fid.split(':', 1)[1]}" if fid.startswith("wdpa:") else fid
        return {"key": key, "dataset": dataset, "name": s.get("name")}
    return {"key": raw, "dataset": prefix if prefix != "wdpa" else None, "name": None}


def _v2_release_id(rel: Release) -> str | None:
    p = rel.root / "v2" / "manifest.json"
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8")).get("release_id")
    except Exception:
        return None


# ---------------------------------------------------------------- Live OBIS for drawn areas

def _extract_polygon_wkt(geojson: Any) -> str:
    """Extract a clean, simplified WKT polygon/multipolygon from GeoJSON."""
    if not isinstance(geojson, dict):
        raise InvalidParameter("GeoJSON must be a JSON object.", code="invalid_geojson")
    gtype = geojson.get("type")
    geoms = []
    if gtype == "FeatureCollection":
        for f in geojson.get("features") or []:
            if isinstance(f, dict) and f.get("geometry"):
                geoms.append(shp_shape(f["geometry"]))
    elif gtype == "Feature":
        if geojson.get("geometry"):
            geoms.append(shp_shape(geojson["geometry"]))
    elif gtype in ("Polygon", "MultiPolygon"):
        geoms.append(shp_shape(geojson))
    else:
        raise InvalidParameter(
            f"Unsupported GeoJSON type '{gtype}'.",
            hint="Pass a Polygon, MultiPolygon, Feature, or FeatureCollection.",
            code="invalid_geojson",
        )
    if not geoms:
        raise InvalidParameter("No polygon geometry found in GeoJSON.", code="invalid_geojson")

    merged = unary_union(geoms)
    if merged.is_empty:
        raise InvalidParameter("Geometry is empty.", code="invalid_geojson")

    # Round & simplify if needed to stay under URL length limits for OBIS GET queries.
    wkt = _rounded_wkt(merged, decimals=4)
    tol = 0.01
    while len(wkt) > _MAX_WKT_CHARS and tol <= 2.0:
        simplified = merged.simplify(tol, preserve_topology=True)
        if not simplified.is_empty:
            wkt = _rounded_wkt(simplified, decimals=3)
        tol *= 2.5
    if len(wkt) > _MAX_WKT_CHARS:
        # Final fallback: bounding box envelope
        wkt = _rounded_wkt(merged.envelope, decimals=3)
    return wkt


def _rounded_wkt(geom, decimals: int = 4) -> str:
    raw = geom.wkt
    return re.sub(r"-?\d+\.\d+", lambda m: f"{float(m.group(0)):.{decimals}f}".rstrip("0").rstrip("."), raw)


def _obis_cache_get(key: str) -> dict[str, Any] | None:
    now = time.monotonic()
    with _cache_lock:
        hit = _obis_cache.get(key)
        if hit is None:
            return None
        ts, val = hit
        if now - ts > _OBIS_CACHE_TTL_S:
            _obis_cache.pop(key, None)
            return None
        _obis_cache.move_to_end(key)
        return val


def _obis_cache_put(key: str, val: dict[str, Any]) -> None:
    with _cache_lock:
        _obis_cache[key] = (time.monotonic(), val)
        _obis_cache.move_to_end(key)
        while len(_obis_cache) > _OBIS_CACHE_MAX:
            _obis_cache.popitem(last=False)


def _fetch_obis_checklist(wkt: str) -> dict[str, Any]:
    """Query OBIS v3 checklist + redlist endpoints for a WKT polygon."""
    import httpx

    with httpx.Client(timeout=_OBIS_TIMEOUT_S, follow_redirects=True) as client:
        r_all = client.get(f"{_OBIS_BASE}/checklist", params={"geometry": wkt, "size": 500})
        r_all.raise_for_status()
        d_all = r_all.json()

        # Fetch Red List subset separately so threatened species are never missed when total > 500
        try:
            r_rl = client.get(f"{_OBIS_BASE}/checklist/redlist", params={"geometry": wkt, "size": 500})
            r_rl.raise_for_status()
            d_rl = r_rl.json()
        except Exception:
            d_rl = {"total": 0, "results": []}

    return {"all": d_all, "redlist": d_rl}


def _normalize_obis_taxon(row: dict[str, Any]) -> dict[str, Any] | None:
    # Keep animals only (Animalia); skip bacteria/plants/protozoa if kingdom is present
    kingdom = (row.get("kingdom") or "").strip().lower()
    if kingdom and kingdom != "animalia":
        return None
    sci = clean_latin(row.get("scientificName") or row.get("species") or "")
    if not sci:
        return None
    aid = row.get("taxonID") or row.get("aphiaID")
    try:
        aid_int = int(aid) if aid is not None else None
    except (ValueError, TypeError):
        aid_int = None

    cat = (row.get("category") or "").strip().upper() or None
    grp = classify_group(row.get("class"), row.get("order"), row.get("phylum"))
    local_meta = _load_common_names().get(sci) or {}
    common = _nice_common_name(sci, (row.get("vernacularName") or "").strip() or local_meta.get("common"))
    if grp == "other" and local_meta.get("group"):
        grp = local_meta["group"]

    recs = row.get("records")
    try:
        recs_int = int(recs) if recs is not None else None
    except (ValueError, TypeError):
        recs_int = None

    first_y = row.get("min_year") or row.get("date_start")
    last_y = row.get("max_year") or row.get("date_end") or row.get("date_year")
    try:
        first_y = int(first_y) if first_y is not None and 1700 <= int(first_y) <= 2100 else None
    except (ValueError, TypeError):
        first_y = None
    try:
        last_y = int(last_y) if last_y is not None and 1700 <= int(last_y) <= 2100 else None
    except (ValueError, TypeError):
        last_y = None

    return {
        "aphia_id": aid_int,
        "scientific_name": sci,
        "common_name": common,
        "group": grp,
        "group_label": GROUP_LABELS.get(grp, "Other marine life"),
        "redlist_category": cat,
        "redlist_label": REDLIST_LABELS.get(cat, cat) if cat else None,
        "is_threatened": bool(cat in THREATENED_CATS),
        "records": recs_int,
        "first_year": first_y,
        "last_year": last_y,
        "photo": None,
        "obis_url": obis_taxon_url(aid_int),
        "redlist_url": iucn_search_url(sci),
    }


def species_for_area(
    geojson: Any,
    *,
    group: str | None = None,
    threatened_only: bool = False,
    q: str | None = None,
    limit: int = 50,
    offset: int = 0,
    obis_fetcher: Callable[[str], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Query OBIS live (with bounded cache) for marine species recorded inside a drawn polygon."""
    if group and group not in GROUP_LABELS:
        raise InvalidParameter(
            f"Unknown species group '{group}'.",
            hint=f"Valid groups: {', '.join(GROUP_LABELS.keys())}",
        )
    limit = max(1, min(int(limit), MAX_SPECIES_LIMIT))
    offset = max(0, int(offset))

    wkt = _extract_polygon_wkt(geojson)
    cache_key = hashlib.sha256(wkt.encode("utf-8")).hexdigest()

    parsed = None if obis_fetcher is not None else _obis_cache_get(cache_key)
    cached = parsed is not None

    if parsed is None:
        fetcher = obis_fetcher or _fetch_obis_checklist
        try:
            raw = fetcher(wkt)
        except Exception:
            return {
                "entity_id": "drawn",
                "name": "Drawn area",
                "kind": "drawn",
                "known_for": {"status": "available", "species": [], "sources": [], "site_count": 0},
                "recorded": {
                    "status": "unavailable",
                    "source": "live_obis",
                    "source_label": "Live from OBIS",
                    "cached": False,
                    "species_count": None,
                    "threatened_count": None,
                    "redlist_counts": None,
                    "survey_effort": None,
                    "groups": {},
                    "headline": [],
                    "total": 0,
                    "items": [],
                    "note": "Species list unavailable right now.",
                },
                "groups_meta": [{"id": gid, "label": glabel} for gid, glabel in PLAIN_GROUPS],
                "caveat": CAVEAT_RECORDED,
            }

        all_payload = raw.get("all") or {}
        rl_payload = raw.get("redlist") or {}

        by_key: dict[str, dict[str, Any]] = {}
        for row in rl_payload.get("results") or []:
            item = _normalize_obis_taxon(row)
            if item:
                k = str(item["aphia_id"] or item["scientific_name"])
                by_key[k] = item
        for row in all_payload.get("results") or []:
            item = _normalize_obis_taxon(row)
            if not item:
                continue
            k = str(item["aphia_id"] or item["scientific_name"])
            if k in by_key:
                # Preserve Red List category from redlist endpoint if missing in general checklist
                existing = by_key[k]
                if not existing.get("records") and item.get("records"):
                    existing["records"] = item["records"]
                if not existing.get("common_name") and item.get("common_name"):
                    existing["common_name"] = item["common_name"]
            else:
                by_key[k] = item

        all_items = sorted(by_key.values(), key=headline_sort_key)
        total_records = sum(int(x.get("records") or 0) for x in all_items)
        years_min = [x["first_year"] for x in all_items if x.get("first_year")]
        years_max = [x["last_year"] for x in all_items if x.get("last_year")]

        rl_counts = {"CR": 0, "EN": 0, "VU": 0}
        groups: dict[str, int] = {}
        for x in all_items:
            groups[x["group"]] = groups.get(x["group"], 0) + 1
            cat = x.get("redlist_category")
            if cat in rl_counts:
                rl_counts[cat] += 1

        species_total = int(all_payload.get("total") or len(all_items))
        threatened_total = rl_counts["CR"] + rl_counts["EN"] + rl_counts["VU"]
        headline = [x for x in all_items if is_headline_eligible(x)][:12]

        parsed = {
            "species_count": species_total,
            "threatened_count": threatened_total,
            "redlist_counts": rl_counts,
            "survey_effort": survey_effort(
                total_records,
                first_year=min(years_min) if years_min else None,
                last_year=max(years_max) if years_max else None,
            ),
            "groups": groups,
            "headline": headline,
            "all_items": all_items,
        }
        if obis_fetcher is None:
            _obis_cache_put(cache_key, parsed)

    q_low = (q or "").strip().lower()
    filtered = [
        x for x in parsed["all_items"]
        if (not group or x["group"] == group)
        and (not threatened_only or x["is_threatened"])
        and (not q_low or q_low in f"{x['common_name'] or ''} {x['scientific_name']} {x['group_label']}".lower())
    ]

    return {
        "entity_id": "drawn",
        "name": "Drawn area",
        "kind": "drawn",
        "known_for": {"status": "available", "species": [], "sources": [], "site_count": 0},
        "recorded": {
            "status": "available",
            "source": "live_obis",
            "source_label": "Live from OBIS",
            "cached": cached,
            "species_count": parsed["species_count"],
            "threatened_count": parsed["threatened_count"],
            "redlist_counts": parsed["redlist_counts"],
            "survey_effort": parsed["survey_effort"],
            "groups": parsed["groups"],
            "headline": parsed["headline"],
            "total": len(filtered),
            "items": filtered[offset : offset + limit],
            "note": None,
        },
        "groups_meta": [{"id": gid, "label": glabel} for gid, glabel in PLAIN_GROUPS],
        "caveat": CAVEAT_RECORDED,
    }


def clear_caches() -> None:
    """Clear in-memory caches (used by tests)."""
    global _names_cache
    _names_cache = None
    _known_for_cache.clear()
    _v2_summary_cache.clear()
    with _cache_lock:
        _obis_cache.clear()

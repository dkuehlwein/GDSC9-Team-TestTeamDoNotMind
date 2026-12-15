"""v2 query layer: lazy, load-once access to release/v2 (docs/wiki/v2-app.md "API").

pyarrow only, like release.py. Small tables are read once and kept (context_places ~23k rows
as an Arrow table plus a place index); feature tables are read column-wise, never with
geometry. The laptop-only tables (faces_v2, combos_v2, seamount_stats, vent_stats,
bioregion_faces, bioregions, places_v2, coral_units, shipping_faces, port_distance_faces) are
optional: whatever needs a missing table answers `status: "not_available_yet"`.

Rules (team): a missing value is null with a status, never 0; there is no composite score.
Statuses: available, not_assessed, not_applicable, not_available_yet, plus multi_country for a
place that spans several countries (values per country in `per_country`, never averaged).
"""
from __future__ import annotations

import bisect
import json
import os
import threading
from collections import defaultdict
from pathlib import Path
from typing import Any

import pyarrow.compute as pc
import pyarrow.parquet as pq

from .errors import InvalidParameter, NotFound
from .release import GAP_MAX_SHARE, Release, get_release, is_gap, release_dir

AVAILABLE = "available"
NOT_ASSESSED = "not_assessed"
NOT_APPLICABLE = "not_applicable"
NOT_AVAILABLE_YET = "not_available_yet"
MULTI_COUNTRY = "multi_country"

# Place kinds whose rows context_places.parquet carries directly (pipeline/v2/build/context.py KINDS).
DIRECT_KINDS = ("country", "territory", "eez", "highseas")
# Above this many sovereigns a multi-country place lists no per-country rows (the world would
# return ~200 x 47 rows); the choropleth gives every country's value for one metric instead.
MAX_PER_COUNTRY = 60
MAX_DEEP_SEA_LIMIT = 500
MAX_BIOREGION_LIMIT = 500

CARD_LABELS = {"ecological_value": "Habitats & wildlife", "use_pressure": "Human use & pressure",
               "governance": "Enforcement & governance"}

PLACE_KIND_PLAIN = {
    "country": "Country (all its waters)", "territory": "Territory (its waters)",
    "eez": "Country waters (EEZ)", "iho": "Sea (IHO sea area)", "region": "World region",
    "subregion": "World subregion", "highseas": "International waters (high seas)",
    "world": "Whole ocean", "bioregion": "Ocean region by wildlife (bioregion)",
}

# -- plain-English names and groups for every dataset (v1 and v2) ------------------------------
DATASET_PLAIN = {
    # v1 (official challenge datasets)
    "eez": ("Country waters and seas (EEZs, IHO seas)", "reference"),
    "wdpa-mpa": ("Marine protected areas (MPAs)", "protection"),
    "wdpa-oecm": ("Other conservation areas (OECMs)", "protection"),
    "mpatlas": ("How strong the protection is (MPAtlas)", "protection"),
    "ebsa": ("Ecologically important areas (EBSAs)", "ecology"),
    "imma": ("Important areas for whales and dolphins (IMMAs)", "ecology"),
    "kba": ("Key biodiversity areas (KBAs)", "ecology"),
    "isra": ("Important shark and ray areas (ISRAs)", "ecology"),
    "gfw": ("Fishing activity (Global Fishing Watch)", "pressure"),
    # v2 (our additions)
    "isa-nodules": ("Deep-sea mining exploration: nodules (ISA contracts)", "pressure"),
    "isa-sulfides": ("Deep-sea mining exploration: sulphides (ISA contracts)", "pressure"),
    "isa-crusts": ("Deep-sea mining exploration: crusts (ISA contracts)", "pressure"),
    "isa-apei": ("Mining-free zones (ISA APEIs)", "protection"),
    "seamounts": ("Underwater mountains (seamounts)", "ecology"),
    "vents": ("Deep-sea hot springs (hydrothermal vents)", "ecology"),
    "meow-ppow": ("Ocean regions by wildlife (marine ecoregions and pelagic provinces)", "ecology"),
    "coral-reefs": ("Coral reefs (warm water)", "ecology"),
    "shipping": ("Shipping traffic (AIS)", "pressure"),
    "ports": ("Ports (World Port Index)", "pressure"),
    "wgi": ("Government quality (World Bank governance indicators)", "governance"),
    "iuu-index": ("Illegal fishing risk (IUU index)", "governance"),
    "dark-sar": ("Unmonitored fishing (satellite radar)", "governance"),
    "ohi": ("Ocean health (Ocean Health Index)", "ecology"),
    "wdi": ("Economy and fisheries (World Bank)", "pressure"),
    "species": ("Marine species recorded (OBIS + GBIF speciesgrids)", "ecology"),
}
_GROUP_OF_CATEGORY = {"protected": "protection", "other_measure": "protection", "important": "ecology",
                      "habitat": "ecology", "bioregion": "ecology", "pressure": "pressure", "use": "pressure",
                      "context": "governance", "reference": "reference"}
# Tile layer (PMTiles name) per dataset; null = no map layer (country tables).
TILE_LAYER = {"eez": "eez", "wdpa-mpa": "wdpa-mpa", "wdpa-oecm": "wdpa-oecm", "mpatlas": "mpatlas",
              "ebsa": "ebsa", "imma": "imma", "kba": "kba", "isra": "isra", "gfw": "gfw",
              "isa-nodules": "isa", "isa-sulfides": "isa", "isa-crusts": "isa", "isa-apei": "isa-apei",
              "seamounts": "seamounts", "vents": "vents", "meow-ppow": "meow-ppow", "coral-reefs": "coral-reefs",
              "ports": "ports", "shipping": "shipping"}

# -- plain-English metric labels --------------------------------------------------------------
_WGI = {"rl": "Rule of law", "ge": "Government effectiveness", "rq": "Regulatory quality",
        "cc": "Control of corruption", "pv": "Political stability", "va": "Voice and accountability"}
_IUU = {"overall": "Illegal fishing risk (IUU index)",
        "coastal": "Illegal fishing risk: as a coastal state (IUU index)",
        "flag": "Illegal fishing risk: as a flag state (IUU index)",
        "port": "Illegal fishing risk: as a port state (IUU index)",
        "general": "Illegal fishing risk: general (IUU index)",
        "vulnerability": "Illegal fishing risk: vulnerability (IUU index)",
        "prevalence": "Illegal fishing risk: how common it is (IUU index)",
        "response": "Illegal fishing risk: enforcement response (IUU index)"}
_OHI = {"index": "Ocean health score", "ao": "Small-scale fishing opportunities", "fis": "Wild-caught seafood",
        "fp": "Food from the sea", "mar": "Seafood farming", "le": "Coastal jobs and economies",
        "liv": "Coastal jobs", "tr": "Tourism and recreation", "np": "Natural products",
        "bd": "Biodiversity", "hab": "Habitats", "spp": "Species", "cs": "Carbon storage",
        "cp": "Coastal protection", "cw": "Clean waters", "sp": "Sense of place", "ico": "Iconic species",
        "lsp": "Lasting special places"}
_PLAIN_METRIC = {
    "dark.dark_fleet_share": "Unmonitored fishing (satellite radar): share of fishing boats with no tracker",
    "dark.likely_fishing_sar": "Fishing boats seen by satellite radar (per year)",
    "dark.unmatched_likely_fishing": "Untracked fishing boats seen by satellite radar (per year)",
    "dark.dark_per_1000km2_eez": "Untracked fishing boats per 1,000 km² (satellite radar)",
    "dark.norm_unmatched_likely_fishing_share": "Unmonitored fishing (satellite radar), adjusted for radar coverage",
    "dark.dark_fleet_share_2017_2025": "Unmonitored fishing (satellite radar), 2017-2025, all the country's waters",
    "dark.norm_unmatched_share_2017_2025": "Unmonitored fishing (satellite radar), 2017-2025, adjusted for coverage",
    "dark.fish_supply_kg_capita": "Seafood eaten per person (kg per year)",
    "dark.fish_share_animal_protein": "Share of animal protein that comes from fish",
    "dark.un_sids": "Small island developing state (UN list)",
    "wdi.gdp_per_capita_usd": "Income per person (GDP per capita, World Bank)",
    "wdi.capture_fisheries_t": "Wild fish caught (tonnes, World Bank)",
    "wdi.aquaculture_t": "Farmed fish and seafood (tonnes, World Bank)",
    "wdi.population": "Population (World Bank)",
    "wdi.mpa_pct_territorial_waters": "Protected share of territorial waters (World Bank)",
}

# Spatial metrics (computed here from the v2 tables) and the v1 pressure level.
SPATIAL_METRICS = [
    {"metric_id": "seamounts.count", "dataset_id": "seamounts", "card": "ecological_value",
     "label": "Seamounts", "plain_label": "Underwater mountains (seamounts)", "unit": "count",
     "direction": "neutral", "table": "seamount_stats"},
    {"metric_id": "seamounts.km2", "dataset_id": "seamounts", "card": "ecological_value",
     "label": "Seamount area", "plain_label": "Area of underwater mountains", "unit": "km2",
     "direction": "neutral", "table": "faces_v2 | seamount_stats"},
    {"metric_id": "seamounts.protected_share", "dataset_id": "seamounts", "card": "ecological_value",
     "label": "Seamount area protected", "plain_label": "Share of underwater mountains inside protected areas",
     "unit": "share (0-1)", "direction": "higher_is_better", "table": "faces_v2 | seamount_stats"},
    {"metric_id": "seamounts.mining_share", "dataset_id": "seamounts", "card": "use_pressure",
     "label": "Seamount area in ISA exploration contracts",
     "plain_label": "Share of underwater mountains under deep-sea mining exploration contracts",
     "unit": "share (0-1)", "direction": "higher_is_worse", "table": "faces_v2 | seamount_stats"},
    {"metric_id": "vents.count_active", "dataset_id": "vents", "card": "ecological_value",
     "label": "Active hydrothermal vent fields", "plain_label": "Active deep-sea hot springs (hydrothermal vents)",
     "unit": "count", "direction": "neutral", "table": "vent_stats"},
    {"metric_id": "vents.count_inactive", "dataset_id": "vents", "card": "ecological_value",
     "label": "Inactive hydrothermal vent fields", "plain_label": "Inactive deep-sea hot springs",
     "unit": "count", "direction": "neutral", "table": "vent_stats"},
    {"metric_id": "vents.protected_count", "dataset_id": "vents", "card": "ecological_value",
     "label": "Vent fields inside MPAs or OECMs", "plain_label": "Deep-sea hot springs inside protected areas",
     "unit": "count", "direction": "higher_is_better", "table": "vent_stats"},
    {"metric_id": "vents.in_mining_claim", "dataset_id": "vents", "card": "use_pressure",
     "label": "Vent fields in ISA exploration contracts",
     "plain_label": "Deep-sea hot springs under mining exploration contracts",
     "unit": "count", "direction": "higher_is_worse", "table": "vent_stats"},
    {"metric_id": "coral.km2", "dataset_id": "coral-reefs", "card": "ecological_value",
     "label": "Warm-water coral reef area", "plain_label": "Coral reefs", "unit": "km2",
     "direction": "neutral", "table": "coral_units"},
    {"metric_id": "coral.protected_share", "dataset_id": "coral-reefs", "card": "ecological_value",
     "label": "Coral reef area protected", "plain_label": "Share of coral reefs inside protected areas",
     "unit": "share (0-1)", "direction": "higher_is_better", "table": "coral_units"},
    {"metric_id": "bioregions.count", "dataset_id": "meow-ppow", "card": "ecological_value",
     "label": "Marine ecoregions and pelagic provinces", "plain_label": "Ocean regions by wildlife (bioregions)",
     "unit": "count", "direction": "neutral", "table": "bioregion_faces"},
    {"metric_id": "bioregions.under_10pct", "dataset_id": "meow-ppow", "card": "ecological_value",
     "label": "Bioregions under 10% protected (worldwide)",
     "plain_label": "Of those, bioregions less than 10% protected worldwide", "unit": "count",
     "direction": "higher_is_worse", "table": "bioregion_faces"},
    {"metric_id": "isa.claims_km2", "dataset_id": "isa-nodules", "card": "use_pressure",
     "label": "Area in ISA exploration contracts", "plain_label": "Deep-sea mining exploration area",
     "unit": "km2", "direction": "higher_is_worse", "table": "faces_v2"},
    {"metric_id": "isa.claims_share", "dataset_id": "isa-nodules", "card": "use_pressure",
     "label": "Share of the place in ISA exploration contracts",
     "plain_label": "Share of the sea under deep-sea mining exploration", "unit": "share (0-1)",
     "direction": "higher_is_worse", "table": "faces_v2"},
    {"metric_id": "isa.apei_km2", "dataset_id": "isa-apei", "card": "ecological_value",
     "label": "Area in ISA APEIs", "plain_label": "Mining-free zones (ISA APEIs)", "unit": "km2",
     "direction": "neutral", "table": "faces_v2"},
    {"metric_id": "shipping.per_year_median", "dataset_id": "shipping", "card": "use_pressure",
     "label": "Shipping density (median over the place's sea areas)",
     "plain_label": "Shipping traffic (ship positions per km² per year)", "unit": "AIS positions per km2 per year",
     "direction": "higher_is_worse", "table": "shipping_faces"},
    {"metric_id": "ports.distance_km_median", "dataset_id": "ports", "card": "use_pressure",
     "label": "Distance to the nearest port (median over the place's sea areas)",
     "plain_label": "How far from the nearest port", "unit": "km", "direction": "neutral",
     "table": "port_distance_faces"},
    {"metric_id": "pressure_level", "dataset_id": "gfw", "card": "use_pressure",
     "label": "Fishing pressure (GFW AIS fishing hours per km² per year)",
     "plain_label": "Fishing activity (tracked boats)", "unit": "hours/km2/year",
     "direction": "higher_is_worse", "table": "release/tables/pressure_faces (v1)"},
]
SPATIAL_BY_ID = {m["metric_id"]: m for m in SPATIAL_METRICS}

ISA_CONTRACT_LAYERS = ("isa.nodules", "isa.sulfides", "isa.crusts")
MINERAL = {"isa-nodules": "polymetallic nodules", "isa-sulfides": "polymetallic sulphides",
           "isa-crusts": "cobalt-rich crusts"}
DEFAULT_PROTECTED = ("wdpa.mpa.designated", "wdpa.oecm")
DEFAULT_HIGHLY = ("mpatlas.full", "mpatlas.high")


def plain_metric_label(metric_id: str, label: str | None = None) -> str:
    if metric_id in SPATIAL_BY_ID:
        return SPATIAL_BY_ID[metric_id]["plain_label"]
    if metric_id in _PLAIN_METRIC:
        return _PLAIN_METRIC[metric_id]
    prefix, _, key = metric_id.partition(".")
    if prefix == "wgi" and key in _WGI:
        return f"{_WGI[key]} (World Bank)"
    if prefix == "iuu" and key in _IUU:
        return _IUU[key]
    if prefix == "ohi" and key in _OHI:
        return "Ocean health score (OHI)" if key == "index" else f"Ocean health: {_OHI[key].lower()} (OHI)"
    return label or metric_id


def plain_dataset(dataset_id: str, row: dict | None = None) -> tuple[str, str]:
    if dataset_id in DATASET_PLAIN:
        return DATASET_PLAIN[dataset_id]
    row = row or {}
    return (row.get("title") or dataset_id,
            _GROUP_OF_CATEGORY.get(row.get("category") or "", "reference"))


# -- the v2 release ------------------------------------------------------------------------------
def v2_dir() -> Path:
    """V2_RELEASE_DIR env, else <release_dir()>/v2."""
    env = os.environ.get("V2_RELEASE_DIR")
    return Path(env) if env else release_dir() / "v2"


def _json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default
    except (OSError, ValueError):
        return default


class V2Release:
    """release/v2 metadata now, tables on first use (each read once, thread-safe)."""

    def __init__(self, root: Path | None):
        self.root = Path(root) if root is not None else None
        self.present = bool(self.root and (self.root / "datasets.json").exists())
        r = self.root if self.present else Path("/nonexistent")
        self.datasets: list[dict] = _json(r / "datasets.json", [])
        self.datasets_by_id = {d.get("dataset_id"): d for d in self.datasets}
        self.metrics_doc: dict = _json(r / "metrics.json", {"cards": list(CARD_LABELS), "composite_score": None,
                                                           "metrics": []})
        self.metrics: list[dict] = list(self.metrics_doc.get("metrics") or [])
        self.metrics_by_id = {m["metric_id"]: m for m in self.metrics}
        self.caveats: dict = _json(r / "caveats.json", {})
        self.layers_doc: dict | None = _json(r / "layers.json", None)
        self.quality: dict[str, dict] = {}
        if self.present and (r / "quality").is_dir():
            for p in sorted((r / "quality").glob("*.json")):
                rep = _json(p, {})
                self.quality[rep.get("dataset_id") or p.stem] = rep
        self.release_id: str | None = self._release_id(r)
        self._cache: dict[str, Any] = {}
        self._lock = threading.RLock()

    def _release_id(self, r: Path) -> str | None:
        """manifest.json "release" when the build writes one, else "v2-<latest quality date>"."""
        if not self.present:
            return None
        man = _json(r / "manifest.json", {})
        if man.get("release"):
            return str(man["release"])
        dates = sorted(str(q.get("generated_at") or "")[:10] for q in self.quality.values() if q.get("generated_at"))
        return f"v2-{dates[-1]}" if dates else "v2"

    # -- tables --------------------------------------------------------------
    def table_path(self, name: str) -> Path | None:
        if not self.present:
            return None
        p = self.root / "tables" / f"{name}.parquet"
        return p if p.exists() else None

    def has(self, name: str) -> bool:
        return self.table_path(name) is not None

    def _get(self, key: str, loader):
        if key in self._cache:
            return self._cache[key]
        with self._lock:
            if key not in self._cache:
                self._cache[key] = loader()
            return self._cache[key]

    def read(self, name: str, columns: list[str] | None = None) -> dict | None:
        """Columns of a table as a dict of lists (only columns that exist), or None if absent."""
        p = self.table_path(name)
        if p is None:
            return None
        names = pq.read_schema(p).names
        cols = [c for c in (columns or names) if c in names]
        return pq.read_table(p, columns=cols).to_pydict()

    # context_places: Arrow table + {place_id: [row indices]}
    def context(self):
        def load():
            p = self.table_path("context_places")
            if p is None:
                return None, {}
            t = pq.read_table(p)
            idx: dict[str, list[int]] = defaultdict(list)
            for i, pid in enumerate(t.column("place_id").to_pylist()):
                idx[pid].append(i)
            return t, dict(idx)
        return self._get("context", load)

    def context_rows(self, place_id: str) -> list[dict]:
        t, idx = self.context()
        if t is None or place_id not in idx:
            return []
        return t.take(idx[place_id]).to_pylist()


_v2_lock = threading.Lock()
_v2: V2Release | None = None


def get_v2() -> V2Release:
    global _v2
    if _v2 is None:
        with _v2_lock:
            if _v2 is None:
                _v2 = V2Release(v2_dir())
    return _v2


def reset_v2() -> None:
    global _v2
    with _v2_lock:
        _v2 = None


def _ctx(rel: Release | None, v2: V2Release | None) -> tuple[Release, V2Release]:
    return (rel if rel is not None else get_release()), (v2 if v2 is not None else get_v2())


def _head(rel: Release, v2: V2Release) -> dict:
    return {"release": rel.release_id, "v2_release": v2.release_id}


def _r(v, nd: int = 6):
    if v is None or v != v:  # None or NaN
        return None
    return round(float(v), nd)


# -- derived per-unit aggregates (cached on the V2Release, built from the v1 release masks) ----
def _masks(rel: Release) -> tuple[int, int]:
    return rel.mask_of(DEFAULT_PROTECTED), rel.mask_of(DEFAULT_HIGHLY)


def _faces_v2(rel: Release, v2: V2Release):
    """{unit_id: {(v1 mask, v2 mask): km2}} and the v2 layer bits, or None without faces_v2."""
    def load():
        f = v2.read("faces_v2", ["unit_id", "combo_id", "v2_combo_id", "area_km2"])
        c = v2.read("combos_v2", ["v2_combo_id", "layers"])
        if f is None or c is None:
            return None
        bits: dict[str, int] = {}
        for row in ((v2.layers_doc or {}).get("layers") or []):
            bits.setdefault(row["layer_id"], len(bits))
        cmask: dict[int, int] = {}
        for cid, layers in zip(c["v2_combo_id"], c["layers"]):
            m = 0
            for lid in layers or []:
                m |= 1 << bits.setdefault(lid, len(bits))
            cmask[int(cid)] = m
        agg: dict[int, dict[tuple[int, int], float]] = defaultdict(lambda: defaultdict(float))
        for u, cid, vid, a in zip(f["unit_id"], f["combo_id"], f["v2_combo_id"], f["area_km2"]):
            agg[int(u)][(rel.combo_mask.get(int(cid), 0), cmask.get(int(vid), 0))] += float(a or 0.0)
        return {"units": {u: tuple(d.items()) for u, d in agg.items()}, "bits": bits}
    return v2._get("faces_v2", load)


def _v2_mask(fv: dict, layer_ids) -> int:
    m = 0
    for lid in layer_ids:
        if lid in fv["bits"]:
            m |= 1 << fv["bits"][lid]
    return m


def _seamounts(v2: V2Release):
    def load():
        s = v2.read("seamount_stats")
        if s is None:
            return None
        n = len(s["feature_id"])
        by_unit: dict[int, list[int]] = defaultdict(list)
        for i, us in enumerate(s.get("unit_ids") or [[]] * n):
            for u in us or []:
                by_unit[int(u)].append(i)
        return {"cols": s, "n": n, "by_unit": dict(by_unit)}
    return v2._get("seamount_stats", load)


def _vents(v2: V2Release):
    def load():
        s = v2.read("vent_stats")
        if s is None:
            return None
        return {"cols": s, "n": len(s["feature_id"])}
    return v2._get("vent_stats", load)


def _features(v2: V2Release, dataset_id: str):
    """A v2 feature table without geometry: ids, names, iso3, bbox, area and parsed attrs."""
    def load():
        d = v2.read(f"features_{dataset_id}", ["feature_id", "source_id", "name", "status", "iso3", "attrs",
                                                "bbox", "area_km2"])
        if d is None:
            return None
        d["attrs"] = [json.loads(a) if a else {} for a in d.get("attrs") or []]
        return d
    return v2._get(f"features:{dataset_id}", load)


def _coral(v2: V2Release):
    def load():
        d = v2.read("coral_units")
        if d is None:
            return None
        out = {}
        for i, u in enumerate(d["unit_id"]):
            out[int(u)] = {k: d[k][i] for k in d if k != "unit_id"}
        return out
    return v2._get("coral_units", load)


def _per_unit_sum(v2: V2Release, name: str, cols: list[str]):
    def load():
        d = v2.read(name, ["unit_id", *cols])
        if d is None or not all(c in d for c in cols):
            return None
        agg: dict[int, list[float]] = defaultdict(lambda: [0.0] * len(cols))
        for i, u in enumerate(d["unit_id"]):
            row = agg[int(u)]
            for k, c in enumerate(cols):
                v = d[c][i]
                if v is not None and v == v:
                    row[k] += float(v)
        return dict(agg)
    return v2._get(f"sum:{name}", load)


def _bioregion_stats(rel: Release, v2: V2Release):
    """Per bioregion (bioregion_faces): area, protected, highly protected km2 and fishing hours;
    per unit: the bioregions it holds. None without bioregion_faces."""
    def load():
        d = v2.read("bioregion_faces", ["bioregion_id", "unit_id", "combo_id", "area_km2", "fishing_hours"])
        if d is None:
            return None
        P, H = _masks(rel)
        per: dict[int, list] = defaultdict(lambda: [0.0, 0.0, 0.0, None])
        by_unit: dict[int, set[int]] = defaultdict(set)
        hours = d.get("fishing_hours") or [None] * len(d["bioregion_id"])
        for b, u, c, a, h in zip(d["bioregion_id"], d["unit_id"], d["combo_id"], d["area_km2"], hours):
            b, a = int(b), float(a or 0.0)
            m = rel.combo_mask.get(int(c), 0)
            row = per[b]
            row[0] += a
            if m & P:
                row[1] += a
            if m & H:
                row[2] += a
            if h is not None and h == h:
                row[3] = (row[3] or 0.0) + float(h)
            by_unit[int(u)].add(b)
        return {"per": dict(per), "by_unit": dict(by_unit)}
    return v2._get("bioregion_stats", load)


def _bioregion_meta(v2: V2Release) -> list[dict]:
    """One dict per bioregion: from bioregions.parquet (+ places_v2 bbox/place_id) when built,
    else from features_meow-ppow.parquet (names, type, realm, area, bbox)."""
    def load():
        rows: list[dict] = []
        b = v2.read("bioregions")
        feats = _features(v2, "meow-ppow")
        bbox_by_id: dict[int, list] = {}
        if feats is not None:
            for sid, bb in zip(feats["source_id"], feats["bbox"]):
                try:
                    bbox_by_id[int(sid)] = list(bb) if bb else None
                except (TypeError, ValueError):
                    pass
        place_by_id: dict[int, tuple[str, list | None]] = {}
        pv = v2.read("places_v2", ["place_id", "bioregion_id", "bbox"])
        if pv is not None:
            for pid, bid, bb in zip(pv["place_id"], pv["bioregion_id"], pv.get("bbox") or [None] * len(pv["place_id"])):
                place_by_id[int(bid)] = (pid, list(bb) if bb else None)
        if b is not None:
            n = len(b["bioregion_id"])

            def col(name):
                return b.get(name) or [None] * n
            for i, bid in enumerate(b["bioregion_id"]):
                bid = int(bid)
                pid, bb = place_by_id.get(bid, (None, None))
                rows.append({"bioregion_id": bid, "name": col("name")[i], "type": col("type")[i],
                             "realm": col("realm")[i], "province": col("province")[i],
                             "area_km2": col("area_km2")[i],
                             "unit_ids": [int(u) for u in (col("unit_ids")[i] or [])],
                             "coral_km2": col("coral_km2")[i], "seamount_count": col("seamount_count")[i],
                             "bbox": bb or bbox_by_id.get(bid), "place_id": pid, "built": True})
        elif feats is not None:
            for i, sid in enumerate(feats["source_id"]):
                a = feats["attrs"][i]
                try:
                    bid = int(sid)
                except (TypeError, ValueError):
                    continue
                rows.append({"bioregion_id": bid, "name": feats["name"][i], "type": a.get("type"),
                             "realm": a.get("realm"), "province": a.get("province"),
                             "area_km2": feats["area_km2"][i], "unit_ids": [], "coral_km2": None,
                             "seamount_count": None, "bbox": bbox_by_id.get(bid), "place_id": None, "built": False})
        return rows
    return v2._get("bioregion_meta", load)


# -- places ------------------------------------------------------------------------------------
class _V2Place:
    """A place the v1 release does not know (bioregion:* from places_v2)."""

    def __init__(self, place_id: str, name: str, unit_ids, bbox, bioregion_id: int | None):
        self.place_id, self.kind, self.name, self.iso3 = place_id, "bioregion", name, None
        self.unit_ids, self.bbox, self.bioregion_id = tuple(unit_ids), bbox, bioregion_id


def _resolve_place(rel: Release, v2: V2Release, place_id: str):
    from .places import get_place
    pid = (place_id or "").strip()
    if not pid:
        raise InvalidParameter("place_id is required", hint="e.g. place_id=country:FJI; find ids with GET /api/places")
    if pid.lower().startswith("bioregion:"):
        for b in _bioregion_meta(v2):
            if b["place_id"] and b["place_id"].lower() == pid.lower():
                return _V2Place(b["place_id"], b["name"], b["unit_ids"], b["bbox"], b["bioregion_id"])
        if not v2.has("places_v2"):
            raise NotFound(f"Bioregion places are not available yet ('{pid}')",
                           hint="They arrive with the next data release (places_v2.parquet). "
                                "GET /api/v2/bioregions lists the bioregion names.", code="place_not_available_yet")
        raise NotFound(f"Unknown place_id '{pid}'", hint="GET /api/v2/bioregions lists the bioregions.",
                       code="place_not_found")
    return get_place(rel, pid)


def _units_of(rel: Release, p, include_territories: bool) -> tuple[int, ...]:
    from .places import place_units
    if isinstance(p, _V2Place):
        return tuple(u for u in p.unit_ids if u in rel.units)
    return tuple(place_units(rel, p, include_territories))


def _country_name(rel: Release, iso3: str) -> str:
    p = rel.places.get(f"country:{iso3}")
    return p.name if p else iso3


def _sovereigns(rel: Release, units) -> list[str]:
    out: set[str] = set()
    for u in units:
        out.update(rel.units[u].sovereigns or [])
    return sorted(out)


# -- metrics -----------------------------------------------------------------------------------
def _metric(defn: dict, status: str, value=None, note: str | None = None, **extra) -> dict:
    out = {"metric_id": defn["metric_id"], "dataset_id": defn.get("dataset_id"), "label": defn.get("label"),
           "plain_label": defn.get("plain_label") or plain_metric_label(defn["metric_id"], defn.get("label")),
           "unit": defn.get("unit"), "direction": defn.get("direction"), "status": status,
           "value": value if status == AVAILABLE else None, "year": None, "period": None, "se": None,
           "lower": None, "upper": None, "percentile": None, "n_ranked": None,
           "inherited_from_sovereign": False, "note": note, "source_key": None, "per_country": None}
    out.update(extra)
    return out


def _from_context_row(defn: dict, row: dict) -> dict:
    status = row.get("status") or NOT_ASSESSED
    m = _metric(defn, status, _r(row.get("value"), 8), row.get("note"))
    m.update(year=row.get("year"), period=row.get("period"), se=_r(row.get("se"), 8),
             lower=_r(row.get("lower"), 8), upper=_r(row.get("upper"), 8),
             percentile=_r(row.get("percentile"), 3), n_ranked=row.get("n_ranked"),
             inherited_from_sovereign=bool(row.get("inherited_from_sovereign")), source_key=row.get("source_key"))
    if status != AVAILABLE:
        m["value"] = None
    return m


def _nay(defn: dict, table: str) -> dict:
    return _metric(defn, NOT_AVAILABLE_YET, note="Arrives with the next data release.")


def _weighted_median(pairs: list[tuple[float, float]]) -> float | None:
    """Area-weighted median of (value, weight) pairs."""
    pairs = sorted((v, w) for v, w in pairs if w > 0 and v is not None and v == v)
    total = sum(w for _, w in pairs)
    if total <= 0:
        return None
    acc = 0.0
    for v, w in pairs:
        acc += w
        if acc >= total / 2:
            return v
    return pairs[-1][0]


def _spatial_metrics(rel: Release, v2: V2Release, p, units: tuple[int, ...],
                     include_territories: bool) -> dict[str, dict]:
    """Every SPATIAL_METRICS entry for a unit set; missing tables -> not_available_yet."""
    out: dict[str, dict] = {}
    S = SPATIAL_BY_ID
    uset = set(units)
    place_km2 = sum(rel.units[u].area_km2 for u in units)
    approx_units = ("over the whole sea areas this bioregion touches (approximate)"
                    if isinstance(p, _V2Place) else None)

    # seamounts
    sm = _seamounts(v2)
    fv = _faces_v2(rel, v2)
    if sm is not None:
        idx = sorted({i for u in units for i in sm["by_unit"].get(u, ())})
        out["seamounts.count"] = _metric(S["seamounts.count"], AVAILABLE, len(idx),
                                         note="seamounts touching the place" + (f"; {approx_units}" if approx_units else ""))
        if fv is None:
            c = sm["cols"]
            area = sum(float(c["area_km2"][i] or 0) for i in idx)
            prot = sum(float(c["protected_km2"][i] or 0) for i in idx)
            mine = sum(float(c["isa_contract_km2"][i] or 0) for i in idx)
            note = "whole seamounts touching the place (approximate at its edges)"
            out["seamounts.km2"] = _metric(S["seamounts.km2"], AVAILABLE, _r(area, 3), note)
            for mid, num in (("seamounts.protected_share", prot), ("seamounts.mining_share", mine)):
                out[mid] = (_metric(S[mid], AVAILABLE, _r(num / area), note) if area > 0 else
                            _metric(S[mid], NOT_APPLICABLE, note="no seamounts in this place"))
    if fv is not None:
        P, _H = _masks(rel)
        SMm, ISA, APEI = _v2_mask(fv, ["seamounts"]), _v2_mask(fv, ISA_CONTRACT_LAYERS), _v2_mask(fv, ["isa.apei"])
        sm_a = sm_p = sm_i = isa_a = apei_a = 0.0
        for u in units:
            for (m1, m2), a in fv["units"].get(u, ()):
                if m2 & SMm:
                    sm_a += a
                    if m1 & P:
                        sm_p += a
                    if m2 & ISA:
                        sm_i += a
                if m2 & ISA:
                    isa_a += a
                if m2 & APEI:
                    apei_a += a
        if SMm:
            out["seamounts.km2"] = _metric(S["seamounts.km2"], AVAILABLE, _r(sm_a, 3))
            for mid, num in (("seamounts.protected_share", sm_p), ("seamounts.mining_share", sm_i)):
                out[mid] = (_metric(S[mid], AVAILABLE, _r(num / sm_a)) if sm_a > 0 else
                            _metric(S[mid], NOT_APPLICABLE, note="no seamounts in this place"))
        if ISA:
            out["isa.claims_km2"] = _metric(S["isa.claims_km2"], AVAILABLE, _r(isa_a, 3))
            out["isa.claims_share"] = (_metric(S["isa.claims_share"], AVAILABLE, _r(isa_a / place_km2))
                                       if place_km2 > 0 else _metric(S["isa.claims_share"], NOT_ASSESSED,
                                                                     note="the place has no sea area"))
        if APEI:
            out["isa.apei_km2"] = _metric(S["isa.apei_km2"], AVAILABLE, _r(apei_a, 3))
    if "seamounts.count" not in out:
        out.update(_count_by_iso3(rel, v2, p, units, "seamounts"))

    # vents
    vs = _vents(v2)
    if vs is not None:
        c = vs["cols"]
        idx = [i for i in range(vs["n"]) if c["unit_id"][i] is not None and int(c["unit_id"][i]) in uset]
        act = [_activity(c["activity"][i]) for i in idx]
        out["vents.count_active"] = _metric(S["vents.count_active"], AVAILABLE, sum(1 for a in act if a is True))
        out["vents.count_inactive"] = _metric(S["vents.count_inactive"], AVAILABLE, sum(1 for a in act if a is False))
        out["vents.protected_count"] = _metric(S["vents.protected_count"], AVAILABLE,
                                               sum(1 for i in idx if c["in_protected"][i]))
        out["vents.in_mining_claim"] = _metric(S["vents.in_mining_claim"], AVAILABLE,
                                               sum(1 for i in idx if c["in_isa_contract"][i]))
    else:
        out.update(_count_by_iso3(rel, v2, p, units, "vents"))

    # coral
    cu = _coral(v2)
    if cu is not None:
        km2 = sum(float((cu.get(u) or {}).get("coral_km2") or 0.0) for u in units)
        prot = sum(float((cu.get(u) or {}).get("coral_protected_km2") or 0.0) for u in units)
        out["coral.km2"] = _metric(S["coral.km2"], AVAILABLE, _r(km2, 3), approx_units)
        out["coral.protected_share"] = (_metric(S["coral.protected_share"], AVAILABLE, _r(prot / km2), approx_units)
                                        if km2 > 0 else _metric(S["coral.protected_share"], NOT_APPLICABLE,
                                                                note="no mapped coral reefs in this place"))

    # bioregions
    bs = _bioregion_stats(rel, v2)
    if bs is not None:
        ids = sorted({b for u in units for b in bs["by_unit"].get(u, ())})
        under = sum(1 for b in ids if bs["per"].get(b) and bs["per"][b][0] > 0
                    and bs["per"][b][1] / bs["per"][b][0] < 0.10)
        out["bioregions.count"] = _metric(S["bioregions.count"], AVAILABLE, len(ids))
        out["bioregions.under_10pct"] = _metric(S["bioregions.under_10pct"], AVAILABLE, under,
                                                note="protection measured over each whole bioregion")

    # shipping: area-weighted median of per-unit density
    sh = _per_unit_sum(v2, "shipping_faces", ["ais_positions_per_year"])
    if sh is not None:
        pairs = [((sh.get(u) or [0.0])[0] / rel.units[u].area_km2, rel.units[u].area_km2)
                 for u in units if rel.units[u].area_km2 > 0]
        med = _weighted_median(pairs)
        out["shipping.per_year_median"] = (_metric(S["shipping.per_year_median"], AVAILABLE, _r(med, 4),
                                                   "area-weighted median of the density of each sea area")
                                           if med is not None else
                                           _metric(S["shipping.per_year_median"], NOT_ASSESSED,
                                                   note="no sea area in this place"))

    # port distance: area-weighted median of per-unit mean distance
    pd_ = _per_unit_sum(v2, "port_distance_faces", ["area_km2", "dist_area_km3"])
    if pd_ is not None:
        pairs = [(pd_[u][1] / pd_[u][0], pd_[u][0]) for u in units if u in pd_ and pd_[u][0] > 0]
        med = _weighted_median(pairs)
        out["ports.distance_km_median"] = (_metric(S["ports.distance_km_median"], AVAILABLE, _r(med, 1),
                                                   "area-weighted median over the place's sea areas, over-water distance")
                                           if med is not None else
                                           _metric(S["ports.distance_km_median"], NOT_ASSESSED,
                                                   note="no reachable sea cell in this place"))

    out["pressure_level"] = _pressure_metric(rel, v2, p, units, include_territories)

    for m in SPATIAL_METRICS:
        if m["metric_id"] not in out:
            out[m["metric_id"]] = _nay(m, m["table"])
    return out


def _activity(s) -> bool | None:
    s = (s or "").strip().lower()
    if s.startswith("inactive"):
        return False
    if s.startswith("active"):
        return True
    return None


def _count_by_iso3(rel: Release, v2: V2Release, p, units, dataset_id: str) -> dict[str, dict]:
    """Fallback before the laptop build: counts by the feature table's iso3 lists (only for a
    country, territory or EEZ, and only when the table carries iso3). Approximate."""
    S = SPATIAL_BY_ID
    note = "count by country code, approximate"
    f = _features(v2, dataset_id)
    kind = getattr(p, "kind", None)
    if f is None or kind not in ("country", "territory", "eez") or not any(f["iso3"]):
        return {}
    if kind == "eez":
        codes = {c for u in units for c in (rel.units[u].territories or rel.units[u].sovereigns)}
    else:
        codes = {p.iso3} if p.iso3 else set()
    idx = [i for i, lst in enumerate(f["iso3"]) if lst and codes.intersection(lst)]
    if dataset_id == "seamounts":
        return {"seamounts.count": _metric(S["seamounts.count"], AVAILABLE, len(idx), note)}
    act = [_activity(f["status"][i]) for i in idx]
    return {"vents.count_active": _metric(S["vents.count_active"], AVAILABLE, sum(1 for a in act if a is True), note),
            "vents.count_inactive": _metric(S["vents.count_inactive"], AVAILABLE,
                                            sum(1 for a in act if a is False), note)}


def _pressure_metric(rel: Release, v2: V2Release, p, units, include_territories: bool) -> dict:
    """v1 pressure_level (same numbers as GET /api/indicators), as a context metric."""
    defn = SPATIAL_BY_ID["pressure_level"]
    if isinstance(p, _V2Place):
        bs = _bioregion_stats(rel, v2)
        per = (bs or {}).get("per", {}).get(p.bioregion_id) if bs else None
        if not per or per[3] is None or per[0] <= 0:
            return _metric(defn, NOT_AVAILABLE_YET if rel.unit_pressure is None or per is None else NOT_ASSESSED,
                           note="fishing hours by bioregion need bioregion_faces with fishing_hours")
        from .indicators import pressure_level_of
        inten = per[3] / per[0]
        return _metric(defn, AVAILABLE, _r(inten, 6), level=pressure_level_of(rel, inten),
                       fishing_hours_per_year=_r(per[3], 1))
    from .indicators import compute_indicators
    res = compute_indicators(rel, [p.place_id], None, include_territories, ["pressure_level"])["indicators"][0]
    status = {"ok": AVAILABLE, "partial": AVAILABLE}.get(res["status"], res["status"])
    m = _metric(defn, status, res.get("value"), note="Same value as fishing pressure in the Summary.",
                level=res.get("level"), fishing_hours_per_year=res.get("fishing_hours_per_year"),
                share_in_protected=res.get("share_in_protected"), caveats=res.get("caveats"))
    return m


# -- public functions ---------------------------------------------------------------------------
def v2_datasets(*, rel: Release | None = None, v2: V2Release | None = None,
                tile_layers: list[str] | None = None) -> dict:
    """v1 rows (origin official) + v2 rows (origin v2), each with a plain name and a group.
    `tile_layers`: the tile files that exist (backend passes them); adds tiles_available."""
    rel, v2 = _ctx(rel, v2)
    rows = []
    for d in rel.datasets:
        rows.append(_dataset_row(d, "official", tile_layers))
    for d in v2.datasets:
        rows.append(_dataset_row(d, "v2", tile_layers))
    if v2.release_id is not None and not any(r.get("dataset_id") == "species" for r in rows):
        has_species = (rel.root / "v2" / "tables" / "species_summaries.parquet").exists()
        rows.append(_dataset_row({
            "dataset_id": "species",
            "title": "Marine species recorded (OBIS + GBIF speciesgrids)",
            "category": "ecology",
            "card": "ecological_value",
            "description": (
                "Gridded marine species observations (OBIS Oct 2023 + GBIF May 2024, H3 resolution 7, ~5 km²) "
                "with IUCN Red List 2023-1 categories and survey-effort metrics. Common names from WoRMS (CC BY 4.0); "
                "drawn areas query the OBIS v3 checklist API live."
            ),
            "licence": "CC BY-NC 4.0 (cite OBIS, GBIF, WoRMS, IUCN Red List)",
            "permissions": {
                "raw_download": "allowed_nc",
                "tiles": "n/a",
                "derived": "allowed_nc",
                "commercial": "no",
                "attribution": "OBIS (2023), GBIF (2024), WoRMS (CC BY 4.0), IUCN Red List 2023-1",
            },
            "as_of": "2026-10-14",
            "version": "speciesgrids-20261014 (OBIS 2023-10 · GBIF 2024-05 · Red List 2023-1)",
            "status": AVAILABLE if has_species else NOT_AVAILABLE_YET,
            "kept_count": None,
            "quality": None,
            "caveats": [
                "Survey bias: a short species list usually reflects low sampling effort, not an empty ocean.",
                "Red List categories are global assessments from the 2023-1 snapshot (some species assessments are older).",
            ],
            "citation": "OBIS & GBIF speciesgrids (20261014 snapshot); WoRMS Editorial Board (CC BY 4.0); IUCN Red List 2023-1.",
            "source_url": "https://obis.org/data/access/",
            "layers": [],
        }, "v2", tile_layers))
    return _head(rel, v2) | {"datasets": rows}


def _v1_permissions(d: dict) -> dict | None:
    """Rough reading of a v1 licence text; the v1 layers are the challenge's own data."""
    lic = (d.get("licence") or "").lower()
    if not lic:
        return None
    nc = "non-commercial" in lic or "-nc" in lic
    blocked = any(k in lic for k in ("no redistribution", "may not be redistributed", "rather than re-hosting",
                                      "not be shown on external", "no redistribution or republishing"))
    # ISRA's licence bars public web maps; the GDSC organizers asked teams to map it anyway, so the
    # tiles are allowed for this challenge only (they come off if the tool is published outside it).
    gdsc_only = "not be shown on external" in lic
    return {"raw_download": "blocked" if blocked else "check", "tiles": "gdsc_only" if gdsc_only else "allowed",
            "derived": "allowed_nc" if nc else "allowed", "commercial": "no" if nc else "unknown",
            "attribution": d.get("citation"), "derived_from": "licence text"}


def _dataset_row(d: dict, origin: str, tile_layers: list[str] | None) -> dict:
    ds = d.get("dataset_id")
    plain, group = plain_dataset(ds, d)
    tiles = TILE_LAYER.get(ds)
    row = {"dataset_id": ds, "origin": origin, "title": d.get("title"), "plain_name": plain, "group": group,
           "category": d.get("category"), "card": d.get("card"), "description": d.get("description"),
           "licence": d.get("licence"),
           "permissions": d.get("permissions") if origin == "v2" else _v1_permissions(d),
           "as_of": d.get("as_of") or d.get("release_date"), "version": d.get("version"),
           "status": d.get("status"), "kept_count": d.get("kept_count"), "quality": d.get("quality"),
           "caveats": d.get("caveats") or [], "citation": d.get("citation"), "source_url": d.get("source_url"),
           "layers": d.get("layers") or [], "tiles": tiles}
    if tile_layers is not None:
        row["tiles_available"] = bool(tiles and tiles in tile_layers)
    return row


def v2_metrics(*, rel: Release | None = None, v2: V2Release | None = None) -> dict:
    """metrics.json as is (each metric gains plain_label) plus the spatial metric definitions."""
    rel, v2 = _ctx(rel, v2)
    metrics = [m | {"plain_label": plain_metric_label(m["metric_id"], m.get("label"))} for m in v2.metrics]
    spatial = []
    for m in SPATIAL_METRICS:
        tables = [t.strip() for t in m["table"].split("|")]
        ok = m["metric_id"] == "pressure_level" and rel.unit_pressure is not None or any(v2.has(t) for t in tables)
        spatial.append({k: v for k, v in m.items() if k != "table"} | {
            "source_table": m["table"], "status": AVAILABLE if ok else NOT_AVAILABLE_YET})
    return _head(rel, v2) | {"cards": v2.metrics_doc.get("cards") or list(CARD_LABELS),
                             "card_labels": CARD_LABELS, "composite_score": None, "metrics": metrics,
                             "spatial_metrics": spatial,
                             "statuses": [AVAILABLE, NOT_ASSESSED, NOT_APPLICABLE, NOT_AVAILABLE_YET, MULTI_COUNTRY]}


def place_context(place_id: str, include_territories: bool = True, *, rel: Release | None = None,
                  v2: V2Release | None = None) -> dict:
    """Place-first dossier: three cards, no composite score (docs/wiki/v2-app.md)."""
    rel, v2 = _ctx(rel, v2)
    p = _resolve_place(rel, v2, place_id)
    units = _units_of(rel, p, include_territories)
    direct = p.kind in DIRECT_KINDS
    cards: dict[str, list[dict]] = {c: [] for c in CARD_LABELS}

    spatial = _spatial_metrics(rel, v2, p, units, include_territories)
    for m in SPATIAL_METRICS:
        cards[m["card"]].append(spatial[m["metric_id"]])

    countries: list[dict]
    gov_status, gov_note = AVAILABLE, None
    if not v2.has("context_places"):
        for m in v2.metrics:
            cards.setdefault(m["card"], []).append(_nay(m, "context_places.parquet"))
        countries = [{"iso3": c, "name": _country_name(rel, c)} for c in _sovereigns(rel, units)]
        gov_status, gov_note = NOT_AVAILABLE_YET, "country tables arrive with the next data release"
    elif direct:
        rows = {r["metric_id"]: r for r in v2.context_rows(p.place_id)}
        for m in v2.metrics:
            if m["metric_id"] in rows:
                cards.setdefault(m["card"], []).append(_from_context_row(m, rows[m["metric_id"]]))
            elif m.get("scope") != "eez" or p.kind == "eez":
                cards.setdefault(m["card"], []).append(
                    _metric(m, NOT_APPLICABLE if p.kind == "highseas" else NOT_ASSESSED,
                            note="no value for this place in the source"))
        if p.kind in ("country", "territory"):
            countries = [{"iso3": p.iso3, "name": p.name}] if p.iso3 else []
        else:
            countries = [{"iso3": c, "name": _country_name(rel, c)} for c in _sovereigns(rel, units)]
        if p.kind == "highseas":
            countries = []
            gov_status = NOT_APPLICABLE
            gov_note = ("International waters (high seas): no single country's laws apply here. Fishing is managed "
                        "by regional fisheries bodies and seabed mining by the International Seabed Authority, so "
                        "country governance scores do not apply.")
        else:
            gm = [m for m in cards["governance"] if m["metric_id"] in v2.metrics_by_id]
            if gm and not any(m["status"] == AVAILABLE for m in gm):
                gov_status = NOT_ASSESSED
    else:
        sov = _sovereigns(rel, units)
        countries = [{"iso3": c, "name": _country_name(rel, c)} for c in sov]
        listed = len(sov) <= MAX_PER_COUNTRY
        per_rows = {c: {r["metric_id"]: r for r in v2.context_rows(f"country:{c}")} for c in sov} if listed else {}
        for m in v2.metrics:
            if m.get("scope") == "eez":
                continue  # per-EEZ values: pick an EEZ place
            pc_list = None
            if listed:
                pc_list = []
                for c in sov:
                    r = per_rows[c].get(m["metric_id"])
                    st = (r or {}).get("status") or NOT_ASSESSED
                    pc_list.append({"iso3": c, "name": _country_name(rel, c),
                                    "value": _r(r.get("value"), 8) if r and st == AVAILABLE else None,
                                    "status": st, "year": (r or {}).get("year"), "se": _r((r or {}).get("se"), 8)})
            note = (f"this place spans {len(sov)} countries: values per country, never averaged" if listed else
                    f"this place spans {len(sov)} countries: see GET /api/v2/choropleth?metric_id={m['metric_id']}")
            cards.setdefault(m["card"], []).append(_metric(m, MULTI_COUNTRY, note=note, per_country=pc_list))
        gov_status = MULTI_COUNTRY
        gov_note = (f"This place spans {len(sov)} countries; governance is shown per country, never averaged."
                    if sov else "No country's waters in this place.")
        if not sov:
            gov_status = NOT_APPLICABLE

    out = {"place_id": p.place_id, "name": p.name, "kind": p.kind, "kind_label": PLACE_KIND_PLAIN.get(p.kind, p.kind),
           **_head(rel, v2), "include_territories": include_territories, "composite_score": None,
           "area_km2": round(sum(rel.units[u].area_km2 for u in units), 3),
           "cards": {
               "ecological_value": {"label": CARD_LABELS["ecological_value"], "metrics": cards["ecological_value"]},
               "use_pressure": {"label": CARD_LABELS["use_pressure"], "metrics": cards["use_pressure"]},
               "governance": {"label": CARD_LABELS["governance"], "status": gov_status, "note": gov_note,
                              "metrics": cards["governance"]}},
           "countries": countries,
           "caveats": ["v2_our_addition", "indicative_only"]}
    if not isinstance(p, _V2Place):
        from .indicators import disputed_caveats
        from .places import disputed_status
        dis = disputed_status(rel, [p], include_territories, False)
        out["disputed_excluded"] = dis["excluded"]
        out["caveats"] += disputed_caveats(dis)
    return out


def search_deep_sea(kind: str = "seamount", place_id: str | None = None, unprotected: bool | None = None,
                    mining: bool | None = None, high_seas: bool | None = None, sort: str | None = None,
                    limit: int = 50, offset: int = 0, include_territories: bool = True, *,
                    rel: Release | None = None, v2: V2Release | None = None) -> dict:
    """Seamounts or vent fields with filters (docs/wiki/v2-app.md GET /api/v2/deep-sea)."""
    rel, v2 = _ctx(rel, v2)
    kind = (kind or "seamount").lower().rstrip("s")
    if kind not in ("seamount", "vent"):
        raise InvalidParameter(f"Unknown kind '{kind}'", hint="kind=seamount or kind=vent", code="invalid_parameter")
    limit = max(1, min(int(limit or 50), MAX_DEEP_SEA_LIMIT))
    offset = max(0, int(offset or 0))
    ds = "seamounts" if kind == "seamount" else "vents"
    stats = _seamounts(v2) if kind == "seamount" else _vents(v2)
    feats = _features(v2, ds)
    head = _head(rel, v2) | {"kind": kind, "gap_rule": f"protected_share < {GAP_MAX_SHARE}",
                             "filters": {"place_id": place_id, "unprotected": unprotected, "mining": mining,
                                         "high_seas": high_seas, "sort": sort}}
    if feats is None and stats is None:
        return head | {"status": NOT_AVAILABLE_YET, "total": None, "rows": [], "limit": limit, "offset": offset,
                       "next_offset": None, "note": f"no {ds} table in this release"}
    meta = {}
    if feats is not None:
        for i, fid in enumerate(feats["feature_id"]):
            meta[fid] = i

    place = _resolve_place(rel, v2, place_id) if place_id else None
    units = set(_units_of(rel, place, include_territories)) if place is not None else None
    note = None
    if stats is None:
        rows = [_feature_row(rel, kind, feats, i) for i in range(len(feats["feature_id"]))]
        need = [n for n, v in (("unprotected", unprotected), ("mining", mining), ("high_seas", high_seas))
                if v is not None]
        status = NOT_AVAILABLE_YET
        if need:
            return head | {"status": NOT_AVAILABLE_YET, "total": None, "rows": [], "limit": limit, "offset": offset,
                           "next_offset": None,
                           "note": f"Filtering by {', '.join(need)} arrives with the next data release."}
        if place is not None:
            codes = _place_codes(rel, place, units)
            if kind == "vent" and codes:
                rows = [r for r in rows if codes.intersection(r["iso3"] or [])]
                note = "Matched by country code, approximate."
            else:
                return head | {"status": NOT_AVAILABLE_YET, "total": None, "rows": [], "limit": limit,
                               "offset": offset, "next_offset": None,
                               "note": "Filtering by place arrives with the next data release."}
    else:
        status = AVAILABLE
        rows = [_stats_row(rel, kind, stats["cols"], i, feats, meta) for i in range(stats["n"])]
        if units is not None:
            rows = [r for r in rows if units.intersection(r.pop("_units"))]
        else:
            for r in rows:
                r.pop("_units")
        if unprotected is not None:
            rows = [r for r in rows if r["protected_share"] is not None
                    and is_gap(r["protected_share"]) == bool(unprotected)]
        if mining is not None:
            rows = [r for r in rows if r["in_mining_claim"] is not None and r["in_mining_claim"] == bool(mining)]
        if high_seas is not None:
            rows = [r for r in rows if r["high_seas"] is not None and r["high_seas"] == bool(high_seas)]
    rows = _sort_deep(rows, sort, kind)
    total = len(rows)
    page = rows[offset:offset + limit]
    return head | {"status": status, "total": total, "rows": page, "limit": limit, "offset": offset,
                   "next_offset": offset + limit if offset + limit < total else None, "note": note}


def deep_sea_site(dataset: str, site_id: str, *, rel: Release | None = None,
                  v2: V2Release | None = None) -> dict | None:
    """One seamount or vent field in the shape of GET /api/sites/{dataset}/{id}, or None. Lets a
    `?site=seamounts:S1` link, the Wildlife & sites list and a page reload open the same site
    as a map click (before 2026-12-13 only the map popup knew these sites)."""
    ds = {"seamount": "seamounts", "vent": "vents"}.get(dataset, dataset)
    if ds not in ("seamounts", "vents"):
        return None
    if v2 is None and rel is not None and rel is not get_release():
        v2 = V2Release(rel.root / "v2")  # the v2 tables that belong to this release (tests)
    rel, v2 = _ctx(rel, v2)
    kind = ds.rstrip("s")
    fid = site_id if site_id.startswith(f"{ds}:") else f"{ds}:{site_id}"
    feats = _features(v2, ds)
    meta = {f: i for i, f in enumerate(feats["feature_id"])} if feats is not None else {}
    stats = _seamounts(v2) if kind == "seamount" else _vents(v2)
    row = None
    if stats is not None:
        cols = stats["cols"]
        try:
            i = list(cols["feature_id"]).index(fid)
        except ValueError:
            i = -1
        if i >= 0:
            row = _stats_row(rel, kind, cols, i, feats, meta)
            row.pop("_units", None)
    if row is None and fid in meta:
        row = _feature_row(rel, kind, feats, meta[fid])
    if row is None:
        return None
    places = [{"id": f"country:{c}", "name": _country_name(rel, c)} for c in row.get("iso3") or []
              if f"country:{c}" in rel.places]
    return {"dataset": ds, "id": fid, "name": row.get("name"), "area_km2": row.get("area_km2"),
            "bbox": row.get("bbox"), "kind": kind, "protected_share": row.get("protected_share"),
            "is_gap": row.get("is_gap"), "places": places, "release": rel.release_id,
            "depth_m": row.get("depth_m"), "peak_depth_m": row.get("peak_depth_m"), "active": row.get("active"),
            "in_mining_claim": row.get("in_mining_claim"), "mining_types": row.get("mining_types")}


def _place_codes(rel: Release, p, units) -> set[str]:
    if getattr(p, "kind", None) in ("country", "territory") and p.iso3:
        return {p.iso3}
    if getattr(p, "kind", None) == "eez":
        return {c for u in units for c in (rel.units[u].territories or rel.units[u].sovereigns)}
    return set()


def _bbox_centre(bb) -> list[float] | None:
    if not bb or len(bb) != 4:
        return None
    return [round((bb[0] + bb[2]) / 2, 5), round((bb[1] + bb[3]) / 2, 5)]


def _unit_names(rel: Release, units) -> list[str]:
    out: list[str] = []
    for u in units:
        un = rel.units.get(int(u))
        if un is None:
            continue
        name = (f"High seas: {un.iho_sea}" if un.is_high_seas and un.iho_sea else un.eez_name or un.iho_sea)
        if name and name not in out:
            out.append(name)
    return out[:6]


def _vent_depth(a: dict):
    lo, hi = a.get("min_depth_m"), a.get("max_depth_m")
    vals = [v for v in (lo, hi) if v is not None]
    return round(sum(vals) / len(vals), 1) if vals else None


def _feature_row(rel: Release, kind: str, f: dict, i: int) -> dict:
    a = f["attrs"][i]
    iso3 = list(f["iso3"][i] or [])
    return {"feature_id": f["feature_id"][i], "kind": kind, "name": f["name"][i],
            "place_names": [_country_name(rel, c) for c in iso3],
            "iso3": iso3, "high_seas": None, "area_km2": _r(f["area_km2"][i], 3),
            "depth_m": _vent_depth(a) if kind == "vent" else None,
            "peak_depth_m": a.get("peak_depth_m") if kind == "seamount" else None,
            "height_m": a.get("height_m") if kind == "seamount" else None,
            "active": _activity(a.get("activity") or f["status"][i]) if kind == "vent" else None,
            "protected_share": None, "is_gap": None, "in_mining_claim": None, "mining_types": None,
            "bbox": list(f["bbox"][i]) if f["bbox"][i] else None, "centroid": _bbox_centre(f["bbox"][i]),
            "status": NOT_AVAILABLE_YET}


def _stats_row(rel: Release, kind: str, c: dict, i: int, feats: dict | None, meta: dict) -> dict:
    fid = c["feature_id"][i]
    j = meta.get(fid)
    a = feats["attrs"][j] if feats is not None and j is not None else {}
    name = feats["name"][j] if feats is not None and j is not None else None
    bbox = list(feats["bbox"][j]) if feats is not None and j is not None and feats["bbox"][j] else None
    centroid = [_r(c["lon"][i], 5), _r(c["lat"][i], 5)] if c.get("lon") else _bbox_centre(bbox)
    iso3 = list(c["iso3"][i] or []) if c.get("iso3") else []
    if kind == "seamount":
        area = c["area_km2"][i]
        share = _r(c["protected_share"][i])
        isa_km2 = float(c["isa_contract_km2"][i] or 0.0)
        crusts = float((c.get("isa_crusts_km2") or [0.0] * (i + 1))[i] or 0.0)
        types = (["cobalt-rich crusts"] if crusts > 0 else []) + (
            ["other ISA contract (nodules or sulphides)"] if isa_km2 - crusts > 1e-6 else [])
        hs = c["high_seas_km2"][i]
        units = [int(u) for u in (c["unit_ids"][i] or [])]
        return {"feature_id": fid, "kind": kind, "name": name, "place_names": _unit_names(rel, units), "iso3": iso3,
                "high_seas": (float(hs or 0) >= 0.5 * float(area)) if area else None,
                "area_km2": _r(area, 3), "depth_m": None,
                "peak_depth_m": c["peak_depth_m"][i] if c.get("peak_depth_m") else a.get("peak_depth_m"),
                "height_m": c["height_m"][i] if c.get("height_m") else a.get("height_m"), "active": None,
                "protected_share": share, "is_gap": is_gap(share) if share is not None else None,
                "in_mining_claim": isa_km2 > 0, "mining_types": types, "bbox": bbox, "centroid": centroid,
                "status": AVAILABLE, "_units": set(units)}
    u = c["unit_id"][i]
    units = [int(u)] if u is not None else []
    prot = c["in_protected"][i]
    isa_ds = c["isa_dataset_id"][i] if c.get("isa_dataset_id") else None
    return {"feature_id": fid, "kind": kind, "name": name or fid.split(":", 1)[-1],
            "place_names": _unit_names(rel, units), "iso3": iso3,
            "high_seas": None if c["is_high_seas"][i] is None else bool(c["is_high_seas"][i]),
            "area_km2": None, "depth_m": _vent_depth(a), "peak_depth_m": None, "height_m": None,
            "active": _activity(c["activity"][i]),
            "protected_share": None if prot is None else (1.0 if prot else 0.0),
            "is_gap": None if prot is None else not prot,
            "in_mining_claim": None if c["in_isa_contract"][i] is None else bool(c["in_isa_contract"][i]),
            "mining_types": [MINERAL.get(isa_ds, isa_ds)] if isa_ds else [], "bbox": bbox, "centroid": centroid,
            "status": AVAILABLE, "_units": set(units)}


_DEEP_SORTS = ("area", "depth", "name", "protected_share")


def _sort_deep(rows: list[dict], sort: str | None, kind: str) -> list[dict]:
    sort = sort or ("area" if kind == "seamount" else "name")
    if sort not in _DEEP_SORTS:
        raise InvalidParameter(f"Unknown sort '{sort}'", hint=f"Use one of {', '.join(_DEEP_SORTS)}")
    if sort == "area":
        return sorted(rows, key=lambda r: (r["area_km2"] is None, -(r["area_km2"] or 0), r["feature_id"]))
    if sort == "depth":
        key = "peak_depth_m" if kind == "seamount" else "depth_m"
        return sorted(rows, key=lambda r: (r[key] is None, r[key] or 0, r["feature_id"]))
    if sort == "protected_share":
        return sorted(rows, key=lambda r: (r["protected_share"] is None, r["protected_share"] or 0, r["feature_id"]))
    return sorted(rows, key=lambda r: ((r["name"] or "").lower(), r["feature_id"]))


_BIO_SORTS = ("pct_protected", "name", "area_km2")


def bioregions(kind: str = "all", max_pct: float | None = None, sort: str = "pct_protected", limit: int | None = None,
               offset: int = 0, *, rel: Release | None = None, v2: V2Release | None = None) -> dict:
    """MEOW ecoregions + PPOW pelagic provinces with their protection (GET /api/v2/bioregions)."""
    rel, v2 = _ctx(rel, v2)
    kind = (kind or "all").lower()
    if kind not in ("meow", "ppow", "all"):
        raise InvalidParameter(f"Unknown kind '{kind}'", hint="kind=meow, ppow or all")
    sort = sort or "pct_protected"
    if sort not in _BIO_SORTS:
        raise InvalidParameter(f"Unknown sort '{sort}'", hint=f"Use one of {', '.join(_BIO_SORTS)}")
    limit = max(1, min(int(limit or MAX_BIOREGION_LIMIT), MAX_BIOREGION_LIMIT))
    offset = max(0, int(offset or 0))
    meta = _bioregion_meta(v2)
    stats = _bioregion_stats(rel, v2)
    built = stats is not None and any(b["built"] for b in meta)
    rows = []
    for b in meta:
        t = (b.get("type") or "").upper()
        if kind != "all" and t != kind.upper():
            continue
        per = (stats or {}).get("per", {}).get(b["bioregion_id"]) if built else None
        area = per[0] if per else None
        rows.append({"bioregion_id": b["bioregion_id"], "place_id": b.get("place_id"), "name": b["name"],
                     "kind": "coastal" if t == "MEOW" else "open_ocean" if t == "PPOW" else None,
                     "realm": b.get("realm"), "province": b.get("province"),
                     "area_km2": _r(area if area is not None else b.get("area_km2"), 3),
                     "protected_km2": _r(per[1], 3) if per else None,
                     "pct_protected": _r(per[1] / area) if per and area else None,
                     "highly_protected_km2": _r(per[2], 3) if per else None,
                     "coral_km2": _r(b.get("coral_km2"), 3), "seamount_count": b.get("seamount_count"),
                     "bbox": b.get("bbox"),
                     "status": AVAILABLE if per and area else NOT_AVAILABLE_YET if not built else NOT_ASSESSED})
    summary = {"total": len(rows), "meeting_30": None, "under_5": None, "open_ocean_meeting_30": None}
    if built:
        vals = [r for r in rows if r["pct_protected"] is not None]
        summary.update(meeting_30=sum(1 for r in vals if r["pct_protected"] >= 0.30),
                       under_5=sum(1 for r in vals if r["pct_protected"] < 0.05),
                       open_ocean_meeting_30=sum(1 for r in vals if r["kind"] == "open_ocean"
                                                 and r["pct_protected"] >= 0.30))
    if max_pct is not None:
        rows = [r for r in rows if r["pct_protected"] is not None and r["pct_protected"] <= float(max_pct)]
    if sort == "pct_protected":
        rows.sort(key=lambda r: (r["pct_protected"] is None, r["pct_protected"] or 0, r["name"] or ""))
    elif sort == "area_km2":
        rows.sort(key=lambda r: (r["area_km2"] is None, -(r["area_km2"] or 0), r["name"] or ""))
    else:
        rows.sort(key=lambda r: ((r["name"] or "").lower(), r["bioregion_id"]))
    total = len(rows)
    return _head(rel, v2) | {
        "status": AVAILABLE if built else NOT_AVAILABLE_YET,
        "note": None if built else ("Protection per ecosystem arrives with the next data release; "
                                    "names and areas are listed."),
        "summary": summary, "total": total, "limit": limit, "offset": offset,
        "next_offset": offset + limit if offset + limit < total else None,
        "rows": rows[offset:offset + limit]}


def choropleth(metric_id: str, *, rel: Release | None = None, v2: V2Release | None = None) -> dict:
    """Country-shade values for one context metric, keyed by eez:<MRGID> and country:<ISO3>
    (the place_id / country_id properties of the v1 eez tiles), with quintile classes 0-4."""
    rel, v2 = _ctx(rel, v2)
    m = v2.metrics_by_id.get(metric_id)
    if m is None:
        raise NotFound(f"Unknown metric '{metric_id}'",
                       hint="GET /api/v2/metrics lists the metric ids (e.g. wgi.rl, iuu.overall).",
                       code="metric_not_found")
    head = _head(rel, v2) | {"metric_id": metric_id, "label": m.get("label"),
                             "plain_label": plain_metric_label(metric_id, m.get("label")), "unit": m.get("unit"),
                             "direction": m.get("direction"), "scope": m.get("scope"), "card": m.get("card")}

    def build():
        t, _ = v2.context()
        if t is None:
            return {"status": NOT_AVAILABLE_YET, "year": None, "breaks": None, "values": {},
                    "note": "country tables arrive with the next data release"}
        sub = t.filter(pc.equal(t.column("metric_id"), metric_id)).select(
            ["place_id", "status", "value", "year", "inherited_from_sovereign"]).to_pylist()
        rows = [r for r in sub if r["place_id"].startswith(("eez:", "country:"))]
        scope_prefix = "eez:" if m.get("scope") == "eez" else "country:"
        ranked = sorted(r["value"] for r in rows if r["status"] == AVAILABLE and r["value"] is not None
                        and r["place_id"].startswith(scope_prefix) and not r["inherited_from_sovereign"])
        breaks = _quantile_breaks(ranked)
        years: dict[int, int] = defaultdict(int)
        values = {}
        for r in rows:
            ok = r["status"] == AVAILABLE and r["value"] is not None
            values[r["place_id"]] = {"value": _r(r["value"], 8) if ok else None, "status": r["status"],
                                     "class": bisect.bisect_right(breaks, r["value"]) if ok and breaks else None}
            if ok and r["year"] is not None:
                years[int(r["year"])] += 1
        year = max(years, key=lambda y: (years[y], y)) if years else None
        return {"status": AVAILABLE if ranked else NOT_ASSESSED, "year": year, "breaks": breaks, "values": values,
                "n_ranked": len(ranked), "class_rule": "quintiles of the source's own countries/EEZs; class 0-4 "
                                                       "= how many breaks the value reaches (direction says which end "
                                                       "is better)"}
    return head | v2._get(f"choropleth:{metric_id}", build)


def _quantile_breaks(vals: list[float]) -> list[float] | None:
    if not vals:
        return None
    n = len(vals)
    out = []
    for q in (0.2, 0.4, 0.6, 0.8):
        pos = q * (n - 1)
        lo = int(pos)
        hi = min(lo + 1, n - 1)
        out.append(round(vals[lo] + (vals[hi] - vals[lo]) * (pos - lo), 8))
    return out


# -- draw-area analysis (ocean_core.area, written separately) ------------------------------------
GEOJSON_TYPES = ("Feature", "FeatureCollection", "Polygon", "MultiPolygon")


def validate_area_geojson(geojson: Any, raw_bytes: int | None = None) -> None:
    """Same limits as uploads (ocean_core.uploads MAX_BYTES / MAX_FEATURES)."""
    from .uploads import MAX_BYTES, MAX_FEATURES, UploadRejected, UploadTooLarge
    if raw_bytes is None:
        try:
            raw_bytes = len(json.dumps(geojson))
        except (TypeError, ValueError):
            raise UploadRejected("geojson is not JSON-serialisable", hint="Send a GeoJSON object.",
                                 code="invalid_geojson")
    if raw_bytes > MAX_BYTES:
        raise UploadTooLarge(f"The area is {raw_bytes:,} bytes; the limit is {MAX_BYTES:,} bytes (5 MB).",
                             hint="Simplify the polygon.", code="area_too_large")
    if not isinstance(geojson, dict) or geojson.get("type") not in GEOJSON_TYPES:
        raise UploadRejected("geojson must be a GeoJSON Feature, FeatureCollection, Polygon or MultiPolygon object",
                             hint='e.g. {"type": "Polygon", "coordinates": [[[lon, lat], ...]]}',
                             code="invalid_geojson")
    if geojson["type"] == "FeatureCollection":
        feats = geojson.get("features")
        if not isinstance(feats, list) or not feats:
            raise UploadRejected("The FeatureCollection has no features.", hint="Add at least one polygon.",
                                 code="invalid_geojson")
        if len(feats) > MAX_FEATURES:
            raise UploadTooLarge(f"{len(feats):,} features; the limit is {MAX_FEATURES:,}.",
                                 hint="Dissolve the polygons first.", code="too_many_features")


def analyze_area(geojson: Any, include_territories: bool = True, *, raw_bytes: int | None = None) -> dict:
    """Validate, then ocean_core.area.analyze_area. Until that module exists (or the function is
    missing) the answer is status not_available_yet, never a made-up number."""
    import importlib
    import inspect
    validate_area_geojson(geojson, raw_bytes)
    try:
        mod = importlib.import_module("ocean_core.area")
    except ModuleNotFoundError as e:
        if e.name not in ("ocean_core.area",):
            raise
        mod = None
    fn = getattr(mod, "analyze_area", None) if mod is not None else None
    if fn is None:
        rel = get_release()
        return {"status": NOT_AVAILABLE_YET, "approximate": True, "method": "0.1° sea grid",
                "release": rel.release_id, "v2_release": get_v2().release_id,
                "sea_km2": None, "land_km2": None, "cells": None, "places": [], "indicators": None, "sites": [],
                "context": None, "what_if": None,
                "warnings": ["The draw-area analysis arrives with the next server release."]}
    params = inspect.signature(fn).parameters
    if "include_territories" in params or any(p.kind == p.VAR_KEYWORD for p in params.values()):
        return fn(geojson, include_territories=include_territories)
    return fn(geojson)


def shortlist_what_if(site_ids, scope_place_id: str = "world", include_territories: bool = True) -> dict:
    """ocean_core.area.shortlist_what_if plus v2_release (docs/wiki/v2-app.md "Shortlist what-if")."""
    from .area import shortlist_what_if as _what_if
    out = _what_if(site_ids, scope_place_id, include_territories)
    out["v2_release"] = get_v2().release_id
    return out

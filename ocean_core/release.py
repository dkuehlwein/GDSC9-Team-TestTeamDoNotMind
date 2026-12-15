"""Lazy, load-once access to the release/ directory (pyarrow only, no geopandas).

Only the small tables are held in memory: units, combos, faces (aggregated per unit as
{layer bitmask: km2}), places, sites and the JSON metadata. Feature tables are read
column-wise on demand by the compat layer and never kept whole.
"""
from __future__ import annotations

import json
import os
import threading
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

from .errors import ReleaseUnavailable
from .text import norm

_REPO_RELEASE = Path(__file__).resolve().parents[1] / "release"

# A site is a gap when protected areas cover less than this share of it (0.1%). Polygon edges
# that merely touch leave slivers (e.g. 0.00004%); those must not count as "some protection".
# Same rule in pipeline/build/sites.py and the map style (frontend/src/layers.ts).
GAP_MAX_SHARE = 0.001


def is_gap(protected_share, fallback=None, max_share: float = GAP_MAX_SHARE) -> bool:
    """Gap rule: protected share below max_share (default GAP_MAX_SHARE). Falls back to a stored
    flag if no share."""
    if protected_share is None or protected_share != protected_share:  # None or NaN
        return bool(fallback)
    return float(protected_share) < max_share


# -- MPAtlas protection level per important site (plan.md "Well protected sites") --------------
# A site is "well protected" when MPAtlas rates at least this share of it fully or highly
# protected. [Ours] 2026-11-21: 30%, the 30x30 benchmark applied to one site. Same value in
# frontend/src/layers.ts WELL_PROTECTED_MIN_SHARE.
WELL_PROTECTED_MIN_SHARE = 0.3
# MPAtlas assesses (almost) all of the site: below this, a low share is "partly assessed".
MPATLAS_FULL_COVERAGE = 0.99
MPATLAS_LEVELS = ("well_protected", "not_well_protected", "partly_assessed", "not_assessed")


def mpatlas_level(site: dict, min_share: float = WELL_PROTECTED_MIN_SHARE) -> dict:
    """Derived MPAtlas fields of a site row (sites.parquet highly_protected_km2 and
    mpatlas_assessed_km2). Since release 2026-12-15.1 mpatlas_assessed_km2 is face-based
    (pipeline/build/sites.py): the site's area minus the parts inside recorded protection
    (WDPA or an MPAtlas zone) whose level is unknown, unresolved or missing; water with no
    protection recorded has a known outcome (not strictly protected). Rule, share over the
    WHOLE site, coverage = assessed / area:
      share >= min_share                      -> well_protected (the unknown part can only raise it)
      coverage <= 0 and no strict area        -> not_assessed (share null, never 0)
      coverage < MPATLAS_FULL_COVERAGE (0.99) -> partly_assessed
      otherwise                               -> not_well_protected."""
    area = site.get("area_km2") or 0.0
    hp = site.get("highly_protected_km2")
    assessed = site.get("mpatlas_assessed_km2")
    if hp is None or assessed is None or area <= 0 or hp != hp:
        return {"highly_protected_share": None, "mpatlas_coverage": None, "mpatlas_level": "not_assessed",
                "well_protected": None}
    share = min(1.0, hp / area)
    # The strict part always has a known level, so coverage is at least the strict share.
    coverage = max(share, min(1.0, assessed / area))
    if share >= min_share:
        level = "well_protected"
    elif coverage <= 0 and hp <= 0:
        level = "not_assessed"
    elif coverage < MPATLAS_FULL_COVERAGE:
        level = "partly_assessed"
    else:
        level = "not_well_protected"
    return {"highly_protected_share": None if level == "not_assessed" else round(share, 6),
            "mpatlas_coverage": round(coverage, 6), "mpatlas_level": level,
            "well_protected": True if level == "well_protected" else False if level == "not_well_protected" else None}


def release_dir() -> Path:
    """RELEASE_DIR env, else /app/release, else <repo>/release."""
    env = os.environ.get("RELEASE_DIR")
    if env:
        return Path(env)
    default = Path("/app/release")
    if (default / "manifest.json").exists():
        return default
    return _REPO_RELEASE


@dataclass(slots=True)
class Unit:
    unit_id: int
    eez_mrgid: Any
    eez_name: str | None
    iho_sea: str | None
    iho_mrgid: Any
    sovereigns: list[str]
    territories: list[str]
    un_region: str | None
    un_subregion: str | None
    is_high_seas: bool
    area_km2: float


@dataclass(slots=True)
class Place:
    place_id: str
    kind: str
    name: str
    iso3: str | None
    unit_ids: tuple[int, ...]
    bbox: list[float] | None
    parent_ids: list[str]
    aliases: list[str]
    norm_name: str = ""
    norm_aliases: tuple[str, ...] = ()
    label_point: list[float] | None = None  # [lon, lat] representative point (largest unit)

    def brief(self) -> dict:
        return {"place_id": self.place_id, "kind": self.kind, "name": self.name, "iso3": self.iso3,
                "bbox": self.bbox, "label_point": self.label_point}


@dataclass(slots=True)
class Layer:
    layer_id: str
    dataset_id: str | None
    category: str | None
    label: str | None
    bit: int
    row: dict = field(default_factory=dict)

    @property
    def mask(self) -> int:
        return 1 << self.bit


class Release:
    def __init__(self, root: Path):
        self.root = Path(root)
        if not (self.root / "manifest.json").exists():
            raise ReleaseUnavailable(
                f"No release found at {self.root}",
                hint="Set RELEASE_DIR to a directory containing manifest.json (see docs/wiki/contracts.md).")
        self.manifest: dict = _json(self.root / "manifest.json")
        self.release_id: str = str(self.manifest.get("release", "unknown"))
        self._load_layers()
        self._load_tables()
        self.datasets: list[dict] = _json(self.root / "datasets.json", [])
        self.datasets_by_id = {d.get("dataset_id"): d for d in self.datasets}
        self.caveats: dict[str, str] = _json(self.root / "caveats.json", {})
        self.quality: dict[str, dict] = {}
        qdir = self.root / "quality"
        if qdir.is_dir():
            for p in sorted(qdir.glob("*.json")):
                rep = _json(p, {})
                self.quality[rep.get("dataset_id") or p.stem] = rep
        self.source_counts: dict = _json(self.root / "tables" / "source_counts.json", {})
        self.mpatlas_iso3 = self._feature_iso3("mpatlas")  # informational only (no longer an assessment rule)
        self.unresolved_units = self._load_unresolved()
        self.area_cache: dict = {}

    def _load_unresolved(self) -> tuple[tuple[str, frozenset], ...]:
        """(feature_id, unit ids) per MPAtlas record in mpatlas.unresolved (tables/mpatlas_unresolved.parquet,
        since 2026-12-15.1); empty for older releases."""
        p = self.root / "tables" / "mpatlas_unresolved.parquet"
        if not p.exists():
            return ()
        d = pq.read_table(p, columns=["feature_id", "unit_ids"]).to_pydict()
        return tuple((str(f), frozenset(int(u) for u in (us or ()))) for f, us in zip(d["feature_id"], d["unit_ids"]))

    # -- loading -------------------------------------------------------------
    def _load_layers(self) -> None:
        raw = _json(self.root / self.manifest.get("layers", "layers.json"), [])
        rows = raw.get("layers", []) if isinstance(raw, dict) else raw
        self.layers: dict[str, Layer] = {}
        for row in rows:
            lid = row["layer_id"]
            if lid not in self.layers:
                self.layers[lid] = Layer(lid, row.get("dataset_id"), row.get("category"), row.get("label"),
                                         len(self.layers), row)

    def _layer(self, lid: str) -> Layer:
        lay = self.layers.get(lid)
        if lay is None:  # combo names a layer the registry lacks: give it a bit anyway
            lay = self.layers[lid] = Layer(lid, None, None, None, len(self.layers), {"layer_id": lid})
        return lay

    def _load_tables(self) -> None:
        t = self.root / "tables"
        combos = pq.read_table(t / "combos.parquet", columns=["combo_id", "layers"]).to_pydict()
        self.combo_mask: dict[int, int] = {}
        for cid, layers in zip(combos["combo_id"], combos["layers"]):
            m = 0
            for lid in layers or []:
                m |= self._layer(lid).mask
            self.combo_mask[int(cid)] = m

        u = pq.read_table(t / "units.parquet").to_pylist()
        self.units: dict[int, Unit] = {}
        for r in u:
            self.units[int(r["unit_id"])] = Unit(
                int(r["unit_id"]), r.get("eez_mrgid"), r.get("eez_name"), r.get("iho_sea"), r.get("iho_mrgid"),
                list(r.get("sovereigns") or []), list(r.get("territories") or []), r.get("un_region"),
                r.get("un_subregion"), bool(r.get("is_high_seas")), float(r.get("area_km2") or 0.0))

        f = pq.read_table(t / "faces.parquet", columns=["unit_id", "combo_id", "area_km2"]).to_pydict()
        agg: dict[int, dict[int, float]] = defaultdict(lambda: defaultdict(float))
        for uid, cid, a in zip(f["unit_id"], f["combo_id"], f["area_km2"]):
            agg[int(uid)][self.combo_mask.get(int(cid), 0)] += float(a or 0.0)
        self.unit_faces: dict[int, tuple[tuple[int, float], ...]] = {
            uid: tuple(d.items()) for uid, d in agg.items()}
        del f, agg

        self.unit_bbox = self._load_unit_bbox()  # {unit_id: [minx,miny,maxx,maxy]} from the eez feature table

        self.places: dict[str, Place] = {}
        for r in pq.read_table(t / "places.parquet").to_pylist():
            p = Place(r["place_id"], r.get("kind") or r["place_id"].split(":")[0], r.get("name") or r["place_id"],
                      r.get("iso3"), tuple(int(x) for x in (r.get("unit_ids") or [])),
                      list(r["bbox"]) if r.get("bbox") else None, list(r.get("parent_ids") or []),
                      list(r.get("aliases") or []))
            self._finalize_place(p)
            self.places[p.place_id] = p

        self._synthesize_places()  # world ocean + combined Mediterranean Sea, derived at load time

        self._load_pressure(t)

        sp = t / "sites.parquet"
        self.sites: list[dict] = pq.read_table(sp).to_pylist() if sp.exists() else []
        for s in self.sites:
            s["is_gap"] = is_gap(s.get("protected_share"), s.get("is_gap"))
            s.update(mpatlas_level(s))
        # Every site carries the pressure keys: null (no GFW tables, or no row for the site), never 0.
        for s in self.sites:
            h, inten = (self.site_pressure or {}).get(str(s.get("feature_id")), (None, None))
            s["fishing_hours"], s["fishing_intensity"] = h, inten

    def _load_pressure(self, t: Path) -> None:
        """GFW fishing hours per year by face (ADR 0006), aggregated per unit as {layer mask: hours}.
        None when the release has no pressure tables (pressure stays not_available_yet)."""
        self.pressure_meta: dict | None = None
        self.unit_pressure: dict[int, tuple[tuple[int, float], ...]] | None = None
        self.site_pressure: dict[str, tuple[float, float | None]] | None = None
        pf, pm = t / "pressure_faces.parquet", t / "pressure_meta.json"
        if not (pf.exists() and pm.exists()):
            return
        self.pressure_meta = _json(pm, {})
        f = pq.read_table(pf, columns=["unit_id", "combo_id", "fishing_hours"]).to_pydict()
        agg: dict[int, dict[int, float]] = defaultdict(lambda: defaultdict(float))
        for uid, cid, h in zip(f["unit_id"], f["combo_id"], f["fishing_hours"]):
            agg[int(uid)][self.combo_mask.get(int(cid), 0)] += float(h or 0.0)
        self.unit_pressure = {uid: tuple(d.items()) for uid, d in agg.items()}
        ps = t / "pressure_sites.parquet"
        if ps.exists():
            r = pq.read_table(ps, columns=["feature_id", "fishing_hours", "fishing_intensity"]).to_pydict()
            self.site_pressure = {str(fid): (float(h), None if i is None else float(i))
                                  for fid, h, i in zip(r["feature_id"], r["fishing_hours"], r["fishing_intensity"])}

    # -- derived places ------------------------------------------------------
    def _load_unit_bbox(self) -> dict[int, list[float]]:
        """Per-unit bounding boxes, read once from the eez feature table (one row per unit).
        Used only to pick a label point; the server holds no polygon geometry."""
        p = self.feature_table_path("eez")
        if p is None:
            return {}
        try:
            names = pq.read_schema(p).names
            if "unit_id" not in names or "bbox" not in names:
                return {}
            t = pq.read_table(p, columns=["unit_id", "bbox"]).to_pydict()
        except Exception:  # noqa: BLE001 - absent/unreadable: label points just stay None
            return {}
        out: dict[int, list[float]] = {}
        for uid, bb in zip(t["unit_id"], t["bbox"]):
            if uid is not None and bb and len(bb) == 4:
                out[int(uid)] = [float(x) for x in bb]
        return out

    def _label_point(self, unit_ids) -> list[float] | None:
        """[lon, lat] centre of the largest unit's bbox (a representative point of the
        biggest polygon). Avoids the (0,0)-ish centroid of a whole-world bbox, which for a
        country with scattered territories (France) would land in the Gulf of Guinea."""
        unit_ids = tuple(unit_ids)
        if len(unit_ids) > 1 and all(u in self.unit_bbox for u in unit_ids) and len(
                {(self.units[u].eez_name or "") for u in unit_ids if u in self.units}) == 1:
            best = self._union_bbox(unit_ids)  # one EEZ cut by seas: label its whole extent
        else:
            best = None
            best_area = -1.0
            for u in unit_ids:
                bb = self.unit_bbox.get(u)
                un = self.units.get(u)
                if not bb or un is None:
                    continue
                if un.area_km2 > best_area:
                    best_area, best = un.area_km2, bb
        if best is None:
            return None
        minx, miny, maxx, maxy = best
        lon = (minx + maxx) / 2.0 if minx <= maxx else (((minx + maxx + 360.0) / 2.0) % 360.0)
        if lon > 180.0:
            lon -= 360.0
        return [round(lon, 6), round((miny + maxy) / 2.0, 6)]

    def _finalize_place(self, p: Place) -> None:
        from .aliases import extra_aliases
        if p.kind == "country" and p.iso3:
            for a in extra_aliases(p.iso3):
                if a not in p.aliases:
                    p.aliases.append(a)
        p.norm_name = norm(p.name)
        p.norm_aliases = tuple(norm(a) for a in p.aliases)
        if p.label_point is None and p.unit_ids:
            p.label_point = self._label_point(self._home_units(p) or p.unit_ids)

    def _home_units(self, p: Place) -> tuple[int, ...]:
        """For a country, the units of its own main EEZ (territory == iso3, no '(...)'
        overseas suffix, not a joint/overlapping zone), so France is labelled off
        mainland France, not in French Polynesia or the Gulf of Guinea."""
        if p.kind != "country" or not p.iso3:
            return ()
        groups: dict[str, list[int]] = defaultdict(list)
        for u in p.unit_ids:
            un = self.units.get(u)
            name = (un.eez_name or "") if un else ""
            if (un and p.iso3 in un.territories and "(" not in name
                    and not name.startswith(("Overlapping", "Joint"))):
                groups[name].append(u)
        if not groups:
            return ()
        best = max(groups.values(), key=lambda us: sum(self.units[u].area_km2 for u in us))
        return tuple(best)

    def _union_bbox(self, unit_ids) -> list[float] | None:
        boxes = [self.unit_bbox[u] for u in unit_ids if u in self.unit_bbox]
        if not boxes:
            return None
        return [min(b[0] for b in boxes), min(b[1] for b in boxes),
                max(b[2] for b in boxes), max(b[3] for b in boxes)]

    def _add_place(self, place_id, kind, name, unit_ids, parent_ids, aliases, iso3=None, bbox=None) -> None:
        if place_id in self.places or not unit_ids:
            return
        uids = tuple(sorted(set(int(u) for u in unit_ids if u in self.units)))
        if not uids:
            return
        p = Place(place_id, kind, name, iso3, uids, bbox or self._union_bbox(uids),
                  list(parent_ids), list(aliases))
        self._finalize_place(p)
        self.places[place_id] = p

    def _synthesize_places(self) -> None:
        """Places the contract requires but the release tables do not materialise:
        - world: the whole ocean (every unit, high seas included);
        - iho:mediterranean-sea: the two IHO Mediterranean basins as one virtual place."""
        all_units = tuple(self.units)
        self._add_place("world", "world", "World ocean", all_units, [],
                        ["world", "global", "ocean", "whole ocean", "high seas and all eezs"])
        med = [pid for pid in ("iho:mediterranean-sea-western-basin", "iho:mediterranean-sea-eastern-basin")
               if pid in self.places]
        if med:
            units: set[int] = set()
            for pid in med:
                units.update(self.places[pid].unit_ids)
            self._add_place("iho:mediterranean-sea", "iho", "Mediterranean Sea", units, [],
                            ["mediterranean", "mediterranean sea", "med sea", "mare nostrum"])

    def _feature_iso3(self, dataset_id: str) -> set[str] | None:
        p = self.feature_table_path(dataset_id)
        if p is None:
            return None
        col = pq.read_table(p, columns=["iso3"]).column("iso3").to_pylist()
        return {c for lst in col for c in (lst or []) if c}

    # -- helpers -------------------------------------------------------------
    def feature_table_path(self, dataset_id: str) -> Path | None:
        p = self.root / "tables" / f"features_{dataset_id}.parquet"
        return p if p.exists() else None

    def mask_of(self, layer_ids) -> int:
        m = 0
        for lid in layer_ids:
            if lid in self.layers:
                m |= self.layers[lid].mask
        return m

    def caveat_text(self, code: str) -> str:
        from .indicators import DEFAULT_CAVEATS
        return self.caveats.get(code) or DEFAULT_CAVEATS.get(code, code)


def _json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        if default is None:
            raise ReleaseUnavailable(f"Missing release file {path.name}", hint="Rebuild the release.")
        return default
    return json.loads(path.read_text(encoding="utf-8"))


_lock = threading.Lock()
_release: Release | None = None


def get_release() -> Release:
    """Load the release once (thread-safe); later calls are a dict lookup."""
    global _release
    if _release is None:
        with _lock:
            if _release is None:
                try:
                    _release = Release(release_dir())
                except ReleaseUnavailable:
                    raise
                except Exception as e:  # malformed or half-written release: typed 503, not a 500
                    raise ReleaseUnavailable(f"Release at {release_dir()} could not be loaded: {e}",
                                             hint="Check the release against docs/wiki/contracts.md.") from e
    return _release


def loaded_release() -> Release | None:
    """The release if already loaded, without triggering a load."""
    return _release


def manifest_release_id() -> str | None:
    """Release id from manifest.json only (cheap; used at startup for /health)."""
    try:
        return str(json.loads((release_dir() / "manifest.json").read_text())["release"])
    except Exception:
        return None


def reset() -> None:
    """Drop the cached release (tests, or after swapping RELEASE_DIR)."""
    global _release
    with _lock:
        _release = None

"""Shared pieces for every source adapter.

Every adapter turns one raw source into the curated contract (plan.md, "Curated data
contract") plus a quality report (contracts.md, `quality/<dataset_id>.json`):

- `CURATED_COLUMNS`: the GeoParquet columns, EPSG:4326.
- `Quality`: records every problem found, by the four categories of the organizers'
  defect seeder, with the action taken (fixed / flagged / quarantined).
- `clean_geometries` / `dedupe`: the generic checks every adapter runs.
- `write_dataset`: writes curated GeoParquet, quarantine, quality report and the
  geometry-free features table, and returns the `datasets.json` row counts.

Nothing is dropped silently: a row is either kept (possibly fixed or flagged) or
written to the quarantine file with its reason.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import os
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

import geopandas as gpd
import numpy as np
import pandas as pd
import shapely
from pyproj import Geod
from shapely.geometry import MultiPolygon, Polygon, box
from shapely.geometry.base import BaseGeometry

ADAPTER_VERSION = "1.0.0"

# --------------------------------------------------------------------------------------
# Paths
# --------------------------------------------------------------------------------------
REPO_ROOT = Path(__file__).resolve().parents[2]  # solution/


def raw_dir() -> Path:
    return Path(os.environ.get("GDSC_RAW_DIR", REPO_ROOT.parent / "resources" / "Datasets"))


def build_dir() -> Path:
    # Always the project cache (gitignored), never a session scratch dir: curated outputs
    # must survive sessions, or every new dataset forces a full ~19 min rebuild.
    if os.environ.get("GDSC_BUILD_DIR"):
        return Path(os.environ["GDSC_BUILD_DIR"])
    return REPO_ROOT / ".build-cache" / "gdsc-build"


def release_dir() -> Path:
    return Path(os.environ.get("GDSC_RELEASE_DIR", REPO_ROOT / "release"))


# --------------------------------------------------------------------------------------
# Contract
# --------------------------------------------------------------------------------------
CURATED_COLUMNS = [
    "feature_id",       # stable, "<prefix>:<source id>"
    "dataset_id",
    "source_id",        # the source's own record id, as a string
    "name",
    "category",         # protected | important | pressure (| reference for EEZ units)
    "status",
    "designation",
    "iso3",             # list<str ISO3>
    "protection_level",  # nullable
    "valid_from",       # nullable partial ISO date string: YYYY, YYYY-MM or YYYY-MM-DD
    "layer_id",         # contracts.md layer id, null for reference datasets
    "geometry_kind",    # polygon | point (points with a reported area are buffered to a
                        # polygon of that area: kind "polygon", attrs.geometry_source
                        # = "point_buffer")
    "attrs",            # JSON string, source-specific fields
    "geometry",
]
FEATURE_TABLE_COLUMNS = [
    "feature_id", "dataset_id", "source_id", "name", "category", "status", "designation",
    "iso3", "protection_level", "valid_from", "layer_id", "geometry_kind", "attrs", "bbox",
]
# checks every report lists in by_check, with 0 when nothing was found
DEFAULT_CHECKS = {
    "uniqueness": ("duplicate_feature_id", "exact_duplicate", "near_duplicate"),
    "completeness": ("missing_geometry", "missing_name"),
    "referential_consistency": ("invalid_iso3",),
    "outliers": ("invalid_geometry", "coordinates_out_of_range"),
}
QUALITY_CATEGORIES = ("uniqueness", "completeness", "referential_consistency", "outliers")
ACTIONS = ("fixed", "flagged", "quarantined")

# ISO 3166-1 alpha-3, all 249 officially assigned codes.
ISO3_CODES = frozenset("""
ABW AFG AGO AIA ALA ALB AND ARE ARG ARM ASM ATA ATF ATG AUS AUT AZE BDI BEL BEN BES BFA
BGD BGR BHR BHS BIH BLM BLR BLZ BMU BOL BRA BRB BRN BTN BVT BWA CAF CAN CCK CHE CHL CHN
CIV CMR COD COG COK COL COM CPV CRI CUB CUW CXR CYM CYP CZE DEU DJI DMA DNK DOM DZA ECU
EGY ERI ESH ESP EST ETH FIN FJI FLK FRA FRO FSM GAB GBR GEO GGY GHA GIB GIN GLP GMB GNB
GNQ GRC GRD GRL GTM GUF GUM GUY HKG HMD HND HRV HTI HUN IDN IMN IND IOT IRL IRN IRQ ISL
ISR ITA JAM JEY JOR JPN KAZ KEN KGZ KHM KIR KNA KOR KWT LAO LBN LBR LBY LCA LIE LKA LSO
LTU LUX LVA MAC MAF MAR MCO MDA MDG MDV MEX MHL MKD MLI MLT MMR MNE MNG MNP MOZ MRT MSR
MTQ MUS MWI MYS MYT NAM NCL NER NFK NGA NIC NIU NLD NOR NPL NRU NZL OMN PAK PAN PCN PER
PHL PLW PNG POL PRI PRK PRT PRY PSE PYF QAT REU ROU RUS RWA SAU SDN SEN SGP SGS SHN SJM
SLB SLE SLV SMR SOM SPM SRB SSD STP SUR SVK SVN SWE SWZ SXM SYC SYR TCA TCD TGO THA TJK
TKL TKM TLS TON TTO TUN TUR TUV TWN TZA UGA UKR UMI URY USA UZB VAT VCT VEN VGB VIR VNM
VUT WLF WSM YEM ZAF ZMB ZWE
""".split())
# Non-ISO jurisdiction tokens that sources use on purpose. Kept out of `iso3`, recorded
# in attrs, and not counted as defects.
SPECIAL_JURISDICTIONS = {"ABNJ": "Areas beyond national jurisdiction"}

GEOD = Geod(ellps="WGS84")


# --------------------------------------------------------------------------------------
# Quality report
# --------------------------------------------------------------------------------------
@dataclass
class Quality:
    """Collects defects for one adapter run (possibly several output datasets)."""

    entries: list[dict] = field(default_factory=list)
    notes: dict[str, list[str]] = field(default_factory=dict)
    # Structured per-dataset figures for the report's "stats" key (e.g. MPAtlas unresolved km2).
    stats: dict[str, dict] = field(default_factory=dict)

    def add(self, category: str, defect_type: str, action: str, feature_ids: Iterable,
            dataset_ids: Iterable | str | None = None, detail: Iterable | str | None = None) -> None:
        assert category in QUALITY_CATEGORIES, category
        assert action in ACTIONS, action
        ids = [str(x) for x in feature_ids]
        if not ids:
            return
        ds = _broadcast(dataset_ids, len(ids))
        dts = _broadcast(detail, len(ids))
        for fid, d, det in zip(ids, ds, dts):
            self.entries.append({"category": category, "defect_type": defect_type,
                                 "action": action, "feature_id": fid, "dataset_id": d,
                                 "detail": det})

    def note(self, dataset_id: str, text: str) -> None:
        self.notes.setdefault(dataset_id, []).append(text)

    def report(self, dataset_id: str, checked: int) -> dict:
        rows = [e for e in self.entries if e["dataset_id"] in (dataset_id, None)]
        cats: dict[str, Any] = {}
        for cat in QUALITY_CATEGORIES:
            sub = [e for e in rows if e["category"] == cat]
            by_type: dict[str, dict] = {}
            for e in sub:
                t = by_type.setdefault(e["defect_type"], {"count": 0, "fixed": 0, "flagged": 0,
                                                          "quarantined": 0})
                t["count"] += 1
                t[e["action"]] += 1
            examples = []
            seen_types: set[str] = set()
            # one example per defect type first, then fill up to 5
            for e in sub:
                if e["defect_type"] not in seen_types and len(examples) < 5:
                    seen_types.add(e["defect_type"])
                    examples.append(_example(e))
            for e in sub:
                if len(examples) >= 5:
                    break
                ex = _example(e)
                if ex not in examples:
                    examples.append(ex)
            by_check = {t: v["count"] for t, v in by_type.items()}
            for t in DEFAULT_CHECKS.get(cat, ()):
                by_check.setdefault(t, 0)
            cats[cat] = {
                "count": len(sub),
                "by_check": dict(sorted(by_check.items())),
                "fixed": sum(e["action"] == "fixed" for e in sub),
                "flagged": sum(e["action"] == "flagged" for e in sub),
                "quarantined": sum(e["action"] == "quarantined" for e in sub),
                "examples": examples,
                "by_type": by_type,
            }
        return {
            "dataset_id": dataset_id,
            "checked": int(checked),
            "generated_at": now_iso(),
            "adapter_version": ADAPTER_VERSION,
            "categories": cats,
            "notes": self.notes.get(dataset_id, []),
            **({"stats": self.stats[dataset_id]} if self.stats.get(dataset_id) else {}),
        }


def _broadcast(value, n):
    if value is None or isinstance(value, str):
        return [value] * n
    out = list(value)
    assert len(out) == n
    return out


def _example(e: dict) -> dict:
    ex = {"feature_id": e["feature_id"], "defect_type": e["defect_type"], "action": e["action"]}
    if e.get("detail") is not None:
        ex["detail"] = e["detail"]
    return ex


# --------------------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------------------
def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def is_blank(v: Any) -> bool:
    if v is None:
        return True
    if isinstance(v, float) and math.isnan(v):
        return True
    try:
        if pd.isna(v):
            return True
    except (TypeError, ValueError):
        pass
    # some sources write the literal string "None" (MPAtlas wdpa_pid, sovereign)
    return isinstance(v, str) and v.strip().lower() in _NULL_STRINGS


_NULL_STRINGS = {"", "none", "null", "nan", "n/a"}


def jsonable(v: Any) -> Any:
    if isinstance(v, dict):
        return {str(k): jsonable(x) for k, x in v.items()}
    if isinstance(v, (list, tuple, np.ndarray)):
        return [jsonable(x) for x in v]
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (np.floating, float)):
        f = float(v)
        return None if math.isnan(f) or math.isinf(f) else f
    if isinstance(v, (np.bool_,)):
        return bool(v)
    if isinstance(v, (pd.Timestamp, dt.datetime, dt.date)):
        return v.isoformat()
    if v is None or v is pd.NA or v is pd.NaT:
        return None
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    return v


def attrs_json(d: dict) -> str:
    return json.dumps(jsonable(d), ensure_ascii=False, sort_keys=True)


def slug(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


_DUP_SUFFIX = re.compile(r"\b(copy|dup|dupe|duplicate|near ?dup\w*)$")


def norm_name(s: Any) -> str:
    """Name key for near-duplicate matching: accent/case/punctuation-insensitive, with
    common duplicate suffixes ("copy", "(2)", "_1") removed."""
    if is_blank(s):
        return ""
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9]+", " ", s).strip()
    for _ in range(2):
        s = _DUP_SUFFIX.sub("", s).strip()
    return s


def parse_iso3_list(value: Any, sep: str = r"[;,/ ]+") -> tuple[list[str], list[str], list[str]]:
    """Split a multi-country code string. Returns (valid ISO3, special tokens, unknown)."""
    if is_blank(value):
        return [], [], []
    valid, special, unknown = [], [], []
    for tok in re.split(sep, str(value).strip().upper()):
        if not tok:
            continue
        if tok in ISO3_CODES:
            (valid if tok not in valid else []).append(tok)
        elif tok in SPECIAL_JURISDICTIONS:
            special.append(tok)
        else:
            unknown.append(tok)
    return valid, special, unknown


def partial_date(v: Any) -> str | None:
    """Normalise a partial date (YYYY, YYYY-MM, YYYY-MM-DD, or a year number) to a string."""
    if is_blank(v):
        return None
    if isinstance(v, (int, np.integer, float, np.floating)):
        y = int(v)
        return f"{y:04d}" if 1000 <= y <= 2100 else None
    s = str(v).strip()[:10]
    m = re.match(r"^(\d{4})(-\d{2})?(-\d{2})?$", s)
    return s if m else None


# --------------------------------------------------------------------------------------
# Geometry helpers
# --------------------------------------------------------------------------------------
_WORLD = box(-180, -90, 180, 90)
_WINDOWS = [(-360.0, box(180, -90, 540, 90)), (0.0, _WORLD), (360.0, box(-540, -90, -180, 90))]


def _polygonal(g: BaseGeometry | None) -> BaseGeometry | None:
    """Keep only the polygonal parts of a geometry (make_valid can return collections)."""
    if g is None or g.is_empty:
        return None
    if g.geom_type in ("Polygon", "MultiPolygon"):
        return g
    parts = [p for p in shapely.get_parts(g) if p.geom_type in ("Polygon", "MultiPolygon")]
    if not parts:
        return None
    polys: list[Polygon] = []
    for p in parts:
        polys.extend(shapely.get_parts(p) if p.geom_type == "MultiPolygon" else [p])
    return MultiPolygon(polys) if len(polys) > 1 else polys[0]


def wrap_to_world(g: BaseGeometry) -> BaseGeometry | None:
    """Cut a polygon whose longitudes run past +/-180 (but stay within +/-540) into pieces
    inside [-180, 180], shifting each piece back by 360 degrees."""
    minx, _, maxx, _ = g.bounds
    if minx >= -180 and maxx <= 180:
        return g
    pieces = []
    for shift, window in _WINDOWS:
        part = g.intersection(window)
        if not part.is_empty:
            pieces.append(shapely.affinity.translate(part, xoff=shift) if shift else part)
    return _polygonal(shapely.union_all(pieces)) if pieces else None


def crosses_antimeridian(g: BaseGeometry) -> bool:
    """True if any ring has a step of more than 180 degrees of longitude, i.e. was drawn
    across the antimeridian instead of being split at it."""
    if g is None or g.is_empty or g.geom_type not in ("Polygon", "MultiPolygon"):
        return False
    for ring in shapely.get_rings(shapely.get_parts(g)):
        x = shapely.get_coordinates(ring)[:, 0]
        if len(x) > 1 and np.abs(np.diff(x)).max() > 180:
            return True
    return False


def split_antimeridian(g: BaseGeometry) -> BaseGeometry | None:
    """Split polygons drawn across the antimeridian. Each crossing polygon part is
    unwrapped (negative longitudes +360) and cut back into [-180, 180]."""
    out = []
    for part in shapely.get_parts(g):
        if crosses_antimeridian(part):
            unwrapped = shapely.transform(part, lambda c: np.column_stack(
                [np.where(c[:, 0] < 0, c[:, 0] + 360.0, c[:, 0]), c[:, 1]]))
            unwrapped = shapely.make_valid(unwrapped) if not unwrapped.is_valid else unwrapped
            w = wrap_to_world(_polygonal(unwrapped)) if _polygonal(unwrapped) else None
            if w is not None:
                out.append(w)
        else:
            out.append(part)
    return _polygonal(shapely.union_all(out)) if out else None


def geodesic_area_km2(g: BaseGeometry | None) -> float:
    """Geodesic area on WGS84. Points/lines are 0, None is NaN. Latitudes are clamped to
    +/-89.9999 first: pyproj.Geod returns NaN for rings running along the pole (e.g.
    "High Seas of the Arctic Ocean"), and the clamp changes the area by < 1e-6 %."""
    if g is None:
        return float("nan")
    if g.is_empty or g.geom_type not in ("Polygon", "MultiPolygon", "GeometryCollection"):
        return 0.0
    b = g.bounds
    if b[1] < -89.9999 or b[3] > 89.9999:
        g = shapely.transform(g, lambda c: np.column_stack([c[:, 0], np.clip(c[:, 1], -89.9999, 89.9999)]))
    area = abs(GEOD.geometry_area_perimeter(g)[0]) / 1e6
    if not math.isfinite(area):
        # last resort: sum per polygon part
        area = sum(abs(GEOD.geometry_area_perimeter(p)[0]) for p in shapely.get_parts(g)) / 1e6
    return float(area)


def geodesic_circle(lon: float, lat: float, area_km2: float, n: int = 64) -> BaseGeometry | None:
    """A geodesic circle of the given area around a point, antimeridian-safe."""
    if area_km2 <= 0:
        return None
    # A regular n-gon covers n/(2pi)*sin(2pi/n) of its circle; scale the radius so the
    # polygon itself has the reported area.
    ratio = n / (2 * math.pi) * math.sin(2 * math.pi / n)
    radius_m = math.sqrt(area_km2 / (math.pi * ratio)) * 1000.0
    az = np.linspace(0, 360, n, endpoint=False)
    lons, lats, _ = GEOD.fwd(np.full(n, lon), np.full(n, lat), az, np.full(n, radius_m))
    lons = np.asarray(lons)
    lons = lon + ((lons - lon + 180.0) % 360.0) - 180.0  # continuous around the centre
    lats = np.clip(np.asarray(lats), -90, 90)
    poly = Polygon(np.column_stack([lons, lats]))
    if not poly.is_valid:
        poly = _polygonal(shapely.make_valid(poly))
    return wrap_to_world(poly) if poly is not None else None


def bbox_antimeridian(g: BaseGeometry | None) -> list[float] | None:
    """[minx, miny, maxx, maxy]. For features split at the antimeridian the tighter box
    across it is returned, with minx > maxx (contracts.md, places.bbox)."""
    if g is None or g.is_empty:
        return None
    minx, miny, maxx, maxy = g.bounds
    if maxx - minx <= 180:
        return [minx, miny, maxx, maxy]
    pb = shapely.bounds(shapely.get_parts(g))
    if ((pb[:, 2] - pb[:, 0]) > 180).any():  # one part spans the globe (e.g. circumpolar)
        return [minx, miny, maxx, maxy]
    shifted_min = np.where(pb[:, 2] <= 0, pb[:, 0] + 360, pb[:, 0])
    shifted_max = np.where(pb[:, 2] <= 0, pb[:, 2] + 360, pb[:, 2])
    smin, smax = float(shifted_min.min()), float(shifted_max.max())
    if smax - smin < maxx - minx:
        return [smin if smin <= 180 else smin - 360, miny, smax - 360 if smax > 180 else smax, maxy]
    return [minx, miny, maxx, maxy]


_UNITS_CACHE: dict = {}


def load_units_index(path: Path | None = None):
    """(geometries, territories, is_high_seas, STRtree) of the curated EEZ x IHO units, or
    None if the eez adapter has not run. Used to recover country codes from location."""
    p = path or build_dir() / "curated" / "eez.parquet"
    if str(p) in _UNITS_CACHE:
        return _UNITS_CACHE[str(p)]
    if not p.exists():
        return None
    u = gpd.read_parquet(p, columns=["territories", "sovereigns", "is_high_seas", "geometry"])
    ters = [list(t) if len(t) else list(s) for t, s in zip(u["territories"], u["sovereigns"])]
    out = (u.geometry.values, ters, u["is_high_seas"].to_numpy(), shapely.STRtree(u.geometry.values))
    _UNITS_CACHE[str(p)] = out
    return out


def iso3_from_location(g: BaseGeometry, units=None) -> tuple[list[str], list[str]] | None:
    """Country codes of the units a feature lies in: (iso3 list, special tokens). A feature
    wholly on the high seas gets ([], ["ABNJ"]). Features on land (no unit touched) take
    the nearest unit. None if no unit index is available."""
    units = units if units is not None else load_units_index()
    if units is None or g is None or g.is_empty:
        return None
    geoms, ters, hs, tree = units
    idx = tree.query(g, predicate="intersects")
    if len(idx) == 0:
        idx = tree.query_nearest(g)
    codes: list[str] = []
    for i in idx:
        codes.extend(c for c in ters[i] if c not in codes)
    special = ["ABNJ"] if hs[idx].any() else []
    return codes, special


# --------------------------------------------------------------------------------------
# Marine part of a feature (sea = union of the EEZ x IHO units, EEZs plus high seas)
# --------------------------------------------------------------------------------------
def _katana(g: BaseGeometry, max_vertices: int = 2000, depth: int = 0) -> list[BaseGeometry]:
    """Cut a large polygon into pieces of at most ~max_vertices, so a clip against it only
    touches the few small pieces near the feature (10.8M unit vertices -> ~10k pieces)."""
    if shapely.get_num_coordinates(g) <= max_vertices or depth > 12:
        return [g]
    x0, y0, x1, y1 = g.bounds
    if x1 - x0 >= y1 - y0:
        m = (x0 + x1) / 2
        halves = [box(x0, y0, m, y1), box(m, y0, x1, y1)]
    else:
        m = (y0 + y1) / 2
        halves = [box(x0, y0, x1, m), box(x0, m, x1, y1)]
    out: list[BaseGeometry] = []
    for b in halves:
        p = _polygonal(shapely.intersection(g, b))
        if p is not None and not p.is_empty:
            out += _katana(p, max_vertices, depth + 1)
    return out


_SEA: dict = {}


def _sea_init(wkbs: list[bytes]) -> None:
    _SEA["g"] = np.array(shapely.from_wkb(wkbs))
    _SEA["t"] = shapely.STRtree(_SEA["g"])


def _sea_one(wkb: bytes) -> tuple[bytes | None, float, float]:
    g = shapely.from_wkb(wkb)
    total = geodesic_area_km2(g)
    idx = _SEA["t"].query(g, predicate="intersects")
    if len(idx) == 0:
        return None, total, 0.0
    parts = [_polygonal(shapely.intersection(g, _SEA["g"][i])) for i in idx]
    sea = _polygonal(shapely.union_all([p for p in parts if p is not None])) if any(
        p is not None for p in parts) else None
    if sea is None or sea.is_empty:
        return None, total, 0.0
    return shapely.to_wkb(sea), total, geodesic_area_km2(sea)


def sea_parts(geoms: Iterable[BaseGeometry], workers: int | None = None,
              units_path: Path | None = None) -> list[tuple[BaseGeometry | None, float, float]]:
    """For each polygonal geometry: (its part at sea or None, total km2, sea km2).
    Sea = the curated EEZ x IHO units (the eez adapter must have run). ~10 s for the
    16k KBA polygons on 14 processes."""
    from concurrent.futures import ProcessPoolExecutor
    p = units_path or build_dir() / "curated" / "eez.parquet"
    if not p.exists():
        raise SystemExit(f"{p} missing: run the eez adapter first (the sea clip needs the units)")
    units = gpd.read_parquet(p, columns=["geometry"]).geometry.values
    pieces = [shapely.to_wkb(x) for g in units for x in _katana(g)]
    workers = workers or max(1, (os.cpu_count() or 2) - 2)
    with ProcessPoolExecutor(max_workers=workers, initializer=_sea_init, initargs=(pieces,)) as ex:
        res = list(ex.map(_sea_one, [shapely.to_wkb(g) for g in geoms], chunksize=16))
    return [(shapely.from_wkb(w) if w is not None else None, t, s) for w, t, s in res]


# --------------------------------------------------------------------------------------
# Generic checks
# --------------------------------------------------------------------------------------
def clean_geometries(gdf: gpd.GeoDataFrame, q: Quality) -> tuple[gpd.GeoDataFrame, pd.DataFrame]:
    """Outlier and geometry checks shared by all adapters.

    - missing / empty geometry -> quarantined (completeness)
    - Z coordinates -> dropped (fixed)
    - longitudes in 0..360 for the whole dataset -> shifted (fixed); single features out
      of [-180, 180] or latitudes out of [-90, 90] -> quarantined (outliers), because the
      true position cannot be recovered
    - rings drawn across the antimeridian -> split (fixed)
    - invalid geometry -> make_valid, polygonal parts kept (fixed); nothing left ->
      quarantined
    Point features (`geometry_kind == "point"`) skip the polygon steps.
    Returns (kept, quarantined rows with `quarantine_reason`).
    """
    gdf = gdf.copy()
    quarantine: list[pd.DataFrame] = []
    ds = gdf["dataset_id"]

    def _quarantine(mask: pd.Series, category: str, defect: str, reason_detail=None):
        nonlocal gdf, ds
        if not mask.any():
            return
        bad = gdf[mask].copy()
        q.add(category, defect, "quarantined", bad["feature_id"], bad["dataset_id"],
              reason_detail if reason_detail is not None else None)
        bad["quarantine_reason"] = f"{category}:{defect}"
        quarantine.append(bad)
        gdf = gdf[~mask].copy()
        ds = gdf["dataset_id"]

    geoms = gdf.geometry.values
    missing = pd.Series(shapely.is_missing(geoms) | shapely.is_empty(geoms), index=gdf.index)
    _quarantine(missing, "completeness", "missing_geometry")

    geoms = gdf.geometry.values
    hz = shapely.has_z(geoms)
    if hz.any():
        q.add("outliers", "z_coordinate_dropped", "fixed", gdf["feature_id"][hz], ds[hz])
        gdf.loc[hz, "geometry"] = shapely.force_2d(geoms[hz])

    b = shapely.bounds(gdf.geometry.values)
    lon_bad = (b[:, 0] < -180 - 1e-9) | (b[:, 2] > 180 + 1e-9)
    lat_bad = (b[:, 1] < -90 - 1e-9) | (b[:, 3] > 90 + 1e-9)
    in_0_360 = (b[:, 0] >= 0) & (b[:, 2] <= 360)
    if len(b) and lon_bad.mean() > 0.5 and (in_0_360 | ~lon_bad).all():
        # whole dataset in 0..360 convention: a convention, not a defect per feature
        fix = lon_bad & ~lat_bad
        idx = gdf.index[fix]
        q.add("outliers", "longitude_0_360_shifted", "fixed", gdf.loc[idx, "feature_id"],
              gdf.loc[idx, "dataset_id"])
        for i in idx:
            g = shapely.affinity.translate(gdf.at[i, "geometry"], xoff=-360)
            gdf.at[i, "geometry"] = wrap_to_world(g) if g.geom_type != "Point" else g
        b = shapely.bounds(gdf.geometry.values)
        lon_bad = (b[:, 0] < -180 - 1e-9) | (b[:, 2] > 180 + 1e-9)
    detail = [f"bounds={[round(x, 4) for x in bb]}" for bb in b[lon_bad | lat_bad]]
    _quarantine(pd.Series(lon_bad | lat_bad, index=gdf.index), "outliers",
                "coordinates_out_of_range", detail)

    # float noise just past the edge (e.g. 180.0000000000002 in EEZ and WDPA): clamp
    b = shapely.bounds(gdf.geometry.values)
    eps = (b[:, 0] < -180) | (b[:, 2] > 180) | (b[:, 1] < -90) | (b[:, 3] > 90)
    if eps.any():
        idx = gdf.index[eps]
        q.add("outliers", "coordinate_float_noise_clamped", "fixed", gdf.loc[idx, "feature_id"],
              gdf.loc[idx, "dataset_id"])
        gdf.loc[idx, "geometry"] = [shapely.transform(g, lambda c: np.column_stack(
            [np.clip(c[:, 0], -180, 180), np.clip(c[:, 1], -90, 90)])) for g in gdf.loc[idx, "geometry"]]

    poly = (gdf["geometry_kind"] != "point").to_numpy()
    cross = np.array([poly[i] and crosses_antimeridian(g) for i, g in enumerate(gdf.geometry.values)],
                     dtype=bool)
    if cross.any():
        idx = gdf.index[cross]
        q.add("outliers", "antimeridian_crossing_split", "fixed", gdf.loc[idx, "feature_id"],
              gdf.loc[idx, "dataset_id"])
        gdf.loc[idx, "geometry"] = [split_antimeridian(g) for g in gdf.loc[idx, "geometry"]]

    geoms = gdf.geometry.values
    invalid = poly & ~shapely.is_valid(geoms)
    if invalid.any():
        idx = gdf.index[invalid]
        reasons = [shapely.is_valid_reason(g).split("[")[0] for g in geoms[invalid]]
        q.add("outliers", "invalid_geometry", "fixed", gdf.loc[idx, "feature_id"],
              gdf.loc[idx, "dataset_id"], reasons)
        fixed = shapely.make_valid(geoms[invalid], method="structure", keep_collapsed=False)
        gdf.loc[idx, "geometry"] = [_polygonal(g) for g in fixed]

    geoms = gdf.geometry.values
    bad_type = poly & np.array([g is None or g.is_empty or g.geom_type not in ("Polygon", "MultiPolygon")
                                for g in geoms])
    _quarantine(pd.Series(bad_type, index=gdf.index), "outliers", "no_polygonal_geometry")

    # normalise Polygon -> MultiPolygon for a uniform column
    gdf["geometry"] = [MultiPolygon([g]) if g is not None and g.geom_type == "Polygon" else g
                       for g in gdf.geometry.values]
    gdf = gpd.GeoDataFrame(gdf, geometry="geometry", crs="EPSG:4326")
    qdf = pd.concat(quarantine) if quarantine else pd.DataFrame()
    return gdf, qdf


def _iou(a: BaseGeometry, b: BaseGeometry) -> float:
    try:
        inter = a.intersection(b).area
        union = a.area + b.area - inter
        return inter / union if union > 0 else (1.0 if a.equals(b) else 0.0)
    except shapely.errors.GEOSException:
        return 0.0


def dedupe(gdf: gpd.GeoDataFrame, q: Quality, key_cols: list[str], *, site_col: str | None = None,
           distinct_site_cols: tuple[str, ...] = ("designation", "status"),
           near_tol_deg: float = 0.01, near_iou: float = 0.95) -> tuple[gpd.GeoDataFrame, pd.DataFrame]:
    """Uniqueness checks.

    1. Repeated `feature_id` -> later rows quarantined (`duplicate_feature_id`).
    2. Same record content (`key_cols`, normalised name) and the same or nearly the
       same geometry (bbox within `near_tol_deg`, IoU >= `near_iou`) under a different
       id -> later rows quarantined (`exact_duplicate` / `near_duplicate`). The first
       row in source order is kept, so appended copies are the ones removed. If
       `site_col` is given and the two rows carry different source site ids, both are
       distinct records in the source (e.g. a WDPA site reported twice under two
       SITE_IDs): flagged (`possible_duplicate_distinct_site`) instead, and marked in
       attrs.possible_duplicate_of.
    3. Identical geometry but different record content -> flagged
       (`shared_geometry`): legitimate in the sources (zones drawn with their site's
       boundary, the same area under two designations), but double-counts if areas are
       summed per feature instead of dissolved.
    """
    gdf = gdf.copy()
    quarantine: list[pd.DataFrame] = []

    dup_id = gdf["feature_id"].duplicated(keep="first")
    if dup_id.any():
        bad = gdf[dup_id].copy()
        q.add("uniqueness", "duplicate_feature_id", "quarantined", bad["feature_id"], bad["dataset_id"])
        bad["quarantine_reason"] = "uniqueness:duplicate_feature_id"
        quarantine.append(bad)
        gdf = gdf[~dup_id]

    key = gdf["name"].map(norm_name)
    for c in key_cols:
        key = key + "|" + gdf[c].map(lambda v: json.dumps(jsonable(v), sort_keys=True))
    gdf = gdf.assign(_key=key.values)
    drop_idx: list = []
    drop_kind: list[str] = []
    drop_of: list[str] = []
    flag_idx: list = []
    flag_of: list[str] = []
    for _, grp in gdf[gdf["_key"].duplicated(keep=False)].groupby("_key", sort=False):
        rows = list(grp.itertuples())
        kept: list = []
        for r in rows:
            g = r.geometry
            match = None
            for k in kept:
                kg = k.geometry
                if g.geom_type != kg.geom_type and "Point" in (g.geom_type + kg.geom_type):
                    continue
                if np.abs(np.array(g.bounds) - np.array(kg.bounds)).max() > near_tol_deg:
                    continue
                if shapely.equals_exact(g, kg, tolerance=0) or g.equals(kg):
                    match = (k, "exact_duplicate")
                    break
                if "Point" in g.geom_type or _iou(g, kg) >= near_iou:
                    match = (k, "near_duplicate")
                    break
            if match and site_col and str(getattr(r, site_col)) != str(getattr(match[0], site_col)):
                # two source sites: a possible duplicate only if they also agree on
                # `distinct_site_cols` (e.g. the same designation reported twice); the
                # same place under two designations is normal and not a defect
                if all(str(getattr(r, c)) == str(getattr(match[0], c)) for c in distinct_site_cols):
                    flag_idx.append(r.Index)
                    flag_of.append(match[0].feature_id)
                kept.append(r)
            elif match:
                drop_idx.append(r.Index)
                drop_kind.append(match[1])
                drop_of.append(match[0].feature_id)
            else:
                kept.append(r)
    if flag_idx:
        q.add("uniqueness", "possible_duplicate_distinct_site", "flagged", gdf.loc[flag_idx, "feature_id"],
              gdf.loc[flag_idx, "dataset_id"], [f"same record and geometry as {o}, different site id"
                                                 for o in flag_of])
        gdf.loc[flag_idx, "_possible_duplicate_of"] = flag_of
    if drop_idx:
        bad = gdf.loc[drop_idx].copy()
        for kind in ("exact_duplicate", "near_duplicate"):
            sel = [i for i, kd in zip(drop_idx, drop_kind) if kd == kind]
            of = [o for o, kd in zip(drop_of, drop_kind) if kd == kind]
            q.add("uniqueness", kind, "quarantined", gdf.loc[sel, "feature_id"],
                  gdf.loc[sel, "dataset_id"], [f"duplicate of {o}" for o in of])
        bad["quarantine_reason"] = ["uniqueness:" + k for k in drop_kind]
        bad["duplicate_of"] = drop_of
        quarantine.append(bad.drop(columns="_key"))
        gdf = gdf.drop(index=drop_idx)

    wkb = pd.Series(shapely.to_wkb(shapely.normalize(gdf.geometry.values)), index=gdf.index)
    shared = wkb.duplicated(keep=False) & (gdf["geometry_kind"] != "point")
    if shared.any():
        sub = gdf[shared]
        groups = pd.DataFrame({"w": wkb[shared].values, "f": sub["feature_id"].values})
        others = groups.groupby("w")["f"].agg(list)
        peers = [[x for x in others[w] if x != f] for w, f in zip(groups["w"], groups["f"])]
        q.add("uniqueness", "shared_geometry", "flagged", sub["feature_id"], sub["dataset_id"],
              [f"same geometry as {', '.join(p[:3])}" + (" ..." if len(p) > 3 else "") for p in peers])
        gdf.loc[shared, "_shared_geometry_with"] = pd.Series(peers, index=sub.index, dtype=object)
    gdf = gdf.drop(columns="_key")
    qdf = pd.concat(quarantine) if quarantine else pd.DataFrame()
    return gdf, qdf


def resolve_iso3(gdf: gpd.GeoDataFrame, q: Quality, units=None) -> tuple[gpd.GeoDataFrame, pd.DataFrame]:
    """Rows whose country code could not be read or recovered from other fields carry
    `_iso3_pending` = "category|defect_type|detail". Recover their codes from location
    (EEZ x IHO units; fixed). If no unit index is available the row is quarantined: the
    organizers' scorer counts a kept row with a bad code as not handled (REQ-44)."""
    if "_iso3_pending" not in gdf.columns:
        return gdf, pd.DataFrame()
    gdf = gdf.copy()
    pend = gdf["_iso3_pending"].notna()
    quarantine = []
    new_iso3: dict = {}
    units = units if units is not None else load_units_index()
    for i in gdf.index[pend]:
        cat, defect, detail = gdf.at[i, "_iso3_pending"].split("|", 2)
        res = iso3_from_location(gdf.at[i, "geometry"], units) if units is not None else None
        fid, ds = gdf.at[i, "feature_id"], gdf.at[i, "dataset_id"]
        if res is None or not (res[0] or res[1]):
            q.add(cat, defect, "quarantined", [fid], ds, f"{detail}; not recoverable")
            quarantine.append(i)
            continue
        codes, special = res
        new_iso3[i] = codes
        a = json.loads(gdf.at[i, "attrs"])
        a["iso3_source"] = "location (EEZ x IHO units)"
        if special and not codes:
            a["jurisdiction"] = special[0]
        gdf.at[i, "attrs"] = attrs_json(a)
        q.add(cat, defect, "fixed", [fid], ds, f"{detail} -> {';'.join(codes or special)} from location")
    if new_iso3:
        gdf["iso3"] = [new_iso3.get(i, v) for i, v in zip(gdf.index, gdf["iso3"])]
    bad = gdf.loc[quarantine].copy()
    if len(bad):
        bad["quarantine_reason"] = [v.split("|")[0] + ":" + v.split("|")[1] for v in bad["_iso3_pending"]]
    gdf = gdf.drop(index=quarantine).drop(columns="_iso3_pending")
    return gdf, bad.drop(columns="_iso3_pending") if len(bad) else pd.DataFrame()


def merge_attr(gdf: pd.DataFrame, column: str, attr_key: str) -> pd.DataFrame:
    """Move a helper column into the attrs JSON (skipping nulls) and drop it."""
    if column not in gdf.columns:
        return gdf
    out = []
    for a, v in zip(gdf["attrs"], gdf[column]):
        d = json.loads(a)
        if not is_blank(v):
            d[attr_key] = jsonable(v)
        out.append(attrs_json(d))
    gdf = gdf.copy()
    gdf["attrs"] = out
    return gdf.drop(columns=column)


# --------------------------------------------------------------------------------------
# Writing
# --------------------------------------------------------------------------------------
@dataclass
class DatasetResult:
    dataset_id: str
    raw_count: int
    kept_count: int
    quarantined_count: int
    quality: dict
    layer_counts: dict
    geometry_kinds: dict
    paths: dict


def _to_writeable(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    for c in df.columns:
        if c == "geometry":
            continue
        if df[c].dtype == object and df[c].map(lambda v: isinstance(v, (dict, list))).any() and c != "iso3":
            df[c] = df[c].map(lambda v: json.dumps(jsonable(v)) if isinstance(v, (dict, list)) else v)
    return df


def write_dataset(dataset_id: str, kept: gpd.GeoDataFrame, quarantined: pd.DataFrame, q: Quality,
                  raw_count: int, extra_columns: list[str] | None = None,
                  drop_columns: tuple[str, ...] = (), build_root: Path | None = None,
                  release_root: Path | None = None) -> DatasetResult:
    """Write curated GeoParquet, quarantine, quality report and features table.
    `build_root` / `release_root` override build_dir() / release_dir() (the v2 datasets
    write to their own folders so the v1 build never sees them, see pipeline/v2)."""
    bdir, rdir = build_root or build_dir(), release_root or release_dir()
    for d in (bdir / "curated", bdir / "quarantine", rdir / "quality", rdir / "tables"):
        d.mkdir(parents=True, exist_ok=True)
    extra_columns = extra_columns or []

    kept = kept.reset_index(drop=True)
    kept = merge_attr(kept, "_shared_geometry_with", "shared_geometry_with")
    kept = merge_attr(kept, "_possible_duplicate_of", "possible_duplicate_of")
    kept = kept.drop(columns=[c for c in ("site_key",) if c in kept.columns])
    kept["iso3"] = kept["iso3"].map(lambda v: [str(x) for x in v] if isinstance(v, (list, np.ndarray)) else [])
    cols = [c for c in CURATED_COLUMNS[:-1] if c not in drop_columns] + extra_columns + ["geometry"]
    kept = gpd.GeoDataFrame(kept[cols], geometry="geometry", crs="EPSG:4326")
    curated_path = bdir / "curated" / f"{dataset_id}.parquet"
    kept.to_parquet(curated_path, compression="zstd", write_covering_bbox=True, schema_version="1.1.0")

    q_path = bdir / "quarantine" / f"{dataset_id}.parquet"
    if len(quarantined):
        qd = quarantined.reset_index(drop=True)
        qd = _to_writeable(qd)
        qd["geometry_wkb"] = [None if g is None else shapely.to_wkb(g) for g in qd["geometry"]]
        qd = pd.DataFrame(qd.drop(columns="geometry"))
        qd.to_parquet(q_path, compression="zstd")
    elif q_path.exists():
        q_path.unlink()

    report = q.report(dataset_id, checked=raw_count)
    report["raw_count"] = int(raw_count)
    report["kept_count"] = int(len(kept))
    report["quarantined_count"] = int(len(quarantined))
    # v2 (build_root given): a path relative to the build cache, so no laptop path is released.
    q_name = str(q_path.relative_to(bdir.parent)) if build_root is not None else str(q_path)
    report["quarantine_file"] = q_name.replace("\\", "/") if len(quarantined) else None
    qual_path = rdir / "quality" / f"{dataset_id}.json"
    qual_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    feats = pd.DataFrame(kept.drop(columns="geometry"))
    feats["bbox"] = [bbox_antimeridian(g) for g in kept.geometry.values]
    if "area_km2" not in feats.columns:
        feats["area_km2"] = np.array([geodesic_area_km2(g) if k != "point" else np.nan
                                      for g, k in zip(kept.geometry.values, kept["geometry_kind"])],
                                     dtype="float64")
    cols = [c for c in FEATURE_TABLE_COLUMNS if c not in drop_columns] + extra_columns
    feats = feats[cols + (["area_km2"] if "area_km2" not in cols else [])]
    feat_path = rdir / "tables" / f"features_{dataset_id}.parquet"
    feats.to_parquet(feat_path, compression="zstd", index=False)

    return DatasetResult(
        dataset_id=dataset_id,
        raw_count=int(raw_count),
        kept_count=int(len(kept)),
        quarantined_count=int(len(quarantined)),
        quality={c: {k: report["categories"][c][k] for k in ("count", "fixed", "flagged", "quarantined")}
                 for c in QUALITY_CATEGORIES},
        layer_counts=({str(k): int(v) for k, v in kept["layer_id"].value_counts(dropna=False).items()}
                      if "layer_id" in kept else {}),
        geometry_kinds={str(k): int(v) for k, v in kept["geometry_kind"].value_counts().items()},
        paths={"curated": str(curated_path), "quality": str(qual_path), "features": str(feat_path),
               "quarantine": str(q_path) if len(quarantined) else None},
    )


def empty_frame() -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame({c: [] for c in CURATED_COLUMNS[:-1]}, geometry=[], crs="EPSG:4326")

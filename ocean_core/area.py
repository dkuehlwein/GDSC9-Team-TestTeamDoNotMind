"""Draw-area analysis on the 0.1 degree sea grid (plan.md "Draw-area analysis (v2)", ADR 0014).

`analyze_area(geojson, include_territories=True, release=None)`: stats for a drawn or uploaded
polygon, the same indicators as a place, labelled approximate (cells of about 11 km).

How: the polygon is validated (size and vertex limits as uploads), split at the antimeridian and
cut into the 0.1 degree cells it touches (ix = floor((lon + 180) / 0.1), iy = floor((lat + 90) /
0.1), as GFW and pipeline/v2/build/grid.py). Cells fully inside get weight 1 without any geometry
(scanline over the cell centres); only cells the boundary crosses are intersected exactly (in 10
and 1 degree tiles, so a basin-sized polygon stays fast). weight = overlap / cell area (cells are
lon/lat rectangles). Each cell's rows in the release tables are scaled by its weight: a cell's sea,
fishing, sites and v2 layers are assumed spread evenly over the cell.

Tables (release/v2/tables/, written by pipeline/v2/build/grid.py area_tables):
  grid_cells.parquet     ix, iy, combo_id, unit_id, area_km2 (cell x face sea area)
  site_cells.parquet     ix, iy, feature_id, area_km2 (cell x important site)
  grid_values.parquet    ix, iy, sea_km2, fishing_hours, shipping_per_year, port_km, coral_km2, meow_id, ppow_id
  grid_cells_v2.parquet  ix, iy, v2_combo_id, area_km2 (ISA, APEI, seamount layers)
  grid_points.parquet    dataset_id, feature_id, name, lon, lat (vents, seamounts: exact point-in-polygon)
All are sorted by (iy, ix); only the row groups of the polygon's latitude band are read, one at a
time, so nothing big stays in memory (the server limit is 512 MB). Without grid_cells (before the
laptop build) the answer is status "not_available_yet" with only the polygon's area.

The shortlist what-if (`shortlist_what_if`) reads release/v2/tables/site_pieces.parquet and
site_piece_index.parquet (pipeline/v2/build/site_pieces.py) instead: exact, per request, a few
small row groups; without them it falls back to site_cells on the grid (approximate).

Server-side: shapely, numpy and pyarrow only (no geopandas, no pyproj).
"""
from __future__ import annotations

import json
import math
import threading
from collections import defaultdict
from pathlib import Path

import numpy as np
import pyarrow.parquet as pq
import shapely
from shapely.geometry import Polygon, shape

from . import indicators as IND
from .errors import InvalidParameter
from .places import KIND_ORDER, place_units, resolve_scope
from .release import Release, get_release, release_dir
from .uploads import MAX_BYTES, MAX_FEATURES, UploadTooLarge

# Same grid and cell-area formula as pipeline/v2/build/grid.py (CELL, NX, NY, R_KM, cell_km2).
CELL = 0.1
NX, NY = 3600, 1800
R_KM = 6371.0088
KM_PER_DEG = R_KM * math.pi / 180

METHOD = "0.1° sea grid"
MAX_VERTICES = 100_000
SMALL_AREA_CELLS = 5      # under ~5 cells of polygon area: "small area, grid approximate"
LAND_WARN_SHARE = 0.01    # report land left out above 1% of the polygon
MAX_SITES = 200
MAX_PLACES_WHAT_IF = 50
PLACE_KINDS = ("country", "territory", "eez", "highseas", "iho")

WARNINGS = {
    "grid_approximate": "Computed on the 0.1° sea grid (cells of about 11 km): figures are approximate.",
    "small_area": "Small area: it covers fewer than about {n} grid cells, so the grid figures are rough.",
    "land_left_out": "{pct}% of the drawn area is land (or outside our sea units) and is left out of the sea figures.",
    "no_sea": "The drawn area contains no sea in this release, so no percentages can be computed.",
    "crosses_antimeridian": "The area crosses the 180° meridian; it was split there and both parts are counted.",
}


def cell_km2(iy) -> np.ndarray:
    lat = (np.asarray(iy, float) + 0.5) * CELL - 90
    return (CELL * KM_PER_DEG) ** 2 * np.cos(np.radians(lat))


def _warn(code: str, **kw) -> dict:
    return {"code": code, "message": WARNINGS[code].format(**kw)}


# -- geometry ----------------------------------------------------------------------------
def _polygonal(g):
    """MultiPolygon of the polygonal parts of g, or None."""
    if g is None or g.is_empty:
        return None
    parts = [p for p in shapely.get_parts(g) if p.geom_type in ("Polygon", "MultiPolygon")]
    parts = [q for p in parts for q in shapely.get_parts(p)]
    parts = [p for p in parts if not p.is_empty and p.area > 0]
    return shapely.MultiPolygon(parts) if parts else None


def _input_polygons(geojson) -> list:
    if isinstance(geojson, (bytes, str)):
        if len(geojson) > MAX_BYTES:
            raise UploadTooLarge(f"GeoJSON is {len(geojson):,} bytes; the limit is {MAX_BYTES:,} bytes (5 MB).",
                                 hint="Simplify the polygon.")
        try:
            geojson = json.loads(geojson)
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise InvalidParameter("Could not parse the GeoJSON", hint="Send a GeoJSON Polygon, MultiPolygon, "
                                   "Feature or FeatureCollection.", code="invalid_geojson")
    if not isinstance(geojson, dict):
        raise InvalidParameter("geojson must be a GeoJSON object", hint="Send a Polygon, MultiPolygon, Feature or "
                               "FeatureCollection (EPSG:4326 lon/lat).", code="invalid_geojson")
    t = geojson.get("type")
    if t == "FeatureCollection":
        feats = geojson.get("features")
        if not isinstance(feats, list):
            raise InvalidParameter("FeatureCollection without a features array", code="invalid_geojson")
        if len(feats) > MAX_FEATURES:
            raise UploadTooLarge(f"{len(feats):,} features; the limit is {MAX_FEATURES:,}.",
                                 hint="Dissolve the features first.", code="too_many_features")
        geoms = [f.get("geometry") for f in feats if isinstance(f, dict)]
    elif t == "Feature":
        geoms = [geojson.get("geometry")]
    else:
        geoms = [geojson]
    out = []
    while geoms:
        g = geoms.pop()
        if not g:
            continue
        if not isinstance(g, dict):
            raise InvalidParameter("Unreadable geometry", code="invalid_geometry")
        gt = g.get("type")
        if gt == "GeometryCollection":
            geoms.extend(g.get("geometries") or [])
            continue
        if gt not in ("Polygon", "MultiPolygon"):
            raise InvalidParameter(f"Only polygons can be analysed, not {gt}",
                                   hint="Draw or upload a Polygon or MultiPolygon.", code="not_a_polygon")
        try:
            geom = shape(g)
        except Exception as e:  # noqa: BLE001
            raise InvalidParameter(f"Unreadable polygon: {str(e)[:80]}", code="invalid_geometry")
        out.extend(p for p in shapely.get_parts(geom) if not p.is_empty)
    if not out:
        raise InvalidParameter("No polygon in the GeoJSON", hint="Draw or upload a polygon.", code="empty_geometry")
    n = int(sum(shapely.get_num_coordinates(p) for p in out))
    if n > MAX_VERTICES:
        raise UploadTooLarge(f"{n:,} vertices; the limit is {MAX_VERTICES:,}.", hint="Simplify the polygon.",
                             code="too_many_vertices")
    return out


def _unwrap(c: np.ndarray) -> np.ndarray:
    """Longitudes made continuous: a step over 180 degrees is read as crossing the antimeridian."""
    c = np.array(c[:, :2], dtype="float64")
    d = np.diff(c[:, 0])
    if len(d) and np.abs(d).max() > 180:
        d = d - 360 * np.round(d / 360)
        c[1:, 0] = c[0, 0] + np.cumsum(d)
    return c


def normalise(polys) -> tuple[object, bool]:
    """Valid MultiPolygon within -180..180 (split at the antimeridian) and whether it crossed it."""
    pieces, windows = [], set()
    for p in polys:
        ext = _unwrap(np.asarray(p.exterior.coords))
        if np.any(np.abs(ext[:, 1]) > 90) or np.any(np.abs(ext[:, 0]) > 540):
            raise InvalidParameter("Coordinates out of range", hint="Use lon/lat in EPSG:4326 (lat -90..90).",
                                   code="coordinates_out_of_range")
        holes = []
        for r in p.interiors:
            h = _unwrap(np.asarray(r.coords))
            h[:, 0] += 360 * round((ext[:, 0].mean() - h[:, 0].mean()) / 360)
            holes.append(h)
        q = _polygonal(shapely.make_valid(Polygon(ext, holes)))
        if q is None:
            continue
        x0, _, x1, _ = q.bounds
        if x1 - x0 > 360:
            raise InvalidParameter("The polygon wraps around the whole globe", code="invalid_geometry")
        for k in range(math.floor((x0 + 180) / 360), math.floor((x1 + 180) / 360) + 1):
            part = _polygonal(shapely.intersection(q, shapely.box(360 * k - 180, -90, 360 * k + 180, 90)))
            if part is None:
                continue
            windows.add(k)
            if k:
                part = shapely.transform(part, lambda c, k=k: c - np.array([360.0 * k, 0.0]))
            pieces.append(part)
    g = _polygonal(shapely.union_all(pieces)) if pieces else None
    if g is None:
        raise InvalidParameter("The polygon has no area", hint="Draw at least three distinct points.",
                               code="empty_geometry")
    x0, _, x1, _ = g.bounds
    crossed = len(windows) > 1 or (x0 <= -180 + 1e-9 and x1 >= 180 - 1e-9)
    return g, crossed


def _rings(g) -> list:
    out = []
    for p in shapely.get_parts(g):
        out.append(p.exterior)
        out.extend(p.interiors)
    return out


def cut_cells(g) -> tuple[np.ndarray, np.ndarray]:
    """(cell keys iy * NX + ix, sorted; weight = overlap / cell area in 0..1) for a MultiPolygon in -180..180."""
    rings = _rings(g)
    # 1) interior: cells whose centre is inside (even-odd scanline over the cell-centre rows)
    segs = []
    for r in rings:
        c = np.asarray(r.coords)[:, :2]
        segs.append(np.column_stack([c[:-1], c[1:]]))
    s = np.concatenate(segs)
    s = s[s[:, 1] != s[:, 3]]
    x1, y1, x2, y2 = s.T
    lo = np.clip(np.ceil((np.minimum(y1, y2) + 90) * 10 - 0.5), 0, NY).astype("int64")
    hi = np.clip(np.ceil((np.maximum(y1, y2) + 90) * 10 - 0.5), 0, NY).astype("int64")
    n = np.maximum(hi - lo, 0)
    e = np.repeat(np.arange(len(s)), n)
    iy = lo[e] + (np.arange(int(n.sum())) - np.repeat(np.cumsum(n) - n, n))
    yc = (iy + 0.5) * CELL - 90
    x = x1[e] + (yc - y1[e]) * (x2[e] - x1[e]) / (y2[e] - y1[e])
    o = np.lexsort((x, iy))
    iy, x = iy[o], x[o]
    if len(iy) % 2:  # cannot happen for closed rings; stay safe
        iy, x = iy[:-1], x[:-1]
    ya, xa, xb = iy[0::2], x[0::2], x[1::2]
    a = np.clip(np.ceil((xa + 180) * 10 - 0.5), 0, NX).astype("int64")
    b = np.clip(np.ceil((xb + 180) * 10 - 0.5), 0, NX).astype("int64")
    cnt = np.maximum(b - a, 0)
    start = np.repeat(ya * NX + a, cnt)
    inner = start + (np.arange(int(cnt.sum())) - np.repeat(np.cumsum(cnt) - cnt, cnt))

    # 2) boundary: every cell the (densified) rings pass through, intersected exactly
    seg = shapely.segmentize(np.array(rings, dtype=object), CELL / 2)
    xy, idx = shapely.get_coordinates(seg, return_index=True)
    cx = np.clip(np.floor((xy[:, 0] + 180) * 10), 0, NX - 1).astype("int64")
    cy = np.clip(np.floor((xy[:, 1] + 90) * 10), 0, NY - 1).astype("int64")
    same = idx[1:] == idx[:-1]
    bkeys = np.unique(np.concatenate([cy * NX + cx, cy[1:][same] * NX + cx[:-1][same],
                                      cy[:-1][same] * NX + cx[1:][same]]))
    bx, by = bkeys % NX, bkeys // NX
    wb = np.zeros(len(bkeys))
    t10 = (by // 100) * 36 + bx // 100
    for t in np.unique(t10):
        sel = np.nonzero(t10 == t)[0]
        tx, ty = int(t % 36), int(t // 36)
        sub = _polygonal(shapely.intersection(g, shapely.box(tx * 10 - 180, ty * 10 - 90, tx * 10 - 170, ty * 10 - 80)))
        if sub is None:
            continue
        sx, sy = bx[sel], by[sel]
        t1 = (sy // 10) * NX + sx // 10
        for u in np.unique(t1):
            s2 = t1 == u
            ux, uy = int(u % NX), int(u // NX)
            sub1 = _polygonal(shapely.intersection(sub, shapely.box(ux - 180, uy - 90, ux - 179, uy - 89)))
            if sub1 is None:
                continue
            boxes = shapely.box(sx[s2] * CELL - 180, sy[s2] * CELL - 90, (sx[s2] + 1) * CELL - 180,
                                (sy[s2] + 1) * CELL - 90)
            wb[sel[s2]] = shapely.area(shapely.intersection(sub1, boxes)) / (CELL * CELL)
    pos = np.minimum(np.searchsorted(bkeys, inner), len(bkeys) - 1)
    only_inner = inner[bkeys[pos] != inner]
    keys = np.concatenate([bkeys, only_inner])
    w = np.concatenate([wb, np.ones(len(only_inner))])
    keep = w > 1e-12
    keys, w = keys[keep], np.minimum(w[keep], 1.0)
    o = np.argsort(keys)
    return keys[o], w[o]


# -- tables ------------------------------------------------------------------------------
class _Table:
    """A parquet table sorted by (iy, ix): reads only the row groups of a latitude band."""

    def __init__(self, path: Path, dictionary: list[str] | None = None):
        self.path, self.dictionary = path, dictionary
        pf = pq.ParquetFile(path)
        self.names = pf.schema_arrow.names
        j = self.names.index("iy")
        self.groups = []
        for i in range(pf.metadata.num_row_groups):
            st = pf.metadata.row_group(i).column(j).statistics
            if st is not None and st.has_min_max:
                self.groups.append((i, int(st.min), int(st.max)))
            else:
                self.groups.append((i, -1, NY + 1))

    def batches(self, iy0: int, iy1: int, columns: list[str]):
        cols = [c for c in dict.fromkeys(["ix", "iy", *columns]) if c in self.names]
        pf = pq.ParquetFile(self.path, read_dictionary=self.dictionary)
        for i, mn, mx in self.groups:
            if mx < iy0 or mn > iy1:
                continue
            yield from pf.read_row_group(i, columns=cols).to_batches()

    def matched(self, keys: np.ndarray, w: np.ndarray, columns: list[str]):
        """(batch, row mask, weight, index into keys) for the rows in the polygon's cells."""
        if not len(keys):
            return
        iy0, iy1 = int(keys[0] // NX), int(keys[-1] // NX)
        for bt in self.batches(iy0, iy1, columns):
            k = bt.column("iy").to_numpy().astype("int64") * NX + bt.column("ix").to_numpy()
            pos = np.minimum(np.searchsorted(keys, k), len(keys) - 1)
            ok = keys[pos] == k
            if ok.any():
                yield bt, ok, w[pos[ok]], pos[ok]


def _col(bt, name: str, ok) -> np.ndarray | None:
    if name not in bt.schema.names:
        return None
    return bt.column(name).to_numpy(zero_copy_only=False)[ok].astype("float64")


class _Tables:
    def __init__(self, tdir: Path, rel: Release):
        self.tdir = tdir
        meta = json.loads((tdir / "grid_meta.json").read_text(encoding="utf-8")) if (tdir / "grid_meta.json").exists() else {}
        self.meta = meta
        self.built = (meta.get("area_tables") or {}).get("values_built") or {}
        self.cells = _Table(tdir / "grid_cells.parquet")
        p = lambda n: tdir / n if (tdir / n).exists() else None  # noqa: E731
        self.values = _Table(p("grid_values.parquet")) if p("grid_values.parquet") else None
        self.sites = _Table(p("site_cells.parquet"), ["feature_id"]) if p("site_cells.parquet") else None
        self.v2 = _Table(p("grid_cells_v2.parquet")) if p("grid_cells_v2.parquet") else None
        self.v2_layers: dict[int, list[str]] = {}
        if self.v2 is not None and p("combos_v2.parquet"):
            c = pq.read_table(p("combos_v2.parquet")).to_pydict()
            self.v2_layers = {int(i): list(l or []) for i, l in zip(c["v2_combo_id"], c["layers"])}
        self.points = None
        if p("grid_points.parquet"):
            t = pq.read_table(p("grid_points.parquet")).to_pydict()
            self.points = {k: np.asarray(v) for k, v in t.items()}
        self.bioregions: dict[int, dict] = {}
        if p("bioregions.parquet"):
            b = pq.read_table(p("bioregions.parquet"), columns=["bioregion_id", "name", "type"]).to_pydict()
            self.bioregions = {int(i): {"name": n, "type": t} for i, n, t in zip(b["bioregion_id"], b["name"], b["type"])}
        self.site_by_id = {str(s.get("feature_id")): s for s in rel.sites}
        self.unit_places: dict[int, list[str]] = defaultdict(list)
        for pid, pl in rel.places.items():
            if pl.kind in PLACE_KINDS:
                for u in pl.unit_ids:
                    self.unit_places[u].append(pid)


_lock = threading.Lock()
_TABLES: dict = {}
_RELEASES: dict[str, Release] = {}
_PIECES: dict = {}


def _root_of(release) -> Path:
    if isinstance(release, Release):
        return release.root
    return Path(release) if release is not None else release_dir()


def _load_release(release) -> Release:
    if isinstance(release, Release):
        return release
    if release is None:
        return get_release()
    key = str(Path(release).resolve())
    with _lock:
        if key not in _RELEASES:
            _RELEASES[key] = Release(Path(release))
        return _RELEASES[key]


def _tables(tdir: Path, rel: Release) -> _Tables:
    key = (str(tdir), id(rel), (tdir / "grid_cells.parquet").stat().st_mtime_ns)
    with _lock:
        t = _TABLES.get(key)
        if t is None:
            _TABLES.clear()
            t = _TABLES[key] = _Tables(tdir, rel)
        return t


def reset() -> None:
    """Drop cached tables and releases (tests)."""
    with _lock:
        _TABLES.clear()
        _RELEASES.clear()
        _PIECES.clear()


# -- analysis ----------------------------------------------------------------------------
def _r(v, nd=3):
    return None if v is None else round(float(v), nd)


def _na(name: str, caveat: str | None = None) -> dict:
    return {"indicator": name, "value": None, "status": "not_available_yet", "method": METHOD,
            "caveats": [caveat] if caveat else []}


INDICATOR_NAMES = ("pct_protected", "pct_highly_protected", "pct_oecm", "pct_proposed", "pct_important",
                   "pct_important_protected", "fishing_hours_per_year", "fishing_level")


def analyze_area(geojson, include_territories: bool = True, release=None) -> dict:
    """Stats for a drawn or uploaded polygon on the 0.1 degree sea grid (docs/wiki/v2-app.md).

    `release`: a Release, a release directory, or None for the server's release (RELEASE_DIR)."""
    g, crossed = normalise(_input_polygons(geojson))
    keys, w = cut_cells(g)
    area = float(np.sum(w * cell_km2(keys // NX)))
    warnings = [_warn("grid_approximate")]
    if crossed:
        warnings.append(_warn("crosses_antimeridian"))
    out = {"status": "ok", "approximate": True, "method": METHOD, "include_territories": include_territories,
           "area_km2": _r(area), "bbox": [round(v, 6) for v in g.bounds], "cells_touched": int(len(keys))}
    tdir = _root_of(release) / "v2" / "tables"
    if not (tdir / "grid_cells.parquet").exists():
        out.update(status="not_available_yet", release=None, sea_km2=None, land_km2=None, cells=None, places=[],
                   indicators={n: _na(n) for n in INDICATOR_NAMES}, sites=[], sites_total=None, context=None,
                   what_if=None, warnings=warnings,
                   message="Area statistics arrive with the next data release (the 0.1° sea grid is not built "
                           "yet). Only the drawn area is shown.")
        return out
    rel = _load_release(release)
    T = _tables(tdir, rel)
    out["release"] = rel.release_id

    # faces in the polygon: (unit, combo) -> km2
    U, Cc, A = [], [], []
    hit = np.zeros(len(keys), dtype=bool)
    for bt, ok, ww, pi in T.cells.matched(keys, w, ["unit_id", "combo_id", "area_km2"]):
        U.append(bt.column("unit_id").to_numpy()[ok].astype("int64"))
        Cc.append(bt.column("combo_id").to_numpy()[ok].astype("int64"))
        A.append(bt.column("area_km2").to_numpy()[ok].astype("float64") * ww)
        hit[pi] = True
    rows: dict[tuple[int, int], float] = {}
    n_sea_cells = 0
    if U:
        uc = np.concatenate(U) * 1_000_000 + np.concatenate(Cc)
        uq, inv = np.unique(uc, return_inverse=True)
        sums = np.bincount(inv, np.concatenate(A))
        rows = {(int(q // 1_000_000), int(q % 1_000_000)): float(a) for q, a in zip(uq, sums) if a > 0}
        n_sea_cells = int(hit.sum())
    total = sum(rows.values())
    unit_km2: dict[int, float] = defaultdict(float)
    for (u, _), a in rows.items():
        unit_km2[u] += a
    land = max(area - total, 0.0)
    out.update(sea_km2=_r(total), land_km2=_r(land), cells=n_sea_cells)
    if total <= 0:
        out["status"] = "not_assessed"
        warnings.append(_warn("no_sea"))
    elif area > 0 and land / area > LAND_WARN_SHARE:
        warnings.append(_warn("land_left_out", pct=round(100 * land / area, 1)))
    if 0 < area < SMALL_AREA_CELLS * float(cell_km2(np.array([keys[0] // NX]))[0]):
        warnings.append(_warn("small_area", n=SMALL_AREA_CELLS))

    ls = IND._layer_sets(rel, None)
    P, H, I = rel.mask_of(ls["protected"]), rel.mask_of(ls["highly"]), rel.mask_of(ls["important"])
    mask = {k: rel.combo_mask.get(k[1], 0) for k in rows}
    scope = {"type": "drawn_area", "include_territories": include_territories, "area_km2": _r(total),
             "cells": n_sea_cells, "unit_count": len(unit_km2), "layers": ls}
    joint = any(len(rel.units[u].sovereigns) > 1 for u in unit_km2 if u in rel.units)
    base_cav = ["overlaps_counted_once"] + (["joint_zones_included"] if joint else [])
    if "wdpa.mpa.proposed" not in ls["protected"]:
        base_cav.append("proposed_excluded")

    def res(name, num, den, layers, cav, coverage=1.0, status="ok"):
        if den is None or den <= 0:
            r = IND._result(rel, name, None, None, None, 0.0, "not_assessed", scope, layers, ["empty_scope"])
        else:
            r = IND._result(rel, name, num / den, num, den, coverage, status, scope, layers, cav)
        r["method"] = METHOD
        return r

    def area_where(f) -> float:
        return sum(a for k, a in rows.items() if f(mask[k], k))

    ind: dict[str, dict] = {}
    ind["pct_protected"] = res("pct_protected", area_where(lambda m, k: m & P), total, ls["protected"], base_cav)
    # One implementation with the place indicators (ocean_core.indicators.strict_result).
    r = IND.strict_result(rel, ((mask[k], a) for k, a in rows.items()), total, P, H, scope, ls["highly"], [],
                          list(unit_km2))
    r["method"] = METHOD
    ind["pct_highly_protected"] = r
    for name, lid in (("pct_oecm", "wdpa.oecm"), ("pct_proposed", "wdpa.mpa.proposed")):
        if lid in rel.layers:
            M = rel.mask_of([lid])
            ind[name] = res(name, area_where(lambda m, k, M=M: m & M), total, [lid], base_cav)
        else:
            ind[name] = _na(name)
    imp = area_where(lambda m, k: m & I)
    ind["pct_important"] = res("pct_important", imp, total, ls["important"], base_cav)
    if total > 0 and imp <= 0:
        r = IND._result(rel, "pct_important_protected", None, None, 0.0, 1.0, "not_assessed", scope,
                        ls["important"] + ls["protected"], ["no_important_areas_in_scope"])
        r["method"] = METHOD
        ind["pct_important_protected"] = r
    else:
        ind["pct_important_protected"] = res("pct_important_protected", area_where(lambda m, k: (m & I) and (m & P)),
                                             imp, ls["important"] + ls["protected"], base_cav)

    # per-cell values: fishing, shipping, port distance, coral, bioregions
    v = _values(T, keys, w)
    ind.update(_fishing(rel, T, v, total))
    out["indicators"] = ind

    # important sites
    sites, gap_touched = _sites(T, keys, w)
    out["sites"], out["sites_total"] = sites[:MAX_SITES], len(sites)

    # places touched
    places = []
    cand = {pid for u in unit_km2 for pid in T.unit_places.get(u, ())}
    for pid in cand:
        p = rel.places[pid]
        km2 = sum(unit_km2.get(u, 0.0) for u in place_units(rel, p, include_territories))
        if km2 > 0:
            places.append({"place_id": pid, "kind": p.kind, "name": p.name, "km2": _r(km2),
                           "share_of_area": _r(km2 / total, 6) if total > 0 else None})
    places.sort(key=lambda r: (KIND_ORDER.get(r["kind"], 0.5 if r["kind"] == "territory" else 9), -r["km2"]))
    out["places"] = places

    out["what_if"] = _what_if(rel, rows, mask, P, I, places, include_territories, total, gap_touched)
    out["context"] = _context(T, keys, w, g, v, total)
    out["warnings"] = warnings
    return out


def _values(T: _Tables, keys, w) -> dict:
    v = {"sea": 0.0, "fish": 0.0, "ship": 0.0, "coral": 0.0, "port_num": 0.0, "port_den": 0.0,
         "port_min": None, "port_max": None, "bio": defaultdict(float)}
    if T.values is None:
        return v
    cols = ["sea_km2", "fishing_hours", "shipping_per_year", "port_km", "coral_km2", "meow_id", "ppow_id"]
    for bt, ok, ww, _ in T.values.matched(keys, w, cols):
        sea = _col(bt, "sea_km2", ok)
        v["sea"] += float(np.sum(ww * sea))
        for key, c in (("fish", "fishing_hours"), ("ship", "shipping_per_year"), ("coral", "coral_km2")):
            x = _col(bt, c, ok)
            if x is not None:
                v[key] += float(np.nansum(ww * x))
        pk = _col(bt, "port_km", ok)
        if pk is not None:
            good = ~np.isnan(pk)
            if good.any():
                v["port_num"] += float(np.sum(ww[good] * sea[good] * pk[good]))
                v["port_den"] += float(np.sum(ww[good] * sea[good]))
                lo, hi = float(pk[good].min()), float(pk[good].max())
                v["port_min"] = lo if v["port_min"] is None else min(v["port_min"], lo)
                v["port_max"] = hi if v["port_max"] is None else max(v["port_max"], hi)
        for c in ("meow_id", "ppow_id"):
            b = _col(bt, c, ok)
            if b is None:
                continue
            good = ~np.isnan(b)
            if good.any():
                sums = np.bincount(b[good].astype("int64"), ww[good] * sea[good])
                for bid in np.nonzero(sums)[0]:
                    v["bio"][int(bid)] += float(sums[bid])
    return v


def _fishing(rel: Release, T: _Tables, v: dict, total: float) -> dict:
    if not T.built.get("fishing_hours"):
        return {"fishing_hours_per_year": _na("fishing_hours_per_year", "pressure_not_available_yet"),
                "fishing_level": _na("fishing_level", "pressure_not_available_yet")}
    if total <= 0 or v["sea"] <= 0:
        r = {"value": None, "status": "not_assessed", "method": METHOD, "caveats": ["empty_scope"]}
        return {"fishing_hours_per_year": {"indicator": "fishing_hours_per_year", **r},
                "fishing_level": {"indicator": "fishing_level", **r}}
    gfw = rel.datasets_by_id.get("gfw") or {}
    ds = [f"gfw-{gfw['version']}" if gfw.get("version") else "gfw"]
    meta = rel.pressure_meta or {}
    inten = v["fish"] / v["sea"]
    cav = ["gfw_ais_coverage"] + (["gfw_no_fishing_recorded"] if v["fish"] <= 0 else [])
    level = IND.pressure_level_of(rel, inten)
    return {
        "fishing_hours_per_year": {"indicator": "fishing_hours_per_year", "value": round(v["fish"], 1),
                                   "unit": "hours/year", "intensity_hours_per_km2": round(inten, 6),
                                   "status": "ok", "window": meta.get("window"), "datasets": ds,
                                   "method": METHOD, "caveats": cav},
        "fishing_level": {"indicator": "fishing_level", "value": level, "intensity_hours_per_km2": round(inten, 6),
                          "status": "ok" if level else "not_available_yet",
                          "level_thresholds": meta.get("level_thresholds"), "datasets": ds, "method": METHOD,
                          "caveats": cav},
    }


def _sites(T: _Tables, keys, w) -> tuple[list[dict], int]:
    if T.sites is None:
        return [], 0
    km2: dict[str, float] = defaultdict(float)
    for bt, ok, ww, _ in T.sites.matched(keys, w, ["feature_id", "area_km2"]):
        col = bt.column("feature_id")
        a = bt.column("area_km2").to_numpy()[ok].astype("float64") * ww
        if hasattr(col, "indices"):
            idx = col.indices.to_numpy()[ok]
            uq, inv = np.unique(idx, return_inverse=True)
            sums = np.bincount(inv, a)
            names = col.dictionary.take(uq).to_pylist()
        else:
            ids = np.asarray(col.to_pylist(), dtype=object)[ok]
            uq, inv = np.unique(ids, return_inverse=True)
            sums, names = np.bincount(inv, a), list(uq)
        for n, s in zip(names, sums):
            km2[str(n)] += float(s)
    out, gaps = [], 0
    for fid, k in km2.items():
        if k <= 1e-3:
            continue
        s = T.site_by_id.get(fid) or {}
        area = s.get("area_km2")
        gap = s.get("is_gap") if s else None
        gaps += bool(gap)
        out.append({"dataset": s.get("dataset_id") or fid.split(":")[0], "id": fid, "name": s.get("name"),
                    "km2_inside": _r(k), "share_of_site_inside": _r(min(k / area, 1.0), 6) if area else None,
                    "is_gap": gap, "protected_share": _r(s.get("protected_share"), 6)})
    out.sort(key=lambda r: -r["km2_inside"])
    return out, gaps


def _what_if(rel, rows, mask, P, I, places, include_territories, total, gap_touched) -> dict | None:
    if total <= 0:
        return None
    gain = sum(a for k, a in rows.items() if not mask[k] & P)
    imp_gain = sum(a for k, a in rows.items() if (mask[k] & I) and not mask[k] & P)
    scope_places = []
    for kind in ("country", "territory", "highseas"):
        scope_places = [p for p in places if p["kind"] == kind]
        if scope_places:
            break
    scope_places = sorted(scope_places, key=lambda p: -p["km2"])[:MAX_PLACES_WHAT_IF]
    out = {"gain_km2": _r(gain), "important_km2_gained": _r(imp_gain), "gap_sites_touched": gap_touched,
           "scope_place_ids": [p["place_id"] for p in scope_places], "scope_names": [p["name"] for p in scope_places],
           "scope_pct_before": None, "scope_pct_after": None, "gain_pct_points": None,
           "note": "If the whole drawn sea area were protected (designated MPA or OECM)."}
    if not scope_places:
        return out
    ids = out["scope_place_ids"]
    r = IND.compute_indicators(rel, ids, None, include_territories, ["pct_protected"])["indicators"][0]
    if r["value"] is None or not r["denominator_km2"]:
        return out
    _, units = resolve_scope(rel, ids, include_territories)
    su = set(units)
    gain_scope = sum(a for k, a in rows.items() if k[0] in su and not mask[k] & P)
    before = r["value"]
    after = min((r["numerator_km2"] + gain_scope) / r["denominator_km2"], 1.0)
    out.update(scope_pct_before=round(before, 6), scope_pct_after=round(after, 6),
               gain_pct_points=round(100 * (after - before), 4), scope_gain_km2=_r(gain_scope))
    return out


def _context(T: _Tables, keys, w, g, v: dict, total: float) -> dict:
    na = {"status": "not_available_yet"}
    ctx: dict = {}
    # v2 layers (ISA contracts, APEIs, seamount areas)
    if T.v2 is not None:
        by: dict[str, float] = defaultdict(float)
        for bt, ok, ww, _ in T.v2.matched(keys, w, ["v2_combo_id", "area_km2"]):
            cid = bt.column("v2_combo_id").to_numpy()[ok]
            a = bt.column("area_km2").to_numpy()[ok].astype("float64") * ww
            uq, inv = np.unique(cid, return_inverse=True)
            for c, s in zip(uq, np.bincount(inv, a)):
                layers = T.v2_layers.get(int(c), [])
                if any(l.startswith("isa.") and l != "isa.apei" for l in layers):
                    by["isa"] += s
                for l in layers:
                    by[l] += s
        ctx["isa_claims_km2"] = {"value": _r(by["isa"]), "status": "ok",
                                 "by_mineral_km2": {l.split(".", 1)[1]: _r(by[l]) for l in
                                                    ("isa.nodules", "isa.sulfides", "isa.crusts") if by.get(l)}}
        ctx["apei_km2"] = {"value": _r(by["isa.apei"]), "status": "ok"}
        ctx["seamount_km2"] = {"value": _r(by["seamounts"]), "status": "ok"}
    else:
        ctx["isa_claims_km2"] = dict(na, value=None)
        ctx["apei_km2"] = dict(na, value=None)
        ctx["seamount_km2"] = dict(na, value=None)
    # points: exact point-in-polygon
    if T.points is not None:
        pts = T.points
        shapely.prepare(g)
        inside = shapely.contains_xy(g, pts["lon"], pts["lat"])
        for ds, key in (("vents", "vents"), ("seamounts", "seamounts")):
            sel = inside & (pts["dataset_id"] == ds)
            has = bool((pts["dataset_id"] == ds).any())
            if not has:
                ctx[key] = dict(na, count=None)
                continue
            ctx[key] = {"count": int(sel.sum()), "status": "ok"}
            if ds == "vents":
                ctx[key]["items"] = [{"id": f, "name": n} for f, n in
                                     zip(pts["feature_id"][sel][:50], pts["name"][sel][:50])]
    else:
        ctx["vents"] = dict(na, count=None)
        ctx["seamounts"] = dict(na, count=None)
    built = T.built
    ctx["coral_km2"] = ({"value": _r(v["coral"]), "status": "ok"} if built.get("coral_km2")
                        else dict(na, value=None))
    if built.get("meow_id") or built.get("ppow_id"):
        bios = [{"bioregion_id": b, "name": (T.bioregions.get(b) or {}).get("name"),
                 "type": (T.bioregions.get(b) or {}).get("type"), "km2": _r(a)} for b, a in v["bio"].items() if a > 0]
        ctx["bioregions"] = sorted(bios, key=lambda r: -r["km2"])
        ctx["bioregions_status"] = "ok"
    else:
        ctx["bioregions"], ctx["bioregions_status"] = [], "not_available_yet"
    if built.get("shipping_per_year"):
        ctx["shipping"] = {"positions_per_year": _r(v["ship"], 1), "status": "ok",
                           "per_km2_per_year": _r(v["ship"] / v["sea"], 6) if v["sea"] > 0 else None}
    else:
        ctx["shipping"] = dict(na, positions_per_year=None)
    if built.get("port_km"):
        ctx["port_distance_km"] = {"mean": _r(v["port_num"] / v["port_den"], 1) if v["port_den"] > 0 else None,
                                   "min": _r(v["port_min"], 1), "max": _r(v["port_max"], 1),
                                   "status": "ok" if v["port_den"] > 0 else "not_assessed"}
    else:
        ctx["port_distance_km"] = dict(na, mean=None, min=None, max=None)
    return ctx


# -- shortlist what-if -------------------------------------------------------------------
MAX_SHORTLIST = 25
TARGET_30X30 = 0.30
PIECES_METHOD = "exact site pieces"


class _Pieces:
    """site_pieces.parquet + site_piece_index.parquet (pipeline/v2/build/site_pieces.py), read lazily:
    only the row groups whose min/max can hold the wanted ids, so a 25-site request reads a few
    small groups and nothing stays in memory but the row-group statistics."""

    def __init__(self, tdir: Path):
        self.ipath, self.ppath = tdir / "site_piece_index.parquet", tdir / "site_pieces.parquet"
        self.igroups = self._stats(self.ipath, "site_id")
        self.pgroups = self._stats(self.ppath, "piece_id")

    @staticmethod
    def _stats(path: Path, col: str) -> list[tuple[int, object, object]]:
        md = pq.ParquetFile(path).metadata
        j = pq.ParquetFile(path).schema_arrow.names.index(col)
        out = []
        for i in range(md.num_row_groups):
            st = md.row_group(i).column(j).statistics
            out.append((i, st.min, st.max) if st is not None and st.has_min_max else (i, None, None))
        return out

    def site_pieces(self, ids: list[str]) -> dict[str, np.ndarray]:
        pf = pq.ParquetFile(self.ipath)
        want = set(ids)
        groups = [i for i, mn, mx in self.igroups
                  if mn is None or any(mn <= s <= mx for s in want)]
        out: dict[str, list] = {i: [] for i in ids}
        for g in groups:
            t = pf.read_row_group(g, columns=["site_id", "piece_id"])
            sid = np.asarray(t.column("site_id").to_pylist(), dtype=object)
            pid = t.column("piece_id").to_numpy()
            for s in want:
                m = sid == s
                if m.any():
                    out[s].append(pid[m])
        return {s: (np.unique(np.concatenate(v)) if v else np.zeros(0, "int32")) for s, v in out.items()}

    def rows(self, piece_ids: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """(unit_id, protected, area_km2) aligned with the sorted unique piece_ids."""
        n = len(piece_ids)
        U, P, A = np.zeros(n, "int64"), np.zeros(n, bool), np.zeros(n)
        if not n:
            return U, P, A
        pf = pq.ParquetFile(self.ppath)
        for g, mn, mx in self.pgroups:
            lo = 0 if mn is None else np.searchsorted(piece_ids, mn, "left")
            hi = n if mx is None else np.searchsorted(piece_ids, mx, "right")
            if hi <= lo:
                continue
            t = pf.read_row_group(g, columns=["piece_id", "unit_id", "protected", "area_km2"])
            p = t.column("piece_id").to_numpy()
            pos = np.searchsorted(p, piece_ids[lo:hi])
            pos = np.minimum(pos, len(p) - 1)
            ok = p[pos] == piece_ids[lo:hi]
            dst = np.arange(lo, hi)[ok]
            U[dst] = t.column("unit_id").to_numpy()[pos[ok]]
            P[dst] = t.column("protected").to_numpy(zero_copy_only=False)[pos[ok]]
            A[dst] = t.column("area_km2").to_numpy()[pos[ok]]
        return U, P, A


def _pieces(tdir: Path) -> _Pieces | None:
    p, i = tdir / "site_pieces.parquet", tdir / "site_piece_index.parquet"
    if not p.exists() or not i.exists():
        return None
    key = (str(tdir), p.stat().st_mtime_ns, i.stat().st_mtime_ns)
    with _lock:
        t = _PIECES.get(key)
        if t is None:
            _PIECES.clear()
            t = _PIECES[key] = _Pieces(tdir)
        return t


def site_places(rel: Release, U: np.ndarray, A: np.ndarray, UNP: np.ndarray, include_territories: bool,
                cache: dict | None = None) -> tuple[list[dict], list[str], float]:
    """The countries, territories and high seas one site lies in, from the units of its pieces (or
    grid rows): (places, iso3, km2 in disputed waters no country counts).

    A place is listed when it counts some of the site's sea under the same unit -> place rule as
    every figure (places.place_units: disputed waters left out by default, ADR 0016; a territory's
    waters count toward its sovereign only with include_territories). Each place carries the
    site's sea_km2 and gain_km2 (the unprotected part) inside it; the dominant place comes first.
    The third value is the unprotected km2 in disputed waters that none of those countries counts."""
    cache = {} if cache is None else cache
    if not len(U):
        return [], [], 0.0
    us, inv = np.unique(U, return_inverse=True)
    sea_u = np.bincount(inv, A, minlength=len(us))
    gain_u = np.bincount(inv, A * UNP, minlength=len(us))
    cand: set[str] = set()
    iso: set[str] = set()
    for u, s in zip(us, sea_u):
        un = rel.units.get(int(u))
        if un is None or s <= 0:
            continue
        if un.is_high_seas:
            cand.add("highseas:all")
            continue
        for c in [*(un.sovereigns or []), *(un.territories or [])]:
            cand.add(f"country:{c}")
        iso.update(un.sovereigns or [])
    rows, counted = [], set()
    for pid in sorted(cand):
        p = rel.places.get(pid)
        if p is None:
            continue
        k = (pid, include_territories)
        if k not in cache:
            cache[k] = np.asarray(sorted(place_units(rel, p, include_territories)), dtype="int64")
        m = np.isin(us, cache[k])
        if not m.any() or sea_u[m].sum() <= 0:
            continue
        if p.kind in ("country", "territory"):
            counted.update(int(x) for x in us[m])
        rows.append({"place_id": pid, "name": p.name, "kind": p.kind,
                     "sea_km2": _r(sea_u[m].sum()), "gain_km2": _r(gain_u[m].sum())})
    rows.sort(key=lambda r: (-(r["sea_km2"] or 0), r["place_id"] == "highseas:all", r["name"]))
    disputed = sum(float(g) for u, g in zip(us, gain_u)
                   if int(u) in rel.units and not rel.units[int(u)].is_high_seas and int(u) not in counted
                   and (rel.units[int(u)].eez_name or "").startswith("Overlapping claim"))
    return rows, sorted(iso), disputed


def shortlist_what_if(site_ids, scope_place_id: str = "world", include_territories: bool = True,
                      release=None) -> dict:
    """What if these important sites (EBSA, IMMA, KBA, ISRA ids) were designated as protected?

    Exact (release/v2/tables/site_pieces.parquet, pipeline/v2/build/site_pieces.py): the sites are
    cut into pieces by the atomic units, the protection mask (designated MPAs + OECMs) and each
    other; the gain in the scope is the area of the unprotected pieces in the scope's units that
    any shortlisted site covers, each piece once (overlapping sites are not counted twice).
    Without that table: the 0.1 degree grid (site_cells.parquet), labelled approximate.
    Each site's places (countries, territories, high seas) come from the units its pieces lie in,
    with the part of its gain inside each place."""
    from .places import split_ids
    ids = list(dict.fromkeys(split_ids(site_ids)))
    if not ids:
        raise InvalidParameter("Give at least one site id", hint="e.g. site_id=ebsa:WC_13; find ids with GET /api/gaps")
    if len(ids) > MAX_SHORTLIST:
        raise InvalidParameter(f"Too many sites ({len(ids)} > {MAX_SHORTLIST})", hint="Shorten the shortlist.")
    scope_place_id = (scope_place_id or "world").strip()
    out: dict = {"status": "ok", "approximate": True, "method": METHOD, "include_territories": include_territories,
                 "target": TARGET_30X30,
                 "note": "If every shortlisted site were designated (MPA or OECM). Designation is not the same as "
                         "full or high protection."}
    rel = _load_release(release)
    tdir = rel.root / "v2" / "tables"  # the release answering (the app's, or the one passed in)
    out["release"] = rel.release_id
    places, su = resolve_scope(rel, [scope_place_id], include_territories)
    known = {str(s.get("feature_id")): s for s in rel.sites}
    unknown = [i for i in ids if i not in known]
    if unknown:
        raise InvalidParameter(f"Unknown site id: {', '.join(unknown[:5])}",
                               hint="Site ids look like ebsa:WC_13 or imma:...; find them with GET /api/gaps",
                               code="unknown_site")
    r = IND.compute_indicators(rel, [scope_place_id], None, include_territories, ["pct_protected"])["indicators"][0]
    out["scope"] = {"place_id": places[0].place_id, "name": places[0].name, "pct_before": r["value"],
                    "pct_after": None, "gain_pct_points": None, "gain_km2": None,
                    "denominator_km2": r.get("denominator_km2"), "status": r["status"]}
    scope_units = np.asarray(su, dtype="int64")
    pieces = _pieces(tdir)
    if pieces is not None:
        per = _exact_rows(pieces, ids)
        out.update(approximate=False, method=PIECES_METHOD)
    elif (tdir / "grid_cells.parquet").exists() and (tdir / "site_cells.parquet").exists():
        per = _grid_rows(rel, tdir, ids)
    else:
        out.update(status="not_available_yet", sites=[], sea_km2=None, gain_km2=None,
                   message="The shortlist what-if arrives with the next data release (the 0.1° sea grid is not "
                           "built yet).")
        return out

    cache: dict = {}
    rows = []
    disputed_total = 0.0
    for i in ids:
        s = known[i]
        U, A, UNP = per["site"](i)
        ins = np.isin(U, scope_units)
        pl, iso, disp = site_places(rel, U, A, UNP, include_territories, cache)
        rows.append({"id": i, "dataset": s.get("dataset_id") or i.split(":")[0], "name": s.get("name"),
                     "iso3": iso, "places": pl,
                     "area_km2": _r(s.get("area_km2")),
                     "protected_share": _r(s.get("protected_share"), 6), "is_gap": s.get("is_gap"),
                     "bbox": s.get("bbox"), "sea_km2": _r(A.sum()), "gain_km2": _r((A * UNP).sum()),
                     "scope_gain_km2": _r((A * UNP * ins).sum()), "in_scope": bool((A * ins).sum() > 0)})
    U, A, UNP = per["all"]()
    ins = np.isin(U, scope_units)
    gain, sgain = float((A * UNP).sum()), float((A * UNP * ins).sum())
    # disputed waters the scope leaves out (no country counts them): named as such, not "outside"
    disp_units = np.asarray([u for u in np.unique(U) if int(u) in rel.units
                             and (rel.units[int(u)].eez_name or "").startswith("Overlapping claim")], dtype="int64")
    if len(disp_units):
        _, _, disputed_total = site_places(rel, U[~ins], A[~ins], UNP[~ins], include_territories, cache)
    out.update(sites=rows, sea_km2=_r(A.sum()), gain_km2=_r(gain))
    sc = out["scope"]
    sc["gain_km2"] = _r(sgain)
    den = sc["denominator_km2"]
    if sc["pct_before"] is not None and den:
        after = min(sc["pct_before"] + sgain / den, 1.0)
        sc.update(pct_after=round(after, 6), gain_pct_points=round(100 * (after - sc["pct_before"]), 4))
    out["warnings"] = [] if pieces is not None else [_warn("grid_approximate")]
    if disputed_total > 1e-6:
        out["warnings"].append({"code": "disputed_not_counted", "km2": _r(disputed_total),
                                "message": f"{_r(disputed_total, 1)} km² of the shortlist lies in disputed waters, "
                                           "which no country's total counts (disputed waters are left out by "
                                           "default)."})
    if sgain < gain - disputed_total - 1e-6:
        out["warnings"].append({"code": "outside_scope", "message": "Part of the shortlist lies outside "
                                f"{places[0].name}; only the part inside counts toward its total."})
    return out


def _exact_rows(pieces: _Pieces, ids: list[str]) -> dict:
    """Per site and for the whole shortlist: (unit, area, unprotected) of its pieces, each piece once."""
    by_site = pieces.site_pieces(ids)
    allp = np.unique(np.concatenate([v for v in by_site.values()])) if by_site else np.zeros(0, "int32")
    U, P, A = pieces.rows(allp)
    UNP = (~P).astype("float64")

    def site(i):
        j = np.searchsorted(allp, by_site[i])
        return U[j], A[j], UNP[j]

    return {"site": site, "all": lambda: (U, A, UNP)}


def _grid_rows(rel: Release, tdir: Path, ids: list[str]) -> dict:
    """The approximate fallback: each site's cells come from site_cells.parquet (site km2 per 0.1
    degree cell); a cell's weight is the shortlisted site area in it over the cell's sea area
    (capped at 1). Overlapping sites in a cell are capped at the cell, which does NOT remove all
    double counting, and a site is spread over its cells (docs/wiki/v2-app.md)."""
    T = _tables(tdir, rel)
    import pyarrow as pa
    import pyarrow.compute as pc
    want = pa.array(ids, pa.large_string())
    per: dict[str, list] = {i: [] for i in ids}
    bb = [T.site_by_id[i].get("bbox") for i in ids]
    lats = [v for b in bb if b is not None and len(b) == 4 for v in (b[1], b[3])]
    iy0 = int(math.floor((min(lats) + 90) / CELL)) - 1 if lats else 0
    iy1 = int(math.floor((max(lats) + 90) / CELL)) + 1 if lats else NY
    for bt in T.sites.batches(iy0, iy1, ["feature_id", "area_km2"]):
        col = bt.column("feature_id")
        if pa.types.is_dictionary(col.type):
            col = col.cast(pa.large_string())
        m = pc.is_in(col, value_set=want).to_numpy(zero_copy_only=False)
        if not m.any():
            continue
        f = np.asarray(col.filter(pa.array(m)).to_pylist(), dtype=object)
        k = bt.column("iy").to_numpy()[m].astype("int64") * NX + bt.column("ix").to_numpy()[m]
        a = bt.column("area_km2").to_numpy()[m].astype("float64")
        for fid in np.unique(f):
            s = f == fid
            per[str(fid)].append((k[s], a[s]))
    site_keys = {i: (np.concatenate([x[0] for x in v]), np.concatenate([x[1] for x in v])) if v else
                 (np.zeros(0, "int64"), np.zeros(0)) for i, v in per.items()}
    keys = np.unique(np.concatenate([k for k, _ in site_keys.values()])) if site_keys else np.zeros(0, "int64")

    ls = IND._layer_sets(rel, None)
    P = rel.mask_of(ls["protected"])
    Ks, Us, As, Unp = [], [], [], []
    for bt, ok, _, pos in T.cells.matched(keys, np.ones(len(keys)), ["unit_id", "combo_id", "area_km2"]):
        Ks.append(pos)
        Us.append(bt.column("unit_id").to_numpy()[ok].astype("int64"))
        c = bt.column("combo_id").to_numpy()[ok].astype("int64")
        As.append(bt.column("area_km2").to_numpy()[ok].astype("float64"))
        uc = np.unique(c)
        flag = np.array([not (rel.combo_mask.get(int(x), 0) & P) for x in uc], dtype=bool)
        Unp.append(flag[np.searchsorted(uc, c)])
    if Ks:
        K, U, A, UNP = (np.concatenate(x) for x in (Ks, Us, As, Unp))
    else:
        K, U, A, UNP = np.zeros(0, "int64"), np.zeros(0, "int64"), np.zeros(0), np.zeros(0, bool)
    cell_sea = np.bincount(K, A, minlength=len(keys)) if len(keys) else np.zeros(0)
    UNPf = UNP.astype("float64")

    def measure(which: list[str]):
        km = np.zeros(len(keys))
        for i in which:
            k, a = site_keys[i]
            if len(k):
                np.add.at(km, np.searchsorted(keys, k), a)
        wc = np.where(cell_sea > 0, np.minimum(km / np.maximum(cell_sea, 1e-12), 1.0), 0.0)
        wr = wc[K] * A
        m = wr > 0
        return U[m], wr[m], UNPf[m]

    return {"site": lambda i: measure([i]), "all": lambda: measure(ids)}

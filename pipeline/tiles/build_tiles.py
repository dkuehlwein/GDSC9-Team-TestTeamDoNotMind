"""Build the release vector tiles (PMTiles v3) for the WWF ocean gap map.

Contract: docs/wiki/contracts.md, section "Tiles". One file per layer under
release/tiles/<name>.pmtiles, source-layer = <name>, zoom 0-10.

Inputs
  land        Natural Earth 1:10m admin-0 countries (downloaded if missing).
  eez, units  Raw Marine Regions EEZ x IHO intersect shapefile (572 pieces).
  wdpa-mpa, wdpa-oecm, mpatlas, ebsa, imma, kba
              Curated GeoParquet files <input-dir>/<dataset_id>.parquet
              (plan.md "Curated data contract"). ebsa, imma and kba also join
              release/tables/sites.parquet for protected_share / is_gap if present.
  gfw         Fishing pressure cells from pipeline.build.pressure
              ($GDSC_BUILD_DIR/gfw/pressure_cells.parquet) and the level thresholds in
              release/tables/pressure_meta.json (ADR 0006). Source 0.1 degree cells from z3,
              zoom 0-7, overzoomed above.

Usage: see pipeline/tiles/README.md (or ./build_tiles.sh --help).
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import pyarrow.parquet as pq
import shapely

HERE = Path(__file__).resolve().parent
SOLUTION = HERE.parent.parent  # .../solution
SCRATCH = Path(os.environ["GDSC_BUILD_DIR"]) if os.environ.get("GDSC_BUILD_DIR") else SOLUTION / ".build-cache" / "gdsc-build"  # persistent, gitignored
# GDSC_RAW_DIR as in the adapters (pipeline/adapters/common.raw_dir), so a worktree outside solution/ builds too.
DATASETS = Path(os.environ["GDSC_RAW_DIR"]) if os.environ.get("GDSC_RAW_DIR") else SOLUTION.parent / "resources" / "Datasets"

NE_URL = "https://naciscdn.org/naturalearth/10m/cultural/ne_10m_admin_0_countries.zip"
NE_NAME = "ne_10m_admin_0_countries"

ALL_LAYERS = ["land", "eez", "units", "wdpa-mpa", "wdpa-oecm", "mpatlas", "ebsa", "imma", "kba", "isra", "overlap", "gfw"]
# Important-area layers get per-site gap status joined from sites.parquet.
IMPORTANT_TILE_LAYERS = ("ebsa", "imma", "kba", "isra")
CURATED_LAYERS = ["wdpa-mpa", "wdpa-oecm", "mpatlas", "ebsa", "imma", "kba", "isra"]

# Tile properties per layer (contracts.md). Order is the order in the tile.
PROPS = {
    "land": ["iso3", "name"],
    "eez": ["place_id", "country_id", "name", "sovereigns"],
    "units": ["unit_id", "iho_sea", "is_high_seas"],
    "wdpa-mpa": ["feature_id", "name", "status", "designation", "iso3", "layer_id"],
    "wdpa-oecm": ["feature_id", "name", "status", "designation", "iso3", "layer_id"],
    "mpatlas": ["feature_id", "name", "protection_level", "layer_id"],
    "ebsa": ["feature_id", "name", "protected_share", "is_gap"],
    "imma": ["feature_id", "name", "protected_share", "is_gap"],
    "kba": ["feature_id", "name", "protected_share", "is_gap"],
    "isra": ["feature_id", "name", "protected_share", "is_gap"],
}

COMMON_FLAGS = [
    "--minimum-zoom=0",
    "--maximum-zoom=10",
    "--force",
    "--read-parallel",
    "--quiet",
    "--no-progress-indicator",
]

# Per-layer tippecanoe flags.
#  * Boundary layers share borders, so simplify them together (no gaps/slivers).
#  * Protected / important area layers never drop features: tiny polygons are
#    kept (no tiny-polygon "dust" reduction), and if a tile would exceed the size
#    limit, the smallest features are COALESCED into their neighbours instead of
#    being dropped.
#  * Size is dominated by the number of distinct coastline tiles at z9-z10, not by
#    vertices, so boundary layers use 1024-unit tiles (2 units per pixel on a 512 px
#    MapLibre tile: visually lossless) instead of the default 4096. Measured on eez:
#    75 MB default -> 38 MB with these flags.
LOW_DETAIL = ["--full-detail=10", "--low-detail=10", "--simplification=4"]
#  * eez/units additionally simplify harder below z10 (10 units ~ 5 px) and keep
#    4 units at z10; shared borders are simplified once, so neighbours never gap.
#    Measured: eez 37.8 -> 34.7 MB, units 33.3 MB.
BOUNDARY_FLAGS = ["--detect-shared-borders", "--no-tiny-polygon-reduction",
                  "--coalesce-smallest-as-needed", "--full-detail=10", "--low-detail=10",
                  "--simplification=10", "--simplification-at-maximum-zoom=4"]
#  * --drop-rate=1 stops the default thinning of point sites (WDPA has ~480 points).
AREA_FLAGS = ["--no-tiny-polygon-reduction", "--coalesce-smallest-as-needed", "--drop-rate=1",
              "--simplification=4", "--maximum-tile-bytes=750000"]
LAYER_FLAGS = {
    "land": ["--detect-shared-borders", "--coalesce-smallest-as-needed", *LOW_DETAIL],
    "eez": BOUNDARY_FLAGS,
    "units": BOUNDARY_FLAGS,
    "wdpa-mpa": AREA_FLAGS,
    "wdpa-oecm": AREA_FLAGS,
    "mpatlas": AREA_FLAGS,
    "ebsa": ["--no-tiny-polygon-reduction", "--coalesce-smallest-as-needed", "--drop-rate=1"],
    "imma": ["--no-tiny-polygon-reduction", "--coalesce-smallest-as-needed", "--drop-rate=1"],
    "kba": ["--no-tiny-polygon-reduction", "--coalesce-smallest-as-needed", "--drop-rate=1"],
    "isra": ["--no-tiny-polygon-reduction", "--coalesce-smallest-as-needed", "--drop-rate=1"],
    # Faces carry per-dataset flags, so features must never be coalesced (a merged face would take
    # its neighbour's flags). Faces of one unit share borders; simplify them together.
    # Fishing cells: merged squares that must keep their own colour, so never coalesce; coarser
    # squares at z0-2 and merging touching squares keep tiles small instead (see GFW_LEVELS).
    # z7 is the last zoom with new detail (a 0.1 degree cell is ~18 px there, its corners on
    # whole tile units); MapLibre overzooms above.
    "gfw": ["--maximum-zoom=7", "--no-tiny-polygon-reduction", "--no-feature-limit",
            "--maximum-tile-bytes=2000000", "--no-line-simplification"],
    "overlap": ["--detect-shared-borders", "--full-detail=10", "--low-detail=10", "--simplification=10",
                "--simplification-at-maximum-zoom=4", "--maximum-tile-bytes=1500000"],
}


def log(msg: str) -> None:
    print(f"[tiles {time.strftime('%H:%M:%S')}] {msg}", flush=True)


# --------------------------------------------------------------------------- utils

def polygonal(geoms: np.ndarray) -> np.ndarray:
    """make_valid and keep only polygonal parts; non-polygonal -> None."""
    geoms = shapely.make_valid(geoms)
    out = np.empty(len(geoms), dtype=object)
    for i, g in enumerate(geoms):
        if g is None or g.is_empty:
            out[i] = None
        elif g.geom_type in ("Polygon", "MultiPolygon"):
            out[i] = g
        elif g.geom_type == "GeometryCollection":
            polys = [p for p in shapely.get_parts(g) if p.geom_type in ("Polygon", "MultiPolygon")]
            out[i] = shapely.union_all(polys) if polys else None
        else:
            out[i] = None
    return out


def clean_geoms(geoms: np.ndarray) -> np.ndarray:
    """Fix invalid polygons, keep points/lines as they are, empty -> None."""
    out = np.empty(len(geoms), dtype=object)
    bad = ~shapely.is_valid(geoms) & ~shapely.is_missing(geoms)
    fixed = polygonal(geoms[bad]) if bad.any() else []
    j = 0
    for i, g in enumerate(geoms):
        if bad[i]:
            out[i] = fixed[j]
            j += 1
        elif g is None or g.is_empty:
            out[i] = None
        else:
            out[i] = g
    return out


def iso3_str(v) -> str | None:
    """list / ndarray / 'FRA;GLP' / 'FRA, GLP' / None -> 'FRA,GLP'."""
    if v is None:
        return None
    if isinstance(v, float) and math.isnan(v):
        return None
    if isinstance(v, (list, tuple, np.ndarray)):
        items = [str(x).strip() for x in v if x is not None and str(x).strip()]
    else:
        items = [x.strip() for x in re.split(r"[;,|]", str(v)) if x.strip()]
    return ",".join(items) or None


def scalar(v):
    """numpy/pandas scalar -> JSON-safe python value, NaN/NA -> None."""
    if v is None:
        return None
    if isinstance(v, (np.bool_,)):
        return bool(v)
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (np.floating, float)):
        return None if math.isnan(v) else float(v)
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    return v


EARTH_M = 40075016.686  # web mercator world width in metres
MARKER_MIN_PX = 3.0      # a polygon narrower than this (on a 512 px tile) gets a marker


def add_markers(geoms: np.ndarray, props: pd.DataFrame, max_zoom: int = 10):
    """Keep small areas visible at every zoom without dropping them.

    Polygons smaller than a tile unit collapse and vanish in tippecanoe at low zoom
    (measured: 6k of 17.7k WDPA sites missing at z0). For each polygon that is too
    small to see at some zoom, add a Point marker (representative point, same
    properties) that exists only up to the zoom where the polygon itself becomes
    visible. Frontend draws Point features of the same source-layer as circles.
    Returns geoms, props, per-feature tippecanoe maxzoom (None = all zooms).
    """
    poly = np.isin(shapely.get_type_id(geoms), [3, 6])  # Polygon, MultiPolygon
    b = shapely.bounds(geoms)
    lat = np.clip(b[:, [1, 3]], -85.0511, 85.0511)
    ym = np.log(np.tan(np.pi / 4 + np.radians(lat) / 2)) * EARTH_M / (2 * np.pi)
    # narrow side of the bbox, so long thin slivers also get a marker
    ext = np.minimum((b[:, 2] - b[:, 0]) / 360 * EARTH_M, np.abs(ym[:, 1] - ym[:, 0]))
    with np.errstate(divide="ignore", invalid="ignore"):
        # first zoom where extent >= MARKER_MIN_PX pixels of a 512 px tile
        visible_z = np.ceil(np.log2(MARKER_MIN_PX * EARTH_M / (512 * ext)))
    need = poly & np.isfinite(visible_z) & (visible_z > 0)
    marker_maxz = np.clip(visible_z[need] - 1, 0, max_zoom).astype(int)
    pts = shapely.point_on_surface(geoms[need])
    out_g = np.concatenate([geoms, pts])
    out_p = pd.concat([props, props[need]], ignore_index=True)
    tc = [None] * len(geoms) + [int(z) for z in marker_maxz]
    return out_g, out_p, np.array(tc, dtype=object), int(need.sum())


def write_geojsonseq(path: Path, geoms: np.ndarray, props: pd.DataFrame,
                     tc_maxzoom: np.ndarray | None = None, tc_minzoom: np.ndarray | None = None) -> int:
    """Newline-delimited GeoJSON features (tippecanoe --read-parallel)."""
    keep = ~shapely.is_missing(geoms) & ~shapely.is_empty(geoms)
    gj = shapely.to_geojson(geoms[keep])
    rows = props[keep].to_dict("records")
    tcz = tc_maxzoom[keep] if tc_maxzoom is not None else [None] * len(rows)
    tcm = tc_minzoom[keep] if tc_minzoom is not None else [None] * len(rows)
    n = 0
    with open(path, "w", encoding="utf-8") as f:
        for g, p, z, zmin in zip(gj, rows, tcz, tcm):
            p = {k: scalar(v) for k, v in p.items()}
            p = {k: v for k, v in p.items() if v is not None}
            f.write('{"type":"Feature",')
            zz = {k: int(v) for k, v in (("minzoom", zmin), ("maxzoom", z)) if v is not None and v == v}
            if zz:
                f.write('"tippecanoe":' + json.dumps(zz, separators=(",", ":")) + ",")
            f.write('"properties":')
            f.write(json.dumps(p, ensure_ascii=False, separators=(",", ":")))
            f.write(',"geometry":')
            f.write(g)
            f.write("}\n")
            n += 1
    dropped = int((~keep).sum())
    if dropped:
        log(f"  {path.name}: {dropped} rows without usable geometry skipped")
    return n


def tool(name: str, tools_dir: Path | None) -> str:
    if tools_dir and (tools_dir / name).exists():
        return str(tools_dir / name)
    found = shutil.which(name)
    if not found:
        sys.exit(f"{name} not found (looked in {tools_dir} and PATH). See pipeline/tiles/README.md")
    return found


def run_tippecanoe(name: str, src: Path, out: Path, work: Path, tools_dir: Path | None) -> None:
    tmp = work / f"{name}.pmtiles"
    # Run inside work/ with relative paths: tippecanoe records its command line in
    # the public metadata (generator_options), so keep local paths out of it.
    cmd = [tool("tippecanoe", tools_dir), *COMMON_FLAGS, *LAYER_FLAGS[name],
           f"--layer={name}", f"--name={name}", f"--temporary-directory={work}",
           f"--output={tmp.name}", src.name]
    log("  tippecanoe " + " ".join(cmd[1:]))
    subprocess.run(cmd, check=True, cwd=work)
    out.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(tmp, out)  # atomic-ish: never leave a half-written release file


# --------------------------------------------------------------------------- sources

def ensure_land(raw_dir: Path) -> Path:
    shp = raw_dir / NE_NAME / f"{NE_NAME}.shp"
    if shp.exists():
        return shp
    raw_dir.mkdir(parents=True, exist_ok=True)
    z = raw_dir / f"{NE_NAME}.zip"
    if not z.exists():
        log(f"downloading {NE_URL}")
        req = urllib.request.Request(NE_URL, headers={"User-Agent": "gdsc2026-tiles"})
        with urllib.request.urlopen(req, timeout=120) as r, open(z, "wb") as f:
            shutil.copyfileobj(r, f)
    with zipfile.ZipFile(z) as zf:
        zf.extractall(raw_dir / NE_NAME)
    return shp


def layer_land(args) -> tuple[np.ndarray, pd.DataFrame]:
    g = gpd.read_file(ensure_land(args.raw_dir), engine="pyogrio",
                      columns=["ADM0_A3", "NAME", "NAME_LONG"])
    props = pd.DataFrame({"iso3": g["ADM0_A3"], "name": g["NAME"]})
    return polygonal(g.geometry.values), props


_EEZ_CACHE: dict = {}


def read_eez(args) -> gpd.GeoDataFrame:
    if "g" not in _EEZ_CACHE:
        log(f"  reading {args.eez_shp.name}")
        g = gpd.read_file(args.eez_shp, engine="pyogrio")
        if g.crs is not None and g.crs.to_epsg() != 4326:
            g = g.to_crs(4326)
        g["geometry"] = polygonal(g.geometry.values)
        g["is_high_seas"] = g["EEZ"].isna() | g["ISO_SOV1"].isna()
        # Same partition as the curated units (pipeline/adapters/eez.py): a joint regime or
        # claim piece is cut out of the national piece it is drawn over, so a click there
        # finds the one unit (and EEZ) that counts that water.
        if str(SOLUTION) not in sys.path:  # run as a script by build_tiles.sh
            sys.path.insert(0, str(SOLUTION))
        from pipeline.adapters.eez import designation_of, partition
        des = [designation_of(e, m) for e, m in zip(g["EEZ"], g["MarRegion"])]
        new, cuts = partition(g.geometry.values, des, g["MRGID"].values)
        g["geometry"] = new
        log(f"  eez/units: {len({c[0] for c in cuts})} pieces cut where a joint regime or claim covers them")
        _EEZ_CACHE["g"] = g
    return _EEZ_CACHE["g"]


def antimeridian_report(name: str, geoms: np.ndarray, labels: pd.Series) -> list[str]:
    b = shapely.bounds(geoms)
    hit = (b[:, 0] <= -179.99) & (b[:, 2] >= 179.99)
    rows = [str(x) for x in labels[hit]]
    log(f"  {name}: {len(rows)} features split at the antimeridian (parts at both -180 and +180)")
    return rows


def layer_eez(args) -> tuple[np.ndarray, pd.DataFrame]:
    g = read_eez(args)
    e = g[~g["is_high_seas"]]
    geoms, rows = [], []
    for mrgid, grp in e.groupby("EEZ_MRGID", sort=True):
        geoms.append(shapely.union_all(grp.geometry.values))
        first = grp.iloc[0]
        sovs = [s for s in (first.get("ISO_SOV1"), first.get("ISO_SOV2"), first.get("ISO_SOV3"))
                if isinstance(s, str) and s]
        rows.append({
            "place_id": f"eez:{int(mrgid)}",
            "country_id": f"country:{first['ISO_SOV1']}",
            "name": first["EEZ"],
            "sovereigns": ",".join(sovs),
        })
    geoms = polygonal(np.array(geoms, dtype=object))
    props = pd.DataFrame(rows)
    args.report.setdefault("antimeridian", {})["eez"] = antimeridian_report("eez", geoms, props["name"])
    log(f"  eez: {len(e)} pieces dissolved into {len(props)} EEZs")
    return geoms, props


def unit_ids(args, g: gpd.GeoDataFrame) -> pd.Series:
    """unit_id per piece. Prefer release/tables/units.parquet (join on EEZ+IHO MRGID);
    else the piece's own Marine Regions MRGID (unique int32, stable across builds)."""
    t = args.units_table
    if t and t.exists():
        u = pd.read_parquet(t, columns=["unit_id", "eez_mrgid", "iho_mrgid"])
        key = lambda e, i: pd.Series(list(zip(pd.to_numeric(e, errors="coerce").fillna(-1).astype("int64"),
                                               pd.to_numeric(i, errors="coerce").fillna(-1).astype("int64"))))
        m = dict(zip(key(u["eez_mrgid"], u["iho_mrgid"]), u["unit_id"]))
        k = key(g["EEZ_MRGID"].where(~g["is_high_seas"]), g["IHO_MRGID"])
        ids = k.map(m)
        if ids.notna().all() and ids.is_unique:
            log(f"  units: unit_id joined from {t}")
            return ids.astype("int64").values
        log(f"  units: WARNING {t} did not join 1:1 ({ids.isna().sum()} unmatched); using piece MRGID")
    return g["MRGID"].astype("int64").values


def layer_units(args) -> tuple[np.ndarray, pd.DataFrame]:
    g = read_eez(args)
    props = pd.DataFrame({
        "unit_id": unit_ids(args, g),
        "iho_sea": g["IHO_Sea"].values,
        "is_high_seas": g["is_high_seas"].astype(bool).values,
    })
    args.report.setdefault("antimeridian", {})["units"] = antimeridian_report(
        "units", g.geometry.values, g["MarRegion"])
    return g.geometry.values, props


# --------------------------------------------------------------------------- curated

def read_curated_file(path: Path) -> gpd.GeoDataFrame:
    try:
        gdf = gpd.read_parquet(path)
    except Exception as exc:  # no / broken geo metadata: fall back to raw WKB
        log(f"  {path.name}: read_parquet failed ({exc.__class__.__name__}), reading WKB")
        t = pq.read_table(path).to_pandas()
        gcol = next((c for c in ("geometry", "geom", "wkb_geometry", "the_geom") if c in t.columns), None)
        if gcol is None:
            raise SystemExit(f"{path}: no geometry column")
        gdf = gpd.GeoDataFrame(t.drop(columns=[gcol]), geometry=shapely.from_wkb(t[gcol].values), crs=4326)
    if gdf.crs is None:
        gdf = gdf.set_crs(4326)
    elif gdf.crs.to_epsg() != 4326:
        gdf = gdf.to_crs(4326)
    gdf.columns = [c if c == gdf.geometry.name else c.lower() for c in gdf.columns]
    return gdf


def load_curated(name: str, input_dir: Path) -> gpd.GeoDataFrame | None:
    """<input-dir>/<name>.parquet, else rows with dataset_id == name from any other file."""
    own = input_dir / f"{name}.parquet"
    if own.exists():
        gdf = read_curated_file(own)
        if "dataset_id" in gdf.columns and gdf["dataset_id"].notna().any():
            other = gdf["dataset_id"].notna() & (gdf["dataset_id"] != name)
            if other.any():
                log(f"  {own.name}: {int(other.sum())} rows of other datasets ignored")
                gdf = gdf[~other]
        return gdf
    parts = []
    for f in sorted(input_dir.glob("*.parquet")) if input_dir.exists() else []:
        try:
            cols = pq.read_schema(f).names
        except Exception:
            continue
        if "dataset_id" not in cols:
            continue
        ids = pq.read_table(f, columns=["dataset_id"]).column(0).to_pandas()
        if (ids == name).any():
            g = read_curated_file(f)
            parts.append(g[g["dataset_id"] == name])
            log(f"  {name}: {len(parts[-1])} rows taken from {f.name}")
    if not parts:
        return None
    return gpd.GeoDataFrame(pd.concat(parts, ignore_index=True), crs=4326)


def default_layer_id(name: str, df: pd.DataFrame) -> pd.Series:
    n = len(df)
    if name == "wdpa-mpa":
        st = df.get("status", pd.Series([None] * n, index=df.index)).astype("string").str.lower()
        return pd.Series(np.where(st == "proposed", "wdpa.mpa.proposed", "wdpa.mpa.designated"), index=df.index)
    if name == "wdpa-oecm":
        return pd.Series("wdpa.oecm", index=df.index)
    if name == "mpatlas":
        lv = df.get("protection_level", pd.Series([None] * n, index=df.index)).astype("string").str.lower()
        return pd.Series(np.select([lv == "full", lv == "high", lv == "unknown"],
                                   ["mpatlas.full", "mpatlas.high", "mpatlas.unassessed"],
                                   "mpatlas.other"), index=df.index)
    return pd.Series(name, index=df.index)


def layer_curated(name: str, args) -> tuple[np.ndarray, pd.DataFrame] | None:
    gdf = load_curated(name, args.input_dir)
    if gdf is None or len(gdf) == 0:
        return None
    log(f"  {name}: {len(gdf)} curated rows")
    df = pd.DataFrame(gdf.drop(columns=gdf.geometry.name))
    if "feature_id" not in df.columns or df["feature_id"].isna().any():
        log(f"  {name}: WARNING missing feature_id, synthesising {name}:row<N>")
        fill = pd.Series([f"{name}:row{i}" for i in range(len(df))], index=df.index)
        df["feature_id"] = df.get("feature_id", fill).fillna(fill)
    if "layer_id" not in df.columns:
        df["layer_id"] = default_layer_id(name, df)
    else:
        df["layer_id"] = df["layer_id"].fillna(default_layer_id(name, df))
    if "iso3" in df.columns:
        df["iso3"] = [iso3_str(v) for v in df["iso3"]]
    if name in IMPORTANT_TILE_LAYERS:
        df = join_sites(df, args, name)
    props = pd.DataFrame(index=df.index)
    for p in PROPS[name]:
        if p in df.columns:
            props[p] = df[p]
        elif name in IMPORTANT_TILE_LAYERS and p in ("protected_share", "is_gap"):
            pass  # omitted until sites.parquet exists
        else:
            log(f"  {name}: WARNING column '{p}' missing in curated input, property omitted")
    return clean_geoms(gdf.geometry.values), props.reset_index(drop=True)


def join_sites(df: pd.DataFrame, args, name: str = "ebsa") -> pd.DataFrame:
    s = args.sites_table
    if not (s and s.exists()):
        log(f"  {name}: no sites.parquet, protected_share/is_gap omitted")
        return df.drop(columns=[c for c in ("protected_share", "is_gap") if c in df.columns])
    sites = pd.read_parquet(s, columns=["feature_id", "protected_share", "is_gap"])
    sites = sites.drop_duplicates("feature_id")
    df = df.drop(columns=[c for c in ("protected_share", "is_gap") if c in df.columns])
    df = df.merge(sites, on="feature_id", how="left")
    df["protected_share"] = df["protected_share"].astype("float64").round(4)
    df["is_gap"] = df["is_gap"].astype("boolean")
    log(f"  {name}: joined {s} ({int(df['protected_share'].notna().sum())}/{len(df)} matched)")
    return df


# --------------------------------------------------------------------------- overlap (faces)

def overlap_props(combo_layers: list[str], layer_ds: dict[str, str], layer_cat: dict[str, str]) -> dict:
    """Tile properties of one face: a 1-flag per dataset it lies in (`ebsa`: 1, `wdpa-mpa`: 1),
    `datasets` (comma list), `n_ds` (distinct datasets) and `n_imp` (distinct important
    datasets). The map filters on these flags; see docs/wiki/contracts.md "Tiles"."""
    ds = sorted({layer_ds.get(l, l) for l in combo_layers})
    imp = sorted({layer_ds.get(l, l) for l in combo_layers if layer_cat.get(l) == "important"})
    p = {d: 1 for d in ds}
    p.update(datasets=",".join(ds), n_ds=len(ds), n_imp=len(imp))
    return p


def layer_overlap(args) -> tuple[np.ndarray, pd.DataFrame]:
    """Faces (unit pieces with one layer combination, pipeline/build/faces.py) that lie in
    two or more datasets: where layers overlap. One feature per (unit, combination)."""
    combos = pd.read_parquet(args.release_dir / "tables" / "combos.parquet")
    layers = json.loads((args.release_dir / "layers.json").read_text())["layers"]
    layer_ds = {l["layer_id"]: l["dataset_id"] for l in layers}
    layer_cat = {l["layer_id"]: l["category"] for l in layers}
    props_by_combo = {int(c): overlap_props(list(ls), layer_ds, layer_cat) for c, ls in zip(combos.combo_id, combos.layers)}
    keep = {c for c, p in props_by_combo.items() if p["n_ds"] >= 2}
    log(f"  overlap: {len(keep)}/{len(combos)} layer combinations lie in 2+ datasets")
    t = pq.read_table(args.faces_geom, columns=["unit_id", "combo_id", "geometry"]).to_pandas()
    t = t[t.combo_id.isin(keep)]
    g = gpd.GeoDataFrame({"unit_id": t.unit_id.values, "combo_id": t.combo_id.values},
                         geometry=shapely.from_wkb(t.geometry.values), crs=4326)
    g = g.dissolve(by=["unit_id", "combo_id"], as_index=False)
    rows = [{"unit_id": int(u), **props_by_combo[int(c)]} for u, c in zip(g.unit_id, g.combo_id)]
    log(f"  overlap: {len(g)} faces")
    return polygonal(g.geometry.values), pd.DataFrame(rows)


# --------------------------------------------------------------------------- main

# --------------------------------------------------------------------------- gfw (fishing pressure)

# (cells per side merged, first zoom, last zoom): 0.4 degree squares at z0-1, 0.2 degree at z2,
# the source 0.1 degree cells from z3. A square is at most about one pixel at its first zoom
# (a 0.1 degree cell is 1.1 px at z3, 18 px at z7 on a 512 px tile), so the map is as sharp as
# the data at every zoom. Each level's intensity is its hours over its sea area, so a coarse
# square shows the mean of the cells it holds.
GFW_LEVELS = [(4, 0, 1), (2, 2, 2), (1, 3, None)]
GFW_LEVEL_NAMES = ["low", "medium", "high", "very_high"]
# Touching squares of one level are merged into polygons (one union per level and zoom band):
# the colours stay exactly those of the squares, but a tile holds outlines instead of millions
# of squares. One union, not rows or blocks: MapLibre's globe draws hairline cracks along long
# edges that two same-level pieces share, so same-level pieces must never touch.


def gfw_level(fi: np.ndarray, thresholds: dict) -> np.ndarray:
    """0 low, 1 medium, 2 high, 3 very high: the same cut points as the pressure_level
    indicator (value >= threshold moves up a level)."""
    cuts = [float(thresholds[k]) for k in GFW_LEVEL_NAMES[1:]]
    return np.searchsorted(np.asarray(cuts), fi, side="right").astype("int8")


def gfw_merge(gx: np.ndarray, gy: np.ndarray, lv: np.ndarray, size_deg: float) -> tuple[list, list]:
    """Union of touching squares (grid indices gx, gy of size_deg) with the same level. Works on
    integer grid coordinates so shared edges match exactly, then scales to degrees."""
    geoms, levels = [], []
    for level in np.unique(lv):
        m = lv == level
        x, y = gx[m].astype(float), gy[m].astype(float)
        # Keep every square corner (no simplify): neighbours of another level then share the
        # same vertices on a common edge, so there are no T-junctions to crack.
        merged = shapely.coverage_union_all(shapely.box(x, y, x + 1, y + 1))
        merged = shapely.transform(merged, lambda c: c * size_deg - np.array([180.0, 90.0]))
        parts = shapely.get_parts(merged)
        geoms.extend(parts)
        levels.extend([int(level)] * len(parts))
    return geoms, levels


def layer_gfw(args) -> tuple[np.ndarray, pd.DataFrame, np.ndarray, np.ndarray]:
    cells = pd.read_parquet(args.gfw_cells)
    meta = json.loads(args.pressure_meta.read_text())
    th = meta["level_thresholds"]
    cell = 0.1
    geoms, props, zmin, zmax = [], [], [], []
    for k, z0, z1 in GFW_LEVELS:
        g = cells.assign(gx=cells.ix.astype(int) // k, gy=cells.iy.astype(int) // k).groupby(
            ["gx", "gy"], as_index=False)[["fishing_hours", "sea_km2"]].sum()
        g = g[(g.sea_km2 > 0) & (g.fishing_hours > 0)]
        lv = gfw_level((g.fishing_hours / g.sea_km2).to_numpy(float), th)
        parts, levels = gfw_merge(g.gx.to_numpy(int), g.gy.to_numpy(int), lv, k * cell)
        geoms.append(np.asarray(parts, dtype=object))
        props.append(pd.DataFrame({"lv": np.asarray(levels, dtype="int8")}))
        zmin.append(np.full(len(parts), z0))
        zmax.append(np.full(len(parts), np.nan if z1 is None else z1))
        log(f"  gfw: {len(g)} squares of {k * cell:g} degrees -> {len(parts)} polygons "
            f"for z{z0}-{z1 if z1 is not None else 'max'}")
    args.report["gfw"] = {"window": meta.get("window"), "level_thresholds": th}
    return (np.concatenate(geoms), pd.concat(props, ignore_index=True),
            np.concatenate(zmax), np.concatenate(zmin))


def pmtiles_summary(path: Path, tools_dir: Path | None) -> dict:
    pm = tool("pmtiles", tools_dir)
    meta = json.loads(subprocess.run([pm, "show", str(path), "--metadata"], check=True,
                                     capture_output=True, text=True).stdout)
    header = subprocess.run([pm, "show", str(path), "--header-json"], check=True,
                            capture_output=True, text=True).stdout
    header = json.loads(header)
    stats = meta.get("tilestats", {}).get("layers", [{}])
    # tippecanoe "strategies": per zoom, what it did to fit tiles (coalesced, tiny
    # polygons, dropped...). Any "dropped_*" on an area layer breaks the contract.
    strategies = {}
    for z, s in enumerate(meta.get("strategies", [])):
        for k, v in (s or {}).items():
            strategies.setdefault(k, {})[z] = v
    return {
        "bytes": path.stat().st_size,
        "minzoom": header.get("minzoom"),
        "maxzoom": header.get("maxzoom"),
        "layers": [l.get("layer") for l in stats],
        "fields": sorted((meta.get("vector_layers") or [{}])[0].get("fields", {})),
        "strategies": strategies,
    }


def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--layers", default=",".join(ALL_LAYERS),
                   help=f"comma list, default all: {','.join(ALL_LAYERS)}")
    p.add_argument("--input-dir", type=Path, default=SCRATCH / "curated",
                   help="curated GeoParquet dir (<dataset_id>.parquet)")
    p.add_argument("--raw-dir", type=Path, default=SCRATCH / "raw", help="Natural Earth download dir")
    p.add_argument("--eez-shp", type=Path,
                   default=DATASETS / "EEZ" / "Intersect_EEZ_IHO_v5_20241010.shp")
    p.add_argument("--release-dir", type=Path, default=SOLUTION / "release")
    p.add_argument("--out-dir", type=Path, default=None, help="default <release-dir>/tiles")
    p.add_argument("--sites-table", type=Path, default=None,
                   help="default <release-dir>/tables/sites.parquet")
    p.add_argument("--units-table", type=Path, default=None,
                   help="default <release-dir>/tables/units.parquet")
    p.add_argument("--faces-geom", type=Path, default=SCRATCH / "faces-work" / "faces_geom.parquet",
                   help="face geometries from pipeline.build.faces (overlap layer)")
    p.add_argument("--gfw-cells", type=Path, default=SCRATCH / "gfw" / "pressure_cells.parquet",
                   help="fishing pressure cells from pipeline.build.pressure (gfw layer)")
    p.add_argument("--pressure-meta", type=Path, default=None,
                   help="default <release-dir>/tables/pressure_meta.json (gfw level thresholds)")
    p.add_argument("--work-dir", type=Path, default=SCRATCH / "tiles-work")
    p.add_argument("--tools-dir", type=Path,
                   default=SOLUTION / ".build-cache" / "tools" / "bin",
                   help="dir with tippecanoe + pmtiles (else PATH)")
    p.add_argument("--keep-intermediate", action="store_true",
                   help="keep <work-dir>/<layer>.geojsonl (tippecanoe input) for tuning")
    p.add_argument("--no-markers", action="store_true",
                   help="do not add low-zoom point markers for small areas")
    p.add_argument("--strict", action="store_true",
                   help="fail if a curated input is missing (default: skip that layer)")
    a = p.parse_args(argv)
    a.out_dir = a.out_dir or a.release_dir / "tiles"
    a.sites_table = a.sites_table or a.release_dir / "tables" / "sites.parquet"
    a.units_table = a.units_table or a.release_dir / "tables" / "units.parquet"
    a.pressure_meta = a.pressure_meta or a.release_dir / "tables" / "pressure_meta.json"
    a.layers = [x.strip() for x in a.layers.split(",") if x.strip()]
    unknown = set(a.layers) - set(ALL_LAYERS)
    if unknown:
        p.error(f"unknown layers: {sorted(unknown)}")
    a.report = {}
    return a


def main(argv=None) -> int:
    args = parse_args(argv)
    args.work_dir.mkdir(parents=True, exist_ok=True)
    t_all = time.time()
    results, skipped = {}, []
    for name in args.layers:
        t0 = time.time()
        log(f"{name}: preparing")
        if name == "land":
            data = layer_land(args)
        elif name == "eez":
            data = layer_eez(args)
        elif name == "units":
            data = layer_units(args)
        elif name == "overlap":
            if not args.faces_geom.exists():
                # Same rule as a missing curated input: skip (or fail with --strict), never crash.
                msg = (f"{name}: no face geometries at {args.faces_geom} "
                       "(run python -m pipeline.build.faces first, or pass --faces-geom)")
                if args.strict:
                    sys.exit(msg)
                log(msg + " -- skipped")
                skipped.append(name)
                continue
            data = layer_overlap(args)
        elif name == "gfw":
            if not (args.gfw_cells.exists() and args.pressure_meta.exists()):
                msg = (f"{name}: no pressure cells at {args.gfw_cells} or no {args.pressure_meta} "
                       "(run python -m pipeline.build.pressure first)")
                if args.strict:
                    sys.exit(msg)
                log(msg + " -- skipped")
                skipped.append(name)
                continue
            data = layer_gfw(args)
        else:
            data = layer_curated(name, args)
            if data is None:
                msg = f"{name}: no curated input in {args.input_dir}"
                if args.strict:
                    sys.exit(msg)
                log(msg + " -- skipped")
                skipped.append(name)
                continue
        tcmin = None
        if len(data) == 4:
            geoms, props, tcz, tcmin = data
        else:
            geoms, props = data
            tcz = None
        n_markers = 0
        if name in CURATED_LAYERS and not args.no_markers:
            geoms, props, tcz, n_markers = add_markers(geoms, props)
            log(f"  {name}: {n_markers} low-zoom point markers for small areas")
        src = args.work_dir / f"{name}.geojsonl"
        n = write_geojsonseq(src, geoms, props, tcz, tcmin) - n_markers
        t1 = time.time()
        log(f"{name}: {n} features (+{n_markers} markers) -> tippecanoe")
        out = args.out_dir / f"{name}.pmtiles"
        run_tippecanoe(name, src, out, args.work_dir, args.tools_dir)
        if not args.keep_intermediate:
            src.unlink()
        info = pmtiles_summary(out, args.tools_dir)
        info.update(input_features=n, markers=n_markers, prep_s=round(t1 - t0, 1), tile_s=round(time.time() - t1, 1))
        results[name] = info
        log(f"{name}: {info['bytes'] / 1e6:.1f} MB z{info['minzoom']}-{info['maxzoom']} "
            f"({info['prep_s']}s prep, {info['tile_s']}s tiles) fields={info['fields']} "
            f"strategies={info['strategies'] or 'none'}")
        dropped = [k for k in info["strategies"] if k.startswith("dropped")]
        if dropped and name in CURATED_LAYERS:
            log(f"{name}: WARNING tippecanoe dropped features ({dropped}); contract says coalesce")

    total = sum(r["bytes"] for r in results.values())
    report = {"layers": results, "skipped": skipped, "total_bytes": total,
              "seconds": round(time.time() - t_all, 1), **args.report}
    (args.work_dir / "report.json").write_text(json.dumps(report, indent=2))
    print("\nlayer        size_MB  zoom   features  prep_s  tile_s")
    for k, r in results.items():
        print(f"{k:<12} {r['bytes'] / 1e6:7.1f}  {r['minzoom']}-{r['maxzoom']:<3} {r['input_features']:9d}"
              f"  {r['prep_s']:6.1f}  {r['tile_s']:6.1f}")
    print(f"total        {total / 1e6:7.1f} MB in {report['seconds']}s; skipped: {skipped or 'none'}")
    print(f"report: {args.work_dir / 'report.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

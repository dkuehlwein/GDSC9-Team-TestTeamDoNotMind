"""Build the v2 map tiles (PMTiles v3) into release/v2/tiles/<name>.pmtiles.

Reuses the v1 tile builder (build_tiles.py) for geometry cleaning, low-zoom point markers,
GeoJSONL writing, tool lookup and the GFW-style grid merge. v1 outputs are never touched.

Tilesets (source-layer = file name) and their curated inputs
($GDSC_BUILD_DIR/v2/curated/<dataset_id>.parquet, pipeline/v2/adapters):
  seamounts    seamounts                               polygons
  vents        vents                                   points
  isa          isa-nodules, isa-sulfides, isa-crusts   polygons, layer_id tells them apart
  isa-apei     isa-apei                                polygons
  meow-ppow    meow-ppow                               polygons (kind MEOW / PPOW)
  coral-reefs  coral-reefs                             polygons + points
  ports        ports                                   points
  shipping     $GDSC_BUILD_DIR/v2/grid/shipping_cells.parquet (pipeline.v2.build.grid):
               0.1 degree squares, class lv 0-4 = quintiles of per-year AIS density per sea km2

Licence-aware zoom (docs/wiki/v2-app.md "Map layers on v2"): the `tiles` permission of every
dataset in a tileset comes from pipeline/v2/common.py LICENCES. The strictest one wins.
`allowed` = normal max zoom; anything else (`capped`, `check`, `capped_or_check`, unknown)
= max zoom TILE_CAP_ZOOM (6) and geometry generalised to half a pixel at that zoom; `n/a`
or `blocked` = no tiles. MapLibre overzooms a capped layer, so it still shows when zoomed in.

The built tiles are recorded in release/v2/manifest.json ("tiles": names, "tiles_meta").

Usage: pipeline/tiles/build_tiles.sh --v2 [--layers seamounts,ports] [--prepare-only]
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd
import shapely

HERE = Path(__file__).resolve().parent
SOLUTION = HERE.parent.parent
if str(SOLUTION) not in sys.path:  # build_tiles.sh runs this file as a script
    sys.path.insert(0, str(SOLUTION))

from pipeline.tiles import build_tiles as B  # noqa: E402
from pipeline.v2 import common as V  # noqa: E402

# tileset -> curated dataset ids (the ISA mining areas share one tileset, told apart by layer_id)
TILESETS: dict[str, tuple[str, ...]] = {
    "seamounts": ("seamounts",),
    "vents": ("vents",),
    "isa": ("isa-nodules", "isa-sulfides", "isa-crusts"),
    "isa-apei": ("isa-apei",),
    "meow-ppow": ("meow-ppow",),
    "coral-reefs": ("coral-reefs",),
    "ports": ("ports",),
    "shipping": ("shipping",),
}
ALL_V2 = list(TILESETS)

# Tile properties, in tile order. Kept minimal: the popup asks the API for the rest by feature_id.
PROPS: dict[str, list[str]] = {
    "seamounts": ["feature_id", "name", "peak_depth_m", "height_m"],
    "vents": ["feature_id", "name", "active"],
    "isa": ["feature_id", "layer_id", "contractor", "type"],
    "isa-apei": ["feature_id", "name"],
    "meow-ppow": ["feature_id", "name", "kind"],
    "coral-reefs": ["feature_id"],
    "ports": ["feature_id", "name", "iso3"],
    "shipping": ["lv"],
}
# Columns taken from the curated `attrs` JSON: tile property -> attrs key.
ATTRS = {
    "seamounts": {"peak_depth_m": "peak_depth_m", "height_m": "height_m"},
    "isa": {"contractor": "contractor", "type": "type_of_area"},
    "meow-ppow": {"kind": "type"},
}

POLYGON_TILESETS = {"seamounts", "isa", "isa-apei", "coral-reefs"}  # get low-zoom point markers
NORMAL_MAX_ZOOM = {"shipping": 7}  # 0.1 degree cells: z7 is the last zoom with new detail (as gfw)
DEFAULT_MAX_ZOOM = 10

AREA = ["--no-tiny-polygon-reduction", "--coalesce-smallest-as-needed", "--drop-rate=1",
        "--simplification=4", "--maximum-tile-bytes=750000"]
POINTS = ["--drop-rate=1", "--no-feature-limit", "--maximum-tile-bytes=750000"]
FLAGS = {
    "seamounts": AREA,
    "isa": AREA,
    "isa-apei": AREA,
    "coral-reefs": AREA,
    "vents": POINTS,
    "ports": POINTS,
    # Bioregions tile the ocean: shared borders simplified once, never coalesced (a merged
    # region would take its neighbour's name).
    "meow-ppow": ["--detect-shared-borders", "--no-tiny-polygon-reduction", "--simplification=10",
                  "--maximum-tile-bytes=1500000"],
    # Same as the v1 gfw layer: merged squares that keep their own class.
    "shipping": ["--no-tiny-polygon-reduction", "--no-feature-limit", "--maximum-tile-bytes=2000000",
                 "--no-line-simplification"],
}
COMMON = [f for f in B.COMMON_FLAGS if not f.startswith("--maximum-zoom")]

# Permission strictness; a tileset takes the strictest permission of its datasets.
_RANK = {"allowed": 0, "capped": 1, "capped_or_check": 2, "check": 2}
_NO_TILES = {"n/a", "blocked"}
SHIPPING_QUANTILES = (0.2, 0.4, 0.6, 0.8)


def log(msg: str) -> None:
    print(f"[tiles-v2 {time.strftime('%H:%M:%S')}] {msg}", flush=True)


# --------------------------------------------------------------------------- pure helpers (tested)

def tile_permission(dataset_ids, licences: dict | None = None) -> str:
    """Strictest `tiles` permission of the datasets: n/a|blocked > check > capped > allowed.
    An unknown value counts as `check` (never publish more than the licence allows)."""
    lic = V.LICENCES if licences is None else licences
    perms = [str(lic[d]["tiles"]) for d in dataset_ids]
    for p in perms:
        if p in _NO_TILES:
            return p
    return max(perms, key=lambda p: _RANK.get(p, 2))


def max_zoom_for(permission: str, normal: int = DEFAULT_MAX_ZOOM, cap: int = V.TILE_CAP_ZOOM) -> int | None:
    """Max zoom for a permission: allowed -> normal, n/a/blocked -> None (no tiles), else the cap."""
    if permission in _NO_TILES:
        return None
    if permission == "allowed":
        return normal
    return min(normal, cap)


def is_capped(permission: str) -> bool:
    return permission not in _NO_TILES and permission != "allowed"


def generalise_tolerance(zoom: int) -> float:
    """Half a pixel of a 512 px tile at `zoom`, in degrees (0.0055 at z6)."""
    return 360.0 / (2 ** zoom * 512) / 2


def _attrs(v) -> dict:
    if isinstance(v, dict):
        return v
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return {}
    try:
        return json.loads(v) or {}
    except (TypeError, ValueError):
        return {}


def tile_props(name: str, df: pd.DataFrame) -> pd.DataFrame:
    """The tile properties of one tileset from curated rows (PROPS[name], in order)."""
    df = df.reset_index(drop=True)
    attrs = [_attrs(v) for v in df["attrs"]] if "attrs" in df.columns else [{}] * len(df)
    out = pd.DataFrame(index=df.index)
    for p in PROPS[name]:
        if p in ATTRS.get(name, {}):
            key = ATTRS[name][p]
            out[p] = [a.get(key) for a in attrs]
        elif p == "active":  # vents: status is the InterRidge activity ("active, confirmed" ...)
            st = df.get("status", pd.Series([None] * len(df))).astype("string").str.lower()
            out[p] = st.str.startswith("active").astype("boolean")
        elif p == "iso3":
            out[p] = [B.iso3_str(v) for v in df["iso3"]] if "iso3" in df.columns else None
        elif p == "layer_id":
            fallback = df["dataset_id"].astype("string").str.replace("-", ".", regex=False) \
                if "dataset_id" in df.columns else pd.Series([name] * len(df))
            out[p] = df["layer_id"].fillna(fallback) if "layer_id" in df.columns else fallback
        elif p in df.columns:
            out[p] = df[p]
        else:
            log(f"  {name}: WARNING column '{p}' missing in curated input, property omitted")
    return out


def shipping_breaks(density: np.ndarray, quantiles=SHIPPING_QUANTILES) -> list[float]:
    """Class breaks: quantiles of the per-year density over the sea cells that have traffic."""
    d = np.asarray(density, float)
    d = d[np.isfinite(d) & (d > 0)]
    if not len(d):
        return [0.0] * len(quantiles)
    return [float(x) for x in np.quantile(d, quantiles)]


def shipping_class(density: np.ndarray, breaks) -> np.ndarray:
    """lv 0..len(breaks): a value >= a break moves up a class (like gfw_level)."""
    return np.searchsorted(np.asarray(breaks, float), np.asarray(density, float), side="right").astype("int8")


# --------------------------------------------------------------------------- layers

def load_datasets(ids, curated: Path) -> pd.DataFrame | None:
    import geopandas as gpd
    parts = []
    for d in ids:
        f = curated / f"{d}.parquet"
        if f.exists():
            g = B.read_curated_file(f)
            if "dataset_id" not in g.columns:
                g["dataset_id"] = d
            parts.append(g)
            log(f"  {d}: {len(g)} curated rows")
        else:
            log(f"  {d}: no {f}")
    if not parts:
        return None
    return gpd.GeoDataFrame(pd.concat(parts, ignore_index=True), crs=4326)


def layer_features(name: str, args, maxz: int, capped: bool):
    """(geoms, props, tc_maxzoom, tc_minzoom, n_markers) or None when the input is missing."""
    if name == "shipping":
        return layer_shipping(args)
    gdf = load_datasets(TILESETS[name], args.curated_dir)
    if gdf is None or not len(gdf):
        return None
    props = tile_props(name, pd.DataFrame(gdf.drop(columns=gdf.geometry.name)))
    geoms = B.clean_geoms(gdf.geometry.values)
    if capped:
        tol = generalise_tolerance(maxz)
        poly = np.isin(shapely.get_type_id(geoms), [3, 6])
        if poly.any():
            geoms = geoms.copy()
            geoms[poly] = B.clean_geoms(shapely.simplify(geoms[poly], tol, preserve_topology=True))
        log(f"  {name}: capped at z{maxz}, {int(poly.sum())} polygons generalised to {tol:.4f} degrees")
    n_markers, tcz = 0, None
    if name in POLYGON_TILESETS and not args.no_markers:
        ok = ~shapely.is_missing(geoms)
        geoms, props = geoms[ok], props[ok].reset_index(drop=True)
        geoms, props, tcz, n_markers = B.add_markers(geoms, props, max_zoom=maxz)
        log(f"  {name}: {n_markers} low-zoom point markers for small areas")
    return geoms, props, tcz, None, n_markers


def layer_shipping(args):
    if not args.shipping_cells.exists():
        return None
    cells = pd.read_parquet(args.shipping_cells, columns=["ix", "iy", "per_year", "sea_km2"])
    cells = cells[(cells.sea_km2 > 0) & (cells.per_year > 0)]
    breaks = shipping_breaks((cells.per_year / cells.sea_km2).to_numpy(float))
    geoms, props, zmin, zmax = [], [], [], []
    for k, z0, z1 in B.GFW_LEVELS:  # 0.4 degree squares at z0-1, 0.2 at z2, 0.1 from z3
        g = cells.assign(gx=cells.ix.astype(int) // k, gy=cells.iy.astype(int) // k).groupby(
            ["gx", "gy"], as_index=False)[["per_year", "sea_km2"]].sum()
        lv = shipping_class((g.per_year / g.sea_km2).to_numpy(float), breaks)
        parts, levels = B.gfw_merge(g.gx.to_numpy(int), g.gy.to_numpy(int), lv, k * 0.1)
        geoms.append(np.asarray(parts, dtype=object))
        props.append(pd.DataFrame({"lv": np.asarray(levels, dtype="int8")}))
        zmin.append(np.full(len(parts), z0))
        zmax.append(np.full(len(parts), np.nan if z1 is None else z1))
        log(f"  shipping: {len(g)} squares of {k * 0.1:g} degrees -> {len(parts)} polygons")
    args.report["shipping"] = {"class_breaks": breaks, "quantiles": list(SHIPPING_QUANTILES),
                               "unit": "AIS positions per sea km2 per year"}
    return (np.concatenate(geoms), pd.concat(props, ignore_index=True),
            np.concatenate(zmax), np.concatenate(zmin), 0)


# --------------------------------------------------------------------------- tippecanoe + manifest

def run_tippecanoe(name: str, maxz: int, src: Path, out: Path, work: Path, tools_dir: Path | None) -> None:
    tmp = work / f"{name}.pmtiles"
    # Relative paths inside work/: tippecanoe writes its command line into the public metadata.
    cmd = [B.tool("tippecanoe", tools_dir), *COMMON, f"--maximum-zoom={maxz}", *FLAGS[name],
           f"--layer={name}", f"--name={name}", "--temporary-directory=.",
           f"--output={tmp.name}", src.name]
    log("  tippecanoe " + " ".join(cmd[1:]))
    subprocess.run(cmd, check=True, cwd=work)
    out.parent.mkdir(parents=True, exist_ok=True)
    B.shutil.move(tmp, out)


def write_manifest(release_dir: Path, out_dir: Path, meta: dict) -> dict:
    """Merge the tiles into release/v2/manifest.json (other keys are kept). `tiles` lists every
    <name>.pmtiles in out_dir, so a partial rebuild keeps the earlier layers."""
    path = release_dir / "manifest.json"
    man = V.read_json(path, {})
    names = sorted(p.stem for p in out_dir.glob("*.pmtiles")) if out_dir.is_dir() else []
    old = man.get("tiles_meta") or {}
    man["tiles"] = names
    man["tiles_meta"] = {n: {**old.get(n, {}), **meta.get(n, {})} for n in names}
    V.write_json(path, man)
    return man


def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--layers", default=",".join(ALL_V2), help=f"comma list, default all: {','.join(ALL_V2)}")
    p.add_argument("--curated-dir", type=Path, default=B.SCRATCH / "v2" / "curated")
    p.add_argument("--shipping-cells", type=Path, default=B.SCRATCH / "v2" / "grid" / "shipping_cells.parquet")
    p.add_argument("--release-dir", type=Path, default=V.release_root(), help="v2 release dir (release/v2)")
    p.add_argument("--out-dir", type=Path, default=None, help="default <release-dir>/tiles")
    p.add_argument("--work-dir", type=Path, default=B.SCRATCH / "v2" / "tiles-work")
    p.add_argument("--tools-dir", type=Path, default=SOLUTION / ".build-cache" / "tools" / "bin")
    p.add_argument("--prepare-only", action="store_true",
                   help="write <work-dir>/<layer>.geojsonl and stop (no tippecanoe, no manifest)")
    p.add_argument("--keep-intermediate", action="store_true")
    p.add_argument("--no-markers", action="store_true")
    p.add_argument("--strict", action="store_true", help="fail if an input is missing (default: skip)")
    a = p.parse_args(argv)
    a.out_dir = a.out_dir or a.release_dir / "tiles"
    a.layers = [x.strip() for x in a.layers.split(",") if x.strip()]
    unknown = set(a.layers) - set(ALL_V2)
    if unknown:
        p.error(f"unknown v2 layers: {sorted(unknown)}")
    a.report = {}
    return a


def main(argv=None) -> int:
    args = parse_args(argv)
    args.work_dir.mkdir(parents=True, exist_ok=True)
    if not args.prepare_only:  # fail before the slow preparation, not after
        B.tool("tippecanoe", args.tools_dir), B.tool("pmtiles", args.tools_dir)
    t_all = time.time()
    results, skipped, meta = {}, [], {}
    for name in args.layers:
        t0 = time.time()
        perm = tile_permission(TILESETS[name])
        maxz = max_zoom_for(perm, NORMAL_MAX_ZOOM.get(name, DEFAULT_MAX_ZOOM))
        log(f"{name}: permission {perm} -> max zoom {maxz}")
        if maxz is None:
            log(f"{name}: licence allows no tiles -- skipped")
            skipped.append(name)
            continue
        data = layer_features(name, args, maxz, is_capped(perm))
        if data is None:
            msg = (f"{name}: no input ({args.shipping_cells} -- run python -m pipeline.v2.build.grid with "
                   "SHIPPING=1 first)" if name == "shipping" else f"{name}: no curated input in {args.curated_dir}")
            if args.strict:
                sys.exit(msg)
            log(msg + " -- skipped")
            skipped.append(name)
            continue
        geoms, props, tcz, tcmin, n_markers = data
        src = args.work_dir / f"{name}.geojsonl"
        n = B.write_geojsonseq(src, geoms, props, tcz, tcmin) - n_markers
        t1 = time.time()
        info = {"input_features": n, "markers": n_markers, "permission": perm, "maxzoom": maxz,
                "capped": is_capped(perm), "datasets": list(TILESETS[name]), "prep_s": round(t1 - t0, 1)}
        if args.prepare_only:
            info["geojsonl_bytes"] = src.stat().st_size
            results[name] = info
            log(f"{name}: {n} features (+{n_markers} markers) -> {src} ({info['geojsonl_bytes'] / 1e6:.1f} MB)")
            continue
        out = args.out_dir / f"{name}.pmtiles"
        run_tippecanoe(name, maxz, src, out, args.work_dir, args.tools_dir)
        if not args.keep_intermediate:
            src.unlink()
        info.update(B.pmtiles_summary(out, args.tools_dir), tile_s=round(time.time() - t1, 1))
        results[name] = info
        meta[name] = {"maxzoom": maxz, "permission": perm, "capped": info["capped"],
                      "datasets": info["datasets"], "bytes": info["bytes"]}
        log(f"{name}: {info['bytes'] / 1e6:.1f} MB z{info['minzoom']}-{info['maxzoom']} fields={info['fields']}")

    report = {"layers": results, "skipped": skipped, "seconds": round(time.time() - t_all, 1), **args.report}
    (args.work_dir / "report.json").write_text(json.dumps(report, indent=2))
    if not args.prepare_only and results:
        man = write_manifest(args.release_dir, args.out_dir, meta)
        log(f"{args.release_dir / 'manifest.json'}: tiles = {man['tiles']}")
    print(f"\nv2 tiles: built {sorted(results) or 'none'}; skipped {skipped or 'none'}"
          f"{' (prepare only)' if args.prepare_only else ''}")
    print(f"report: {args.work_dir / 'report.json'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

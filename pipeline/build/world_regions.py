"""Build frontend/public/geo/world-regions.geojson: continent and ocean outlines with a label
point each, for the "World regions" map layer (Layers tab). Display only: no statistics use it
(the searchable regions are the UN M49 / IHO places in places.parquet).

Sources (Natural Earth, public domain, downloaded to $GDSC_BUILD_DIR/raw/ if missing):
  continents  ne_10m_admin_0_countries, dissolved by CONTINENT ("Seven seas" dropped)
  oceans      ne_10m_geography_marine_polys, featurecla "ocean", dissolved by name_en
              (North and South Atlantic -> Atlantic Ocean, same for the Pacific)

Output features: {kind: "continent" | "ocean", name} with a (Multi)Polygon, simplified to
~0.2 deg without islands under 1 deg²; and {kind: "label", region: "continent" | "ocean", name} points inside each region.
Shipped with the app like country-labels.geojson, so mock and real data show the same layer.

Run: uv run --project pipeline python -m pipeline.build.world_regions
"""
from __future__ import annotations

import argparse
import json
import shutil
import urllib.request
import zipfile
from pathlib import Path

import geopandas as gpd
import shapely
from shapely.geometry import MultiPolygon, mapping
from shapely.ops import polylabel

from pipeline.adapters import common as C

NE = "https://naciscdn.org/naturalearth/10m"
SOURCES = {
    "ne_10m_admin_0_countries": f"{NE}/cultural/ne_10m_admin_0_countries.zip",
    "ne_10m_geography_marine_polys": f"{NE}/physical/ne_10m_geography_marine_polys.zip",
}
OUT = C.REPO_ROOT / "frontend" / "public" / "geo" / "world-regions.geojson"
SIMPLIFY_DEG = 0.2
# Outlines only: islands under this (deg², ~12,000 km² at the equator) add bytes, not shape.
MIN_PART_DEG2 = 1.0
# Hand-placed labels where the inside-most point reads wrong: Natural Earth puts all of Russia
# in Europe (its point lands in Siberia), Antarctica's sits on the pole, and the oceans read
# best in their open middle.
LABEL_AT = {"Europe": (15.0, 50.0), "Antarctica": (0.0, -78.0), "Atlantic Ocean": (-35.0, 20.0),
            "Pacific Ocean": (-150.0, 5.0), "Indian Ocean": (78.0, -15.0), "Arctic Ocean": (10.0, 84.0)}


def ensure(name: str, raw: Path) -> Path:
    shp = raw / name / f"{name}.shp"
    if shp.exists():
        return shp
    raw.mkdir(parents=True, exist_ok=True)
    z = raw / f"{name}.zip"
    if not z.exists():
        req = urllib.request.Request(SOURCES[name], headers={"User-Agent": "gdsc2026-pipeline"})
        with urllib.request.urlopen(req, timeout=120) as r, open(z, "wb") as f:
            shutil.copyfileobj(r, f)
    with zipfile.ZipFile(z) as zf:
        zf.extractall(raw / name)
    return shp


def _round(geom: dict, nd: int = 2) -> dict:
    def r(c):
        return [r(x) for x in c] if isinstance(c[0], (list, tuple)) else [round(c[0], nd), round(c[1], nd)]
    return {"type": geom["type"], "coordinates": r(geom["coordinates"])}


def regions(raw: Path) -> list[tuple[str, str, shapely.Geometry]]:
    land = gpd.read_file(ensure("ne_10m_admin_0_countries", raw), columns=["CONTINENT"])
    land = land[~land["CONTINENT"].str.startswith("Seven seas")]
    sea = gpd.read_file(ensure("ne_10m_geography_marine_polys", raw), columns=["featurecla", "name_en"])
    sea = sea[sea["featurecla"] == "ocean"]
    out = []
    for kind, df, col in (("continent", land, "CONTINENT"), ("ocean", sea, "name_en")):
        for name, grp in df.groupby(col):
            g = shapely.make_valid(shapely.union_all(grp.geometry.values))
            g = shapely.simplify(g, SIMPLIFY_DEG, preserve_topology=True)
            parts = [p for p in getattr(g, "geoms", [g]) if p.geom_type == "Polygon" and p.area >= MIN_PART_DEG2]
            g = MultiPolygon(parts) if len(parts) > 1 else parts[0]
            out.append((kind, str(name), g))
    return out


def label_point(name: str, g: shapely.Geometry) -> tuple[float, float]:
    if name in LABEL_AT:
        return LABEL_AT[name]
    parts = list(getattr(g, "geoms", [g]))
    big = max(parts, key=lambda p: p.area)  # e.g. Australia for Oceania, the North Pacific part
    p = polylabel(big, tolerance=0.5)
    return round(p.x, 2), round(p.y, 2)


def build(raw: Path, out: Path = OUT) -> dict:
    feats = []
    for kind, name, g in regions(raw):
        feats.append({"type": "Feature", "properties": {"kind": kind, "name": name}, "geometry": _round(mapping(g))})
        x, y = label_point(name, g)
        feats.append({"type": "Feature", "properties": {"kind": "label", "region": kind, "name": name},
                      "geometry": {"type": "Point", "coordinates": [x, y]}})
    fc = {"type": "FeatureCollection",
          "source": "Natural Earth 1:10m admin-0 countries and marine polygons (public domain)",
          "features": feats}
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(fc, separators=(",", ":")), encoding="utf-8")
    return fc


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--raw-dir", type=Path, default=C.build_dir() / "raw")
    ap.add_argument("--out", type=Path, default=OUT)
    a = ap.parse_args()
    fc = build(a.raw_dir, a.out)
    names = [f["properties"]["name"] for f in fc["features"] if f["properties"]["kind"] != "label"]
    print(f"{a.out}: {len(names)} regions ({', '.join(names)}), {a.out.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()

"""A tiny synthetic world for the v2 build steps (no raw data needed).

Two atomic units on the equator: unit 1 = the EEZ of Fiji (x 0..2), unit 2 = high seas
(x 2..4), both y 0..2. v1 layers: one designated MPA (0..1 x 0..1), MPAtlas fully protected
(0..0.5 x 0..0.5), one EBSA (0.5..3 x 0.5..1.5). v2: two seamounts, one ISA crust block and
one APEI on the high seas, three vents, MEOW (unit 1) and PPOW (unit 2), one reef polygon and
one reef point, two ports.

`make_world(tmp_path, monkeypatch)` writes it all, runs the v1 faces build and returns the paths.
"""
from __future__ import annotations

import json
from pathlib import Path

import geopandas as gpd
import pandas as pd
from shapely.geometry import MultiPolygon, Point, box

from pipeline.adapters import common as C


def _curated(path: Path, dataset_id: str, rows: list[dict]) -> None:
    recs = []
    for i, r in enumerate(rows):
        g = r["geometry"]
        if g.geom_type == "Polygon":
            g = MultiPolygon([g])
        recs.append({
            "feature_id": r.get("feature_id", f"{dataset_id}:{i}"), "dataset_id": dataset_id,
            "source_id": str(i), "name": r.get("name", f"{dataset_id} {i}"), "category": r.get("category", "x"),
            "status": "x", "designation": "x", "iso3": r.get("iso3", []), "protection_level": None,
            "valid_from": None, "layer_id": r.get("layer_id"), "geometry_kind": r.get("kind", "polygon"),
            "attrs": json.dumps(r.get("attrs", {})), "geometry": g,
        })
    path.parent.mkdir(parents=True, exist_ok=True)
    gpd.GeoDataFrame(pd.DataFrame(recs), geometry="geometry", crs="EPSG:4326").to_parquet(path)


def make_world(tmp_path: Path, monkeypatch) -> dict:
    build, release = tmp_path / "build", tmp_path / "release"
    monkeypatch.setenv("GDSC_BUILD_DIR", str(build))
    monkeypatch.setenv("GDSC_RELEASE_DIR", str(release))
    cur, work = build / "curated", build / "faces-work"
    cur.mkdir(parents=True)
    units = [box(0, 0, 2, 2), box(2, 0, 4, 2)]
    gpd.GeoDataFrame({
        "unit_id": [1, 2], "eez_mrgid": [8325, None], "territories": [["FJI"], []], "sovereigns": [["FJI"], []],
        "is_high_seas": [False, True], "area_km2": [C.geodesic_area_km2(g) for g in units]},
        geometry=units, crs="EPSG:4326").to_parquet(cur / "eez.parquet")
    _curated(cur / "wdpa-mpa.parquet", "wdpa-mpa", [{"geometry": box(0, 0, 1, 1), "layer_id": "wdpa.mpa.designated"}])
    _curated(cur / "mpatlas.parquet", "mpatlas", [{"geometry": box(0, 0, 0.5, 0.5), "layer_id": "mpatlas.full"}])
    _curated(cur / "ebsa.parquet", "ebsa", [{"geometry": box(0.5, 0.5, 3, 1.5), "layer_id": "ebsa"}])
    from pipeline.build import faces
    faces.build(cur, release, work, workers=1, release_id="test.1")

    v2 = build / "v2" / "curated"
    _curated(v2 / "seamounts.parquet", "seamounts", [
        {"feature_id": "seamounts:S1", "geometry": box(0.8, 0.8, 1.2, 1.2), "layer_id": "seamounts",
         "attrs": {"height_m": 1500, "peak_depth_m": 900}},
        {"feature_id": "seamounts:S2", "geometry": box(3.0, 0.2, 3.5, 0.7), "layer_id": "seamounts",
         "attrs": {"height_m": 3000, "peak_depth_m": 150}}])
    _curated(v2 / "isa-crusts.parquet", "isa-crusts", [{"geometry": box(3.2, 0.2, 3.8, 0.6), "layer_id": "isa.crusts"}])
    _curated(v2 / "isa-apei.parquet", "isa-apei", [{"geometry": box(2.0, 1.6, 4.0, 2.0), "layer_id": "isa.apei"}])
    _curated(v2 / "vents.parquet", "vents", [
        {"feature_id": "vents:in-mpa", "geometry": Point(0.5, 0.25), "kind": "point", "attrs": {"activity": "active, confirmed"}},
        {"feature_id": "vents:in-isa", "geometry": Point(3.3, 0.3), "kind": "point", "attrs": {"activity": "inactive"}},
        {"feature_id": "vents:open", "geometry": Point(1.5, 1.8), "kind": "point", "attrs": {"activity": "active, inferred"}}])
    _curated(v2 / "meow-ppow.parquet", "meow-ppow", [
        {"feature_id": "meow-ppow:1", "name": "Fiji Islands", "geometry": box(-1, -1, 2, 3), "attrs": {"type": "MEOW"}},
        {"feature_id": "meow-ppow:2", "name": "Equatorial Pacific", "geometry": box(2, -1, 5, 3), "attrs": {"type": "PPOW"}}])
    gdf = gpd.read_parquet(v2 / "meow-ppow.parquet")
    gdf["source_id"] = ["1", "2"]
    gdf.to_parquet(v2 / "meow-ppow.parquet")
    _curated(v2 / "coral-reefs.parquet", "coral-reefs", [
        {"geometry": box(0.1, 0.1, 0.3, 0.3)},          # inside the MPA and MPAtlas full
        {"geometry": box(1.5, 0.1, 1.7, 0.3)},          # unprotected
        {"geometry": Point(0.6, 0.6), "kind": "point"}])
    _curated(v2 / "ports.parquet", "ports", [{"geometry": Point(0.05, 1.05), "kind": "point"},
                                            {"geometry": Point(-5, -5), "kind": "point"}])  # far from any sea
    return {"build": build, "release": release, "curated": cur, "work": work, "v2_curated": v2}

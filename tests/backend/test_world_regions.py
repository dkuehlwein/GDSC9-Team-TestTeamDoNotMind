"""World regions map layer (eval 2026-12-02 #10): the shipped GeoJSON and the map link key."""
from __future__ import annotations

import json
from pathlib import Path

GEO = Path(__file__).resolve().parents[2] / "frontend" / "public" / "geo" / "world-regions.geojson"
CONTINENTS = {"Africa", "Antarctica", "Asia", "Europe", "North America", "Oceania", "South America"}
OCEANS = {"Arctic Ocean", "Atlantic Ocean", "Indian Ocean", "Pacific Ocean", "Southern Ocean"}


def test_world_regions_file():
    """pipeline/build/world_regions.py output: 7 continents and 5 oceans, one label point each, small."""
    fc = json.loads(GEO.read_text(encoding="utf-8"))
    feats = fc["features"]
    shapes = {(f["properties"]["kind"], f["properties"]["name"]) for f in feats if f["properties"]["kind"] != "label"}
    assert shapes == {("continent", n) for n in CONTINENTS} | {("ocean", n) for n in OCEANS}
    labels = [f for f in feats if f["properties"]["kind"] == "label"]
    assert {(f["properties"]["region"], f["properties"]["name"]) for f in labels} == shapes
    for f in labels:
        lon, lat = f["geometry"]["coordinates"]
        assert -180 <= lon <= 180 and -90 <= lat <= 90
    for f in feats:
        if f["properties"]["kind"] != "label":
            assert f["geometry"]["type"] in ("Polygon", "MultiPolygon")
    assert GEO.stat().st_size < 250_000  # loaded by the browser when the layer is turned on


def test_map_link_world_regions(client):
    r = client.get("/api/map-link", params=[("layers", "ebsa"), ("layers", "world-regions")])
    assert r.json()["url"] == "/?layers=ebsa,world-regions"

"""v2 map tiles (pipeline/tiles/build_tiles_v2.py): licence-aware zoom, tile properties,
shipping classes, skip rules and the v2 manifest. No tippecanoe needed."""
import json

import numpy as np
import pandas as pd
import pytest

pytest.importorskip("geopandas")
from pipeline.tiles import build_tiles_v2 as T  # noqa: E402
from pipeline.v2 import common as V  # noqa: E402


# ------------------------------------------------------------------ zoom from permissions
def test_permission_comes_from_the_licence_matrix():
    for name, ids in T.TILESETS.items():
        assert all(d in V.LICENCES for d in ids), name
        perm = T.tile_permission(ids)
        assert perm == T.tile_permission(ids, V.LICENCES)
        expected = T.max_zoom_for(perm, T.NORMAL_MAX_ZOOM.get(name, T.DEFAULT_MAX_ZOOM))
        if perm == "allowed":
            assert expected == T.NORMAL_MAX_ZOOM.get(name, T.DEFAULT_MAX_ZOOM)
        else:
            assert expected == V.TILE_CAP_ZOOM


def test_strictest_permission_wins():
    lic = {"a": {"tiles": "allowed"}, "b": {"tiles": "capped"}, "c": {"tiles": "check"},
           "d": {"tiles": "n/a"}, "e": {"tiles": "something new"}}
    assert T.tile_permission(["a"], lic) == "allowed"
    assert T.tile_permission(["a", "b"], lic) == "capped"
    assert T.tile_permission(["a", "b", "c"], lic) == "check"
    assert T.tile_permission(["a", "d"], lic) == "n/a"
    assert T.max_zoom_for(T.tile_permission(["a", "e"], lic)) == V.TILE_CAP_ZOOM  # unknown = capped


def test_max_zoom_for_each_permission():
    assert T.max_zoom_for("allowed") == 10
    assert T.max_zoom_for("allowed", normal=7) == 7
    for p in ("capped", "check", "capped_or_check"):
        assert T.max_zoom_for(p) == V.TILE_CAP_ZOOM == 6
        assert T.is_capped(p)
    assert T.max_zoom_for("capped", normal=4) == 4
    assert T.max_zoom_for("n/a") is None and T.max_zoom_for("blocked") is None
    assert not T.is_capped("allowed")


def test_isa_tileset_is_capped_while_any_member_is_unconfirmed():
    lic = {d: dict(V.LICENCES[d]) for d in T.TILESETS["isa"]}
    for d in lic:
        lic[d]["tiles"] = "allowed"
    assert T.tile_permission(T.TILESETS["isa"], lic) == "allowed"
    lic["isa-crusts"]["tiles"] = "check"
    assert T.max_zoom_for(T.tile_permission(T.TILESETS["isa"], lic)) == 6


def test_generalise_tolerance_is_half_a_pixel():
    assert T.generalise_tolerance(6) == pytest.approx(360 / (64 * 512) / 2)
    assert T.generalise_tolerance(7) == pytest.approx(T.generalise_tolerance(6) / 2)


# ------------------------------------------------------------------ properties
def _rows(**cols):
    return pd.DataFrame(cols)


def test_props_are_minimal_and_ordered():
    for name in T.TILESETS:
        assert T.PROPS[name], name
    df = _rows(feature_id=["seamounts:S1"], name=["Seamount S1"], dataset_id=["seamounts"],
               attrs=[json.dumps({"height_m": 3521, "peak_depth_m": 458, "source_area_km2": 1.0})])
    p = T.tile_props("seamounts", df)
    assert list(p.columns) == ["feature_id", "name", "peak_depth_m", "height_m"]
    assert p.iloc[0].to_dict() == {"feature_id": "seamounts:S1", "name": "Seamount S1",
                                   "peak_depth_m": 458, "height_m": 3521}


def test_vent_active_flag():
    df = _rows(feature_id=["vents:a", "vents:b", "vents:c"], name=["A", "B", "C"],
               status=["active, confirmed", "active, inferred", "inactive"])
    p = T.tile_props("vents", df)
    assert list(p.columns) == ["feature_id", "name", "active"]
    assert p["active"].tolist() == [True, True, False]


def test_isa_props_keep_layer_id_contractor_and_type():
    df = _rows(feature_id=["isa-nodules:1", "isa-crusts:2"], dataset_id=["isa-nodules", "isa-crusts"],
               layer_id=["isa.nodules", None],
               attrs=[json.dumps({"contractor": "X", "type_of_area": "Exploration Area"}), None])
    p = T.tile_props("isa", df)
    assert list(p.columns) == ["feature_id", "layer_id", "contractor", "type"]
    assert p["layer_id"].tolist() == ["isa.nodules", "isa.crusts"]
    assert p["contractor"][0] == "X" and pd.isna(p["contractor"][1])  # missing -> omitted in the tile
    assert p["type"][0] == "Exploration Area" and pd.isna(p["type"][1])


def test_meow_kind_and_ports_iso3():
    m = T.tile_props("meow-ppow", _rows(feature_id=["meow-ppow:1"], name=["Laptev Sea"],
                                        attrs=['{"type": "MEOW", "realm": "Arctic"}']))
    assert m.iloc[0].to_dict() == {"feature_id": "meow-ppow:1", "name": "Laptev Sea", "kind": "MEOW"}
    p = T.tile_props("ports", _rows(feature_id=["ports:1", "ports:2"], name=["A", "B"],
                                    iso3=[np.array(["RUS"]), np.array([], dtype=object)]))
    assert p["iso3"][0] == "RUS" and pd.isna(p["iso3"][1])
    c = T.tile_props("coral-reefs", _rows(feature_id=["coral-reefs:py1"], name=["Coral reef py1"]))
    assert list(c.columns) == ["feature_id"]


# ------------------------------------------------------------------ shipping classes
def test_shipping_breaks_are_quintiles_of_cells_with_traffic():
    d = np.concatenate([np.arange(1, 101, dtype=float), [0.0, np.nan]])
    br = T.shipping_breaks(d)
    assert br == pytest.approx(list(np.quantile(np.arange(1, 101), [0.2, 0.4, 0.6, 0.8])))
    lv = T.shipping_class(np.arange(1, 101, dtype=float), br)
    assert lv.min() == 0 and lv.max() == 4
    assert np.bincount(lv).tolist() == [20, 20, 20, 20, 20]
    assert T.shipping_breaks(np.array([0.0])) == [0.0] * 4


def test_shipping_layer_from_grid_cells(tmp_path):
    rng = np.random.default_rng(1)
    ix, iy = np.meshgrid(np.arange(1800, 1808), np.arange(900, 908))
    cells = pd.DataFrame({"ix": ix.ravel(), "iy": iy.ravel(),
                          "per_year": rng.uniform(1, 1000, ix.size), "sea_km2": 120.0})
    cells.to_parquet(tmp_path / "shipping_cells.parquet")
    assert T.main(["--layers", "shipping", "--shipping-cells", str(tmp_path / "shipping_cells.parquet"),
                   "--work-dir", str(tmp_path / "w"), "--release-dir", str(tmp_path / "rel"),
                   "--prepare-only"]) == 0
    report = json.loads((tmp_path / "w" / "report.json").read_text())
    assert report["layers"]["shipping"]["maxzoom"] == 7
    assert len(report["shipping"]["class_breaks"]) == 4
    lines = (tmp_path / "w" / "shipping.geojsonl").read_text().splitlines()
    lvs = {json.loads(line)["properties"]["lv"] for line in lines}
    assert lvs <= {0, 1, 2, 3, 4} and len(lvs) > 1


def test_missing_inputs_skip_cleanly(tmp_path):
    argv = ["--work-dir", str(tmp_path / "w"), "--release-dir", str(tmp_path / "rel"),
            "--curated-dir", str(tmp_path / "none"), "--shipping-cells", str(tmp_path / "none.parquet"),
            "--prepare-only"]
    assert T.main(argv) == 0
    report = json.loads((tmp_path / "w" / "report.json").read_text())
    assert sorted(report["skipped"]) == sorted(T.TILESETS) and report["layers"] == {}
    assert not (tmp_path / "rel" / "manifest.json").exists()
    with pytest.raises(SystemExit) as e:
        T.main(argv[:-1] + ["--layers", "shipping", "--strict", "--prepare-only"])
    assert "pipeline.v2.build.grid" in str(e.value)


# ------------------------------------------------------------------ manifest
def test_manifest_lists_every_built_tile_and_keeps_other_keys(tmp_path):
    rel, out = tmp_path / "v2", tmp_path / "v2" / "tiles"
    out.mkdir(parents=True)
    (rel / "manifest.json").write_text(json.dumps({"release": "x", "tiles": ["gone"]}))
    for n in ("ports", "vents"):
        (out / f"{n}.pmtiles").write_bytes(b"PMTiles")
    man = T.write_manifest(rel, out, {"vents": {"maxzoom": 6, "permission": "check"}})
    assert man["release"] == "x"
    assert man["tiles"] == ["ports", "vents"]
    assert man["tiles_meta"]["vents"]["maxzoom"] == 6
    assert json.loads((rel / "manifest.json").read_text())["tiles"] == ["ports", "vents"]

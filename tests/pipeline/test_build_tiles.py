"""build_tiles: a missing faces_geom.parquet skips the overlap layer like a missing curated input."""
import json

import pytest

pytest.importorskip("geopandas")
from pipeline.tiles import build_tiles  # noqa: E402


def _args(tmp_path, *extra):
    return ["--layers", "overlap", "--faces-geom", str(tmp_path / "missing.parquet"),
            "--work-dir", str(tmp_path / "work"), "--release-dir", str(tmp_path / "release"), *extra]


def test_overlap_skipped_without_faces_geom(tmp_path):
    assert build_tiles.main(_args(tmp_path)) == 0
    report = json.loads((tmp_path / "work" / "report.json").read_text())
    assert report["skipped"] == ["overlap"] and report["layers"] == {}


def test_overlap_strict_fails_with_a_clear_message(tmp_path):
    with pytest.raises(SystemExit) as e:
        build_tiles.main(_args(tmp_path, "--strict"))
    assert "pipeline.build.faces" in str(e.value)


def test_gfw_skipped_without_pressure_cells(tmp_path):
    args = ["--layers", "gfw", "--gfw-cells", str(tmp_path / "missing.parquet"),
            "--work-dir", str(tmp_path / "work"), "--release-dir", str(tmp_path / "release")]
    assert build_tiles.main(args) == 0
    assert json.loads((tmp_path / "work" / "report.json").read_text())["skipped"] == ["gfw"]


def _gfw_args(tmp_path, cells_df):
    cells = tmp_path / "cells.parquet"
    cells_df.to_parquet(cells)
    meta = tmp_path / "meta.json"
    meta.write_text(json.dumps({"window": [2020, 2024],
                                "level_thresholds": {"medium": 0.5, "high": 1.0, "very_high": 2.0}}))
    return build_tiles.parse_args(["--layers", "gfw", "--gfw-cells", str(cells), "--pressure-meta", str(meta),
                                   "--work-dir", str(tmp_path / "work"), "--release-dir", str(tmp_path)])


def test_gfw_squares_levels_and_zooms(tmp_path):
    import pandas as pd

    # Two touching 0.1 degree cells in one 0.4 / 0.2 degree square: 10 h over 10 km2 and 30 h
    # over 30 km2, so 1.0 h/km2 (>= high) everywhere.
    a = _gfw_args(tmp_path, pd.DataFrame({"ix": [1800, 1801], "iy": [900, 900], "fishing_hours": [10.0, 30.0],
                                          "sea_km2": [10.0, 30.0]}))
    geoms, props, zmax, zmin = build_tiles.layer_gfw(a)
    # One polygon per zoom band: the coarse square, and the two source cells merged.
    assert len(geoms) == 3
    assert list(zmin) == [0, 2, 3]
    assert list(zmax[:2]) == [1, 2] and zmax[2] != zmax[2]  # NaN = no max zoom
    assert list(props.columns) == ["lv"] and list(props.lv) == [2, 2, 2]
    assert tuple(round(v, 6) for v in geoms[0].bounds) == (0.0, 0.0, 0.4, 0.4)
    assert tuple(round(v, 6) for v in geoms[1].bounds) == (0.0, 0.0, 0.2, 0.2)
    assert tuple(round(v, 6) for v in geoms[2].bounds) == (0.0, 0.0, 0.2, 0.1)
    assert build_tiles.gfw_level(pd.Series([0.0, 0.49, 0.5, 1.99, 2.0, 50]).to_numpy(), json.loads(
        (tmp_path / "meta.json").read_text())["level_thresholds"]).tolist() == [0, 0, 1, 2, 3, 3]


def test_gfw_source_cells_from_z3_keep_their_own_level(tmp_path):
    """The map is as sharp as the 0.1 degree data from z3: merging only joins touching cells of
    the same level, so each cell's area ends up under its own level and nothing else."""
    import numpy as np
    import pandas as pd
    import shapely

    rng = np.random.default_rng(7)
    ix, iy = np.meshgrid(np.arange(1800, 1830), np.arange(900, 920))
    ix, iy = ix.ravel(), iy.ravel()
    fi = rng.choice([0.1, 0.7, 1.5, 3.0], size=len(ix))  # one value per level
    a = _gfw_args(tmp_path, pd.DataFrame({"ix": ix, "iy": iy, "fishing_hours": fi, "sea_km2": 1.0}))
    geoms, props, zmax, zmin = build_tiles.layer_gfw(a)
    fine = zmin == 3
    want = build_tiles.gfw_level(fi, {"medium": 0.5, "high": 1.0, "very_high": 2.0})
    for level in range(4):
        got = shapely.union_all(geoms[fine & (props.lv.to_numpy() == level)])
        cells = shapely.union_all(shapely.box(ix[want == level] * 0.1 - 180, iy[want == level] * 0.1 - 90,
                                              (ix[want == level] + 1) * 0.1 - 180, (iy[want == level] + 1) * 0.1 - 90))
        assert got.symmetric_difference(cells).area < 1e-9
        # Same-level pieces never share an edge (MapLibre's globe draws cracks along those):
        # their outlines add up to the outline of their union.
        pieces = geoms[fine & (props.lv.to_numpy() == level)]
        assert abs(sum(p.boundary.length for p in pieces) - got.boundary.length) < 1e-9

"""Tests for the v2 datasets (pipeline/v2, pipeline.build.faces --add-layer). Run from solution/:

    uv run --project pipeline pytest tests/pipeline/test_v2.py -q

Synthetic tests use the tiny world in v2_world.py; the "real" tests read resources/<dataset>/
and are skipped when those folders are absent; the release tests check release/v2/ if built.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from pipeline.adapters import common as C
from pipeline.v2 import common as V

REPO = Path(__file__).resolve().parents[2]
RELEASE = REPO / "release"
RAW = V.raw_dir()


def needs(folder: str):
    return pytest.mark.skipif(not (RAW / folder).is_dir(), reason=f"resources/{folder} not available")


# ---------------------------------------------------------------------------------------
# v1 stays untouched
# ---------------------------------------------------------------------------------------
def test_v2_layers_never_enter_the_v1_registry():
    from pipeline.build.faces import LAYER_META, V2_LAYER_META
    assert not set(LAYER_META) & set(V2_LAYER_META)
    assert {m[1] for m in LAYER_META.values()} == {"protected", "important"}
    assert {m[1] for m in V2_LAYER_META.values()} <= {"use", "other_measure", "habitat"}


def test_v1_adapters_do_not_run_v2():
    from pipeline.adapters.__main__ import ADAPTERS
    from pipeline.v2.__main__ import ADAPTERS as V2
    assert not set(ADAPTERS) & set(V2)


def test_v2_writes_outside_the_v1_folders(tmp_path, monkeypatch):
    monkeypatch.setenv("GDSC_BUILD_DIR", str(tmp_path / "b"))
    monkeypatch.setenv("GDSC_RELEASE_DIR", str(tmp_path / "r"))
    assert V.curated_dir() == tmp_path / "b" / "v2" / "curated" != C.build_dir() / "curated"
    assert V.release_root() == tmp_path / "r" / "v2"


def test_v1_faces_build_refuses_v2_layers_and_add_layer_keeps_v1(tmp_path, monkeypatch):
    from tests.pipeline.v2_world import make_world
    w = make_world(tmp_path, monkeypatch)
    from pipeline.build import faces
    before = pd.read_parquet(w["release"] / "tables" / "faces.parquet")
    layers_before = (w["release"] / "layers.json").read_bytes()
    faces.add_layers(w["v2_curated"], w["release"] / "v2", w["work"], 1, "t.1", ["seamounts"])
    pd.testing.assert_frame_equal(before, pd.read_parquet(w["release"] / "tables" / "faces.parquet"))
    assert (w["release"] / "layers.json").read_bytes() == layers_before
    # A v2 curated file dropped into the v1 curated folder stops the v1 build (never split in silently).
    (w["curated"] / "seamounts.parquet").write_bytes((w["v2_curated"] / "seamounts.parquet").read_bytes())
    with pytest.raises(SystemExit, match="not in registry"):
        faces.build(w["curated"], w["release"], w["work"], workers=1, release_id="t.2")


# ---------------------------------------------------------------------------------------
# faces.py --add-layer (ADR 0013)
# ---------------------------------------------------------------------------------------
@pytest.fixture
def world(tmp_path, monkeypatch):
    from tests.pipeline.v2_world import make_world
    return make_world(tmp_path, monkeypatch)


def test_add_layer_pieces_add_up_to_v1_faces(world):
    from pipeline.build import faces
    faces.add_layers(world["v2_curated"], world["release"] / "v2", world["work"], 1, "t.1",
                     ["seamounts", "isa.crusts", "isa.apei"])
    f1 = pd.read_parquet(world["release"] / "tables" / "faces.parquet").set_index(["unit_id", "combo_id"]).area_km2
    f2 = pd.read_parquet(world["release"] / "v2" / "tables" / "faces_v2.parquet")
    s = f2.groupby(["unit_id", "combo_id"]).area_km2.sum().reindex(f1.index)
    np.testing.assert_allclose(s.to_numpy(), f1.to_numpy(), rtol=1e-9)
    combos = pd.read_parquet(world["release"] / "v2" / "tables" / "combos_v2.parquet")
    assert ["isa.crusts", "seamounts"] in [list(c) for c in combos.layers]
    layers = json.loads((world["release"] / "v2" / "layers.json").read_text())
    cat = {l["layer_id"]: l["category"] for l in layers["layers"]}
    assert cat["isa.apei"] == "other_measure" and cat["isa.crusts"] == "use" and cat["seamounts"] == "habitat"


def test_add_layer_is_incremental(world, capsys):
    from pipeline.build import faces
    faces.add_layers(world["v2_curated"], world["release"] / "v2", world["work"], 1, "t.1", ["seamounts"])
    faces.add_layers(world["v2_curated"], world["release"] / "v2", world["work"], 1, "t.1", ["seamounts", "isa.crusts"])
    assert "already split" in capsys.readouterr().out
    one = pd.read_parquet(world["release"] / "v2" / "tables" / "faces_v2.parquet")
    faces.add_layers(world["v2_curated"], world["release"] / "v2", world["work"], 1, "t.1", ["seamounts", "isa.crusts"],
                     rebuild=True)
    two = pd.read_parquet(world["release"] / "v2" / "tables" / "faces_v2.parquet")
    np.testing.assert_allclose(one.area_km2.sum(), two.area_km2.sum(), rtol=1e-9)
    assert len(one) == len(two)


def test_add_layer_refuses_unknown_layers(world):
    from pipeline.build import faces
    with pytest.raises(SystemExit):
        faces.add_layers(world["v2_curated"], world["release"] / "v2", world["work"], 1, "t.1", ["ebsa"])


# ---------------------------------------------------------------------------------------
# Deep-sea, bioregions, coral, grid on the tiny world
# ---------------------------------------------------------------------------------------
def test_seamount_and_vent_tables(world):
    from pipeline.v2.build import deepsea
    out = V.tables_dir()
    sm = deepsea.build_seamounts(world["curated"], world["v2_curated"], world["work"], out, 1).set_index("feature_id")
    assert sm.loc["seamounts:S1", "protected_share"] == pytest.approx(0.25, rel=1e-3)
    assert not sm.loc["seamounts:S1", "is_gap"] and sm.loc["seamounts:S2", "is_gap"]
    assert sm.loc["seamounts:S1", "important_km2"] == pytest.approx(sm.loc["seamounts:S1", "area_km2"])
    assert sm.loc["seamounts:S2", "isa_crusts_km2"] > 0 and sm.loc["seamounts:S2", "high_seas_km2"] == pytest.approx(
        sm.loc["seamounts:S2", "area_km2"])
    assert list(sm.loc["seamounts:S1", "iso3"]) == ["FJI"] and list(sm.loc["seamounts:S2", "unit_ids"]) == [2]
    assert np.isnan(sm.loc["seamounts:S1", "fishing_hours"])  # no GFW cells: null, never 0
    v = deepsea.build_vents(world["curated"], world["v2_curated"], world["work"], out).set_index("feature_id")
    assert v.loc["vents:in-mpa", "in_protected"] and v.loc["vents:in-mpa", "in_highly_protected"]
    assert v.loc["vents:in-isa", "in_isa_contract"] and v.loc["vents:in-isa", "isa_dataset_id"] == "isa-crusts"
    assert v.loc["vents:in-isa", "is_high_seas"] and not v.loc["vents:open", "in_protected"]


def test_bioregion_faces_cover_the_units(world):
    from pipeline.v2.build import bioregions
    bf = bioregions.build(world["work"], 1)
    f1 = pd.read_parquet(world["release"] / "tables" / "faces.parquet")
    np.testing.assert_allclose(bf.area_km2.sum(), f1.area_km2.sum(), rtol=1e-9)
    assert set(bf[bf.unit_id == 1].bioregion_id) == {1} and set(bf[bf.unit_id == 2].bioregion_id) == {2}
    places = pd.read_parquet(V.tables_dir() / "places_v2.parquet")
    assert set(places.kind) == {"bioregion"} and places.place_id.is_unique
    q = json.loads((V.release_root() / "quality" / "bioregion_faces.json").read_text())
    assert q["uncovered_share_world"] == pytest.approx(0.0, abs=1e-9)


def test_coral_per_unit(world):
    from pipeline.v2.build import coral
    df = coral.build(world["curated"], world["work"], 1).set_index("unit_id")
    assert df.loc[1, "coral_protected_km2"] == pytest.approx(df.loc[1, "coral_km2"] / 2, rel=1e-3)
    assert df.loc[1, "coral_highly_protected_km2"] == pytest.approx(df.loc[1, "coral_protected_km2"], rel=1e-6)
    assert df.loc[1, "coral_points"] == 1 and df.loc[1, "coral_points_protected"] == 1


def test_port_distance_is_over_water(world):
    from pipeline.v2.build import grid
    meta = grid.build(world["work"], 1)
    pd_ = meta["port_distance"]
    assert pd_["ports_not_near_sea"] == 1 and pd_["unreachable_cells"] == 0
    assert meta["shipping"]["status"] == "not_built"
    pf = pd.read_parquet(V.tables_dir() / "port_distance_faces.parquet")
    hs = pf[pf.unit_id == 2]
    assert (hs.dist_min_km > 200).all()  # the high-seas unit starts 2 degrees east of the port
    # the grid's sea area is the faces' area to within the planar-cell approximation
    f1 = pd.read_parquet(world["release"] / "tables" / "faces.parquet")
    assert pf.area_km2.sum() == pytest.approx(f1.area_km2.sum(), rel=0.01)


def test_sea_graph_wraps_the_antimeridian():
    from pipeline.v2.build import grid
    ix, iy = np.array([3599, 0]), np.array([900, 900])
    g, _ = grid.sea_graph(ix, iy)
    assert g[0, 1] == pytest.approx(11.1, rel=0.01)


def test_shipping_pixels_go_to_the_cell_of_their_centre(tmp_path):
    rasterio = pytest.importorskip("rasterio")
    from rasterio.transform import from_origin
    from pipeline.v2.adapters import shipping as S
    a = np.zeros((40, 40), dtype="int32")
    a[0, 0], a[0, 3], a[39, 39], a[5, 5] = 5, 7, 3, 2147483647  # col 0-2 centres lie west of -180
    p = tmp_path / "t.tif"
    with rasterio.open(p, "w", driver="GTiff", width=40, height=40, count=1, dtype="int32", crs="EPSG:4326",
                       transform=from_origin(-180.0128, 85.0, 0.005, 0.005), nodata=2147483647) as r:
        r.write(a, 1)
    cells = S.aggregate(p, rows_per_read=7).set_index(["ix", "iy"])
    assert cells.loc[(3599, 1749), "ais_positions"] == 5  # centre at -180.0103 wraps east
    assert cells.loc[(0, 1749), "ais_positions"] == 7 and cells.loc[(1, 1748), "ais_positions"] == 3
    assert cells.ais_positions.sum() == 15  # nodata left out


# ---------------------------------------------------------------------------------------
# Context (country) values
# ---------------------------------------------------------------------------------------
def test_context_rules(tmp_path, monkeypatch):
    monkeypatch.setenv("GDSC_RELEASE_DIR", str(tmp_path))
    from pipeline.v2.adapters._tabular import metric, write_values
    from pipeline.v2.build import context
    (tmp_path / "tables").mkdir()
    pd.DataFrame({"place_id": ["country:FRA", "country:PYF", "eez:8325", "highseas:x", "iho:x"],
                  "kind": ["country", "territory", "eez", "highseas", "iho"],
                  "name": list("abcde"), "iso3": ["FRA", "PYF", "FJI", None, None]}).to_parquet(
        tmp_path / "tables" / "places.parquet")
    pd.DataFrame({"unit_id": [1, 2], "territories": [["PYF"], ["FRA"]], "sovereigns": [["FRA"], ["FRA"]]}).to_parquet(
        tmp_path / "tables" / "units.parquet")
    write_values("wgi", pd.DataFrame({"metric_id": "wgi.rl", "scope": "country", "key": ["FRA", "FRA", "FJI"],
                                      "year": [2024, 2025, 2025], "period": ["2024", "2025", "2025"],
                                      "value": [1.0, 1.2, -0.1], "se": 0.2}))
    write_values("dark-sar", pd.DataFrame({"metric_id": "dark.dark_fleet_share", "scope": "eez", "key": ["8325"],
                                           "year": [2025], "period": ["2025"], "value": [0.4]}))
    V.write_json(tmp_path / "v2" / "metrics.json", {"metrics": [
        metric("wgi.rl", "wgi", "governance", "Rule of Law", "est", "higher_is_better", "country", "x"),
        metric("dark.dark_fleet_share", "dark-sar", "governance", "dark", "share", "higher_is_worse", "eez", "x")]})
    out = context.build(tmp_path)
    r = {(a, b): row for a, b, row in zip(out.place_id, out.metric_id, out.to_dict("records"))}
    assert r[("country:FRA", "wgi.rl")]["value"] == 1.2 and r[("country:FRA", "wgi.rl")]["year"] == 2025
    assert r[("country:PYF", "wgi.rl")]["inherited_from_sovereign"] and r[("country:PYF", "wgi.rl")]["value"] == 1.2
    hs = r[("highseas:x", "wgi.rl")]
    assert hs["status"] == "not_applicable" and np.isnan(hs["value"])  # never 0
    assert r[("eez:8325", "dark.dark_fleet_share")]["value"] == 0.4
    assert ("country:FRA", "dark.dark_fleet_share") not in r and not out.place_id.str.startswith("iho:").any()
    assert r[("country:FRA", "wgi.rl")]["percentile"] == 100.0


def test_country_names_to_iso3():
    assert V.iso3_for_name("Korea (North)") == "PRK" and V.iso3_for_name("Korea (Rep. South)") == "KOR"
    assert V.iso3_for_name("Bolivia (Plurinational State of)") == "BOL"
    assert V.iso3_for_name("Côte d'Ivoire") == "CIV" and V.iso3_for_name("Congo, R. of") == "COG"
    assert V.iso3_for_name("Atlantis") is None


def test_vent_jurisdictions():
    from pipeline.v2.adapters import vents
    assert vents.jurisdiction_iso3("high seas") == ([], "ABNJ")
    assert vents.jurisdiction_iso3("Ecuador  :  Galapagos Islands") == (["ECU"], None)
    assert vents.jurisdiction_iso3("United States  :  Northern Mariana Islands and Guam") == (["MNP", "GUM"], None)


def test_licence_matrix_is_complete():
    from pipeline.v2.__main__ import ORDER
    assert set(ORDER) == set(V.LICENCES)
    for d, lic in V.LICENCES.items():
        assert lic["raw_download"] in ("allowed", "blocked"), d
        assert lic["tiles"] in ("allowed", "capped", "check", "n/a"), d
        assert lic["commercial"] in ("yes", "no", "unknown"), d
        assert lic["attribution"], d
    # the review's verdicts
    assert V.LICENCES["vents"]["derived"] == "share_alike" and V.LICENCES["vents"]["commercial"] == "no"
    assert V.LICENCES["meow-ppow"]["tiles"] == "capped" and V.LICENCES["coral-reefs"]["raw_download"] == "blocked"
    assert V.LICENCES["dark-sar"]["commercial"] == "no" and V.LICENCES["isa-apei"]["raw_download"] == "blocked"


# ---------------------------------------------------------------------------------------
# Real raw files (skipped without resources/)
# ---------------------------------------------------------------------------------------
@needs("isa-deep-sea-mining")
def test_isa_real(tmp_path, monkeypatch):
    monkeypatch.setenv("GDSC_BUILD_DIR", str(tmp_path / "b"))
    monkeypatch.setenv("GDSC_RELEASE_DIR", str(tmp_path / "r"))
    from pipeline.v2.adapters import isa
    out = isa.run()
    n = {r.dataset_id: r.kept_count for r in out["results"]}
    assert n["isa-nodules"] == 72 and n["isa-crusts"] == 501 and n["isa-apei"] == 13
    assert 7700 <= n["isa-sulfides"] <= 7723
    feats = pd.read_parquet(tmp_path / "r" / "v2" / "tables" / "features_isa-crusts.parquet")
    assert not feats["attrs"].str.contains('"Exploration Blocks"').any()


@needs("dark-fishing-sar-eez")
def test_dark_sar_drops_wgi_and_wdi_copies(tmp_path, monkeypatch):
    monkeypatch.setenv("GDSC_RELEASE_DIR", str(tmp_path))
    from pipeline.v2.adapters import darksar
    darksar.run()
    t = pd.read_parquet(tmp_path / "v2" / "tables" / "context_dark-sar.parquet")
    assert not t.metric_id.str.contains("rule_of_law|governance|gdp|population").any()
    eez = t[t.scope == "eez"]
    assert eez.note.str.contains("2017-2021").any() and eez.note.str.contains("2022-2025").any()


@needs("iuu-fishing-index")
def test_iuu_publishes_only_derived_means(tmp_path, monkeypatch):
    monkeypatch.setenv("GDSC_RELEASE_DIR", str(tmp_path))
    from pipeline.v2.adapters import iuu
    iuu.run()
    t = pd.read_parquet(tmp_path / "v2" / "tables" / "context_iuu-index.parquet")
    assert set(t.metric_id) == {f"iuu.{g}" for g in iuu.GROUPS}
    assert t.key.nunique() >= 150 and t.value.between(1, 5).all()


# ---------------------------------------------------------------------------------------
# The built release/v2 (skipped until it exists)
# ---------------------------------------------------------------------------------------
needs_release = pytest.mark.skipif(not (RELEASE / "v2" / "datasets.json").exists(), reason="release/v2 not built")


@needs_release
def test_release_v2_datasets_carry_licence_permissions():
    rows = json.loads((RELEASE / "v2" / "datasets.json").read_text(encoding="utf-8"))
    for r in rows:
        assert r["v2_addition"] is True and r["card"] in V.CARDS
        assert set(r["permissions"]) == set(V.LICENCE_FIELDS), r["dataset_id"]
    caveats = json.loads((RELEASE / "v2" / "caveats.json").read_text(encoding="utf-8"))
    assert all(c in caveats for r in rows for c in r["caveats"])


@needs_release
def test_release_v2_has_no_composite_score():
    m = json.loads((RELEASE / "v2" / "metrics.json").read_text(encoding="utf-8"))
    assert m["composite_score"] is None
    assert not any("composite" in x["metric_id"] or "score_places" in x["metric_id"] for x in m["metrics"])


@needs_release
def test_release_v2_context_high_seas_not_applicable():
    p = RELEASE / "v2" / "tables" / "context_places.parquet"
    if not p.exists():
        pytest.skip("context not built")
    c = pd.read_parquet(p)
    hs = c[c.place_id.str.startswith("highseas:")]
    assert len(hs) and (hs.status == "not_applicable").all() and hs.value.isna().all()
    assert set(c.status) <= set(V.STATUSES)
    assert (c[c.status != "available"].value.isna()).all()

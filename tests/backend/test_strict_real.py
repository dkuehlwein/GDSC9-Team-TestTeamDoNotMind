"""Strict protection on the committed release (scientific remediation 2026-12-15, docs/wiki/
architecture.md "Strict protection"). Each test failed on release 2026-12-13.2 / main 01e9d13:

- the country proxy dropped MPAtlas strict area coded to another territory (Cocos coded AUS,
  the Ross Sea on the high seas) and marked whole countries "assessed" (Japan 100%);
- identical-polygon MPAtlas zones with conflicting levels (S-H Wadden Sea) counted as strict.

One denominator (the scope's sea area), the 10-cell breakdown, and the WDPA measure unchanged."""
from __future__ import annotations

import json
from pathlib import Path

import pyarrow.parquet as pq
import pytest

from ocean_core import release as release_mod
from ocean_core.indicators import compute_indicators
from ocean_core.release import Release

ROOT = Path(__file__).resolve().parents[2]
REAL = ROOT / "release"
SNAP = Path(__file__).parent / "fixtures" / "pct_protected_2026-12-13.2.json"


@pytest.fixture(scope="module")
def real():
    if not (REAL / "manifest.json").exists():
        pytest.skip("no committed release")
    old = release_mod._release
    rel = Release(REAL)
    release_mod._release = rel
    try:
        yield rel
    finally:
        release_mod._release = old


def strict(rel, pid):
    return {r["indicator"]: r for r in compute_indicators(rel, [pid])["indicators"]}["pct_highly_protected"]


def mpatlas_features(rel):
    return pq.read_table(rel.feature_table_path("mpatlas"),
                         columns=["feature_id", "name", "iso3", "protection_level", "layer_id", "area_km2"]).to_pylist()


def test_cocos_strict_is_its_mpatlas_full_share(real):
    # Cocos (Keeling) Marine Park is coded AUS in MPAtlas; the proxy made CCK "not_assessed".
    h = strict(real, "country:CCK")
    assert h["status"] != "not_assessed" and h["value"] is not None
    assert h["value"] >= 0.95  # ~466,000 of ~467,000 km2 fully protected
    assert h["denominator_km2"] == pytest.approx(h["scope"]["area_km2"], rel=1e-9)


def test_world_numerator_includes_the_ross_sea(real):
    ross = [f for f in mpatlas_features(real) if "ross sea" in (f["name"] or "").lower()
            and f["protection_level"] in ("full", "high")]
    assert ross, "Ross Sea MPA zones missing from the MPAtlas features"
    ross_km2 = sum(f["area_km2"] or 0 for f in ross)
    hs = strict(real, "highseas:all")
    assert hs["status"] != "not_assessed" and hs["numerator_km2"] >= 0.9 * ross_km2
    w = strict(real, "world")
    assert w["numerator_km2"] >= hs["numerator_km2"]
    assert w["denominator_km2"] == pytest.approx(w["scope"]["area_km2"], rel=1e-9)


def test_japan_data_coverage_is_the_resolved_share_not_one(real):
    h = strict(real, "country:JPN")
    b = h["breakdown"]
    recorded = h["denominator_km2"] - b["other_n"]
    resolved = b["wdpa_s"] + b["other_s"] + b["wdpa_l"] + b["other_l"]
    assert h["data_coverage"] == pytest.approx(resolved / recorded, abs=1e-5)
    assert h["data_coverage"] < 0.9 and h["status"] == "partial"


def test_germany_wadden_zones_are_unresolved_not_strict(real):
    feats = {f["feature_id"]: f for f in mpatlas_features(real)}
    for fid in ("mpatlas:3859", "mpatlas:3860", "mpatlas:3861"):
        assert feats[fid]["layer_id"] == "mpatlas.unresolved", fid
    assert feats["mpatlas:3859"]["protection_level"] == "full"  # original level kept
    h = strict(real, "country:DEU")
    assert h["unresolved_km2"] > 4000 and h["unresolved_records"] >= 3
    assert "mpatlas_unresolved_shared_geometry" in h["caveats"]
    assert h["share_unresolved"] > 0.05
    # The inflated 7.6% is gone, and an unresolved area is reported next to the figure.
    assert h["value"] is None or h["value"] < 0.03
    q = json.loads((REAL / "quality" / "mpatlas.json").read_text())
    st = q["stats"]["unresolved_shared_geometry"]
    assert st["records"] >= 11 and st["km2"] > 6000


def test_breakdown_sums_to_scope_and_strict_is_the_s_cells(real):
    from ocean_core.indicators import BREAKDOWN_KEYS  # new in the remediation
    for pid in real.places:
        h = strict(real, pid)
        area = h["scope"]["area_km2"]
        if not area:
            continue
        b = h["breakdown"]
        assert set(b) == set(BREAKDOWN_KEYS)
        assert sum(b.values()) == pytest.approx(area, rel=1e-4, abs=0.01), pid
        if h["value"] is not None:
            assert h["numerator_km2"] == pytest.approx(b["wdpa_s"] + b["other_s"], abs=0.01), pid
            assert h["value"] <= (b["wdpa_s"] + b["other_s"]) / area + 1e-6  # value rounded to 6 places


def test_pct_protected_unchanged_vs_main(real):
    """The WDPA measure must not move: the new layer only splits faces (geometry-neutral)."""
    snap = json.loads(SNAP.read_text())
    ds = {d["dataset_id"]: d.get("version") for d in real.datasets}
    if any(ds.get(k) != v for k, v in snap["wdpa_versions"].items()):
        pytest.skip("WDPA version changed since the snapshot")
    bad = []
    for pid, km2 in snap["pct_protected_km2"].items():
        if pid not in real.places or km2 is None:
            continue
        p = {r["indicator"]: r for r in compute_indicators(real, [pid], indicators="pct_protected")["indicators"]}
        # Release 2026-12-15.2 made the units a partition: places holding a national piece
        # under a joint regime (or claim) lost that doubly counted water, and with it any WDPA
        # area counted twice there (tests/backend/test_units_partition.py). The guard holds
        # for every place whose sea area did not move.
        if abs(p["pct_protected"]["scope"]["area_km2"] - snap["area_km2"][pid]) > 1.0:
            continue
        now = p["pct_protected"]["numerator_km2"]
        if abs(now - km2) > max(1.0, 1e-6 * snap["area_km2"][pid]):
            bad.append((pid, km2, now))
    assert bad == []


def test_v1_indicator_field_names_unchanged(real):
    old = {"indicator", "value", "numerator_km2", "denominator_km2", "data_coverage", "status", "scope",
           "datasets", "release", "method", "caveats", "share_less_protected", "share_unassessed"}
    h = strict(real, "country:FRA")
    assert old <= set(h)
    assert isinstance(h["data_coverage"], float) and isinstance(h["status"], str)

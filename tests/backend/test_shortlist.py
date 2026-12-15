"""Shortlist what-if on the committed release (ocean_core.area.shortlist_what_if, docs/wiki/v2-app.md
"Shortlist what-if"): places from the sites' sea units, exact gain from release/v2/tables/site_pieces.parquet.

The reviewer's cases (2026-12-14): a coastal Portuguese ISRA was labelled "High seas (ABNJ)" (sites.iso3 is
empty for every EBSA and ISRA), and the 0.1 degree grid credited kba:45472 (1.416 km2, 1.415 km2 already
protected) with almost its whole area.
"""
from __future__ import annotations

import random
from pathlib import Path

import pyarrow.parquet as pq
import pytest

from ocean_core import area as AREA

ROOT = Path(__file__).resolve().parents[2]
REAL = ROOT / "release"

pytestmark = pytest.mark.skipif(not (REAL / "v2" / "tables" / "site_cells.parquet").exists(),
                                reason="no committed release/v2 area tables")


def _sites() -> dict[str, dict]:
    t = pq.read_table(REAL / "tables" / "sites.parquet",
                      columns=["feature_id", "area_km2", "protected_km2", "unit_ids"]).to_pylist()
    return {r["feature_id"]: r for r in t}


def test_portuguese_isra_is_in_portugal_and_counts_its_unprotected_area():
    s = _sites()["isra:ISRA2POR1456"]
    unprotected = s["area_km2"] - s["protected_km2"]
    res = AREA.shortlist_what_if(["isra:ISRA2POR1456"], "country:PRT", release=REAL)
    assert res["approximate"] is False and res["method"] == "exact site pieces"
    site = res["sites"][0]
    assert site["places"][0]["place_id"] == "country:PRT"
    assert "highseas:all" not in [p["place_id"] for p in site["places"]]
    assert site["iso3"] == ["PRT"] and site["in_scope"] is True
    assert res["scope"]["gain_km2"] == pytest.approx(unprotected, rel=0.005)
    assert site["places"][0]["gain_km2"] == pytest.approx(unprotected, rel=0.005)
    assert not [w for w in res["warnings"] if w["code"] in ("outside_scope", "grid_approximate")]


def test_almost_fully_protected_kba_gains_almost_nothing():
    s = _sites()["kba:45472"]
    res = AREA.shortlist_what_if(["kba:45472"], "world", release=REAL)
    assert res["gain_km2"] < 0.01 * s["area_km2"]
    assert res["sites"][0]["places"][0]["place_id"] == "country:SYC"


def test_disputed_waters_are_named_not_called_outside_the_scope():
    # Tromelin Island EBSA lies wholly in the France / Madagascar / Mauritius overlapping claim
    res = AREA.shortlist_what_if(["ebsa:SIO_28"], "country:FRA", release=REAL)
    codes = [w["code"] for w in res["warnings"]]
    assert "disputed_not_counted" in codes and "outside_scope" not in codes
    w = next(w for w in res["warnings"] if w["code"] == "disputed_not_counted")
    assert w["km2"] == pytest.approx(res["gain_km2"], rel=1e-6) and res["scope"]["gain_km2"] == 0
    assert res["sites"][0]["places"] == []
    world = AREA.shortlist_what_if(["ebsa:SIO_28"], "world", release=REAL)  # the world counts them
    assert world["scope"]["gain_km2"] == pytest.approx(world["gain_km2"]) and not world["warnings"]


def test_overlapping_sites_count_once():
    pair = ["imma:25SWATLO222323IMMA", "kba:49174"]  # Falklands inshore IMMA and KBA overlap ~23,000 km2
    both = AREA.shortlist_what_if(pair, "world", release=REAL)
    one = [AREA.shortlist_what_if([i], "world", release=REAL)["gain_km2"] for i in pair]
    assert both["gain_km2"] < sum(one) - 20_000
    assert both["gain_km2"] >= max(one)


def test_single_site_gain_matches_sites_parquet_for_400_sampled_sites():
    """Same seed as the reviewer's grid check (an/grid_err.py: 76 of 400 off by more than 10% of the site).
    Each site's exact gain equals area_km2 - protected_km2 within 1% of its area, except where part of the
    site is not in any sea unit (land, the Caspian, lagoons) or lies where two units overlap (joint regime
    areas): there the gap is at most that part (|area - sea|)."""
    rows = [r for r in pq.read_table(REAL / "tables" / "sites.parquet",
                                     columns=["feature_id", "area_km2", "protected_km2", "unit_ids"]).to_pylist()
            if len(r["unit_ids"] or []) > 0]
    random.seed(1)
    idx = random.sample(range(len(rows)), 400)
    explained = 0
    for i in idx:
        r = rows[i]
        res = AREA.shortlist_what_if([r["feature_id"]], "world", release=REAL)
        ref = max(r["area_km2"] - r["protected_km2"], 0.0)
        err = abs(res["gain_km2"] - ref)
        off_units = abs(r["area_km2"] - res["sites"][0]["sea_km2"])
        if err <= 0.01 * r["area_km2"]:
            continue
        explained += 1
        assert err <= off_units + 0.01 * r["area_km2"], r["feature_id"]
    assert explained <= 10  # 8 on release 2026-12-13.2, all land / inland water / joint regimes

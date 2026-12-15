"""The atomic units are a partition of the sea (fix 2026-12-15, release 2026-12-15.2).

Marine Regions draws each joint regime area on top of the national EEZ pieces it is shared
from, so on release 2026-12-15.1 227,946 km2 (e.g. Senegal / Guinea-Bissau, Iceland / Norway
(Jan Mayen), Uruguay / Argentina) counted twice in world and region totals, and twice inside
one country (its EEZ piece + the joint piece). pipeline/adapters/eez.py::partition now cuts
the joint regime (and claim) pieces out of the national pieces. Each test failed on 2026-12-15.1."""
from __future__ import annotations

from pathlib import Path

import pyarrow.parquet as pq
import pytest

from ocean_core import release as release_mod
from ocean_core.indicators import compute_indicators
from ocean_core.places import place_units
from ocean_core.release import Release

REAL = Path(__file__).resolve().parents[2] / "release"
SENEGAL_EEZ_ATLANTIC = 25327   # "Senegalese part of the North Atlantic Ocean"
JOINT_SEN_GNB = "Joint regime area: Senegal / Guinea-Bissau"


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


def units() -> dict[int, dict]:
    rows = pq.read_table(REAL / "tables" / "units.parquet", columns=["unit_id", "eez_name", "sovereigns", "area_km2"])
    return {r["unit_id"]: r for r in rows.to_pylist()}


def scope_area(rel, pid):
    rows = compute_indicators(rel, [pid])["indicators"]
    return {r["indicator"]: r for r in rows}["pct_protected"]["scope"]["area_km2"]


def test_world_area_is_the_sum_of_units_counted_once(real):
    u = units()
    total = sum(r["area_km2"] for r in u.values())
    assert scope_area(real, "world") == pytest.approx(total, abs=0.01)
    # 362,893,706 km2 on 2026-12-15.1 with the joint regimes counted twice
    assert total < 362_893_706 - 200_000


def test_senegal_piece_lost_the_joint_water(real):
    u = units()
    # 158,358 km2 on 2026-12-15.1; the joint regime covered 34,151 km2 of it
    assert u[SENEGAL_EEZ_ATLANTIC]["area_km2"] == pytest.approx(158_358 - 34_151, rel=2e-3)
    joint = [r for r in u.values() if r["eez_name"] == JOINT_SEN_GNB]
    assert len(joint) == 1 and sorted(joint[0]["sovereigns"]) == ["GNB", "SEN"]


def test_country_counts_the_joint_water_once(real):
    # Senegal = its EEZ pieces + the joint piece, each piece once, no water twice.
    u = units()
    ids = list(place_units(real, real.places["country:SEN"]))
    assert len(ids) == len(set(ids))
    assert any(u[i]["eez_name"] == JOINT_SEN_GNB for i in ids)
    assert scope_area(real, "country:SEN") == pytest.approx(sum(u[i]["area_km2"] for i in ids), abs=0.01)

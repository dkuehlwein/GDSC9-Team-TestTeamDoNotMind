"""Disputed waters (WWF office hours 2026-11-12: "exclude disputed areas from country statistics
until there is a clear convention"). Marine Regions "Overlapping claim" pieces are left out of
country and territory figures by default; include_disputed=true counts them for every claimant.
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from ocean_core.places import disputed_status, is_disputed, place_units

ROOT = Path(__file__).resolve().parents[2]
REAL = ROOT / "release"
needs_real = pytest.mark.skipif(not (REAL / "tables" / "units.parquet").exists(), reason="no committed release")


def _unit(name, sov):
    return SimpleNamespace(eez_name=name, sovereigns=sov, territories=sov)


def _rel():
    units = {
        1: _unit("Argentinian Exclusive Economic Zone", ["ARG"]),
        2: _unit("Overlapping claim Falkland / Malvinas Islands: United Kingdom / Argentina", ["GBR", "ARG"]),
        3: _unit("Overlapping claim Taiwan: Taiwan / China", ["TWN", "CHN"]),
        4: _unit("Joint regime area Argentina / Uruguay", ["ARG", "URY"]),
    }
    return SimpleNamespace(units=units)


def _place(kind, iso3, unit_ids):
    return SimpleNamespace(kind=kind, iso3=iso3, unit_ids=tuple(unit_ids))


def test_is_disputed_only_overlapping_claims():
    rel = _rel()
    assert is_disputed(rel.units[2]) and is_disputed(rel.units[3])
    assert not is_disputed(rel.units[1]) and not is_disputed(rel.units[4])  # joint regimes are agreed


def test_country_leaves_out_disputed_by_default():
    rel, arg = _rel(), _place("country", "ARG", [1, 2, 4])
    assert place_units(rel, arg) == [1, 4]
    assert place_units(rel, arg, include_disputed=True) == [1, 2, 4]
    st = disputed_status(rel, [arg], True, False)
    assert st["available"] and st["excluded"] == [rel.units[2].eez_name] and not st["only"]


def test_all_disputed_place_keeps_its_waters():
    rel, twn = _rel(), _place("country", "TWN", [3])
    assert place_units(rel, twn) == [3]  # never empty: a caveat says why
    st = disputed_status(rel, [twn], True, False)
    assert st["only"] and not st["available"] and st["included"] == [rel.units[3].eez_name]


def test_seas_and_regions_are_not_filtered():
    rel = _rel()
    assert place_units(rel, _place("region", None, [1, 2, 3])) == [1, 2, 3]
    assert place_units(rel, _place("world", None, [1, 2, 3])) == [1, 2, 3]


@needs_real
def test_real_release_argentina_and_taiwan():
    from ocean_core.indicators import compute_indicators
    from ocean_core.release import Release
    rel = Release(REAL)

    def pct(pid, **kw):
        r = compute_indicators(rel, [pid], indicators="pct_protected", **kw)
        return r["scope"], r["indicators"][0]

    scope, p = pct("country:ARG")
    assert scope["disputed_available"] and len(scope["disputed_excluded"]) == 2
    assert "disputed_excluded" in p["caveats"]
    _, inc = pct("country:ARG", include_disputed=True)
    # The UK-administered South Georgia MPA must not make Argentina look 48% protected.
    assert p["value"] < 0.2 < inc["value"] and "disputed_included" in inc["caveats"]
    scope, t = pct("country:TWN")
    assert t["value"] is not None and "disputed_only_waters" in t["caveats"] and not scope["disputed_available"]
    # World figures count every piece once, so the switch changes nothing there.
    assert pct("world")[1]["value"] == pct("world", include_disputed=True)[1]["value"]


def test_api_accepts_include_disputed(client):
    for path in ("/api/indicators", "/api/compare", "/api/gaps", "/api/overlap"):
        r = client.get(f"{path}?place_id=country:AAA&include_disputed=true")
        assert r.status_code == 200, (path, r.text[:200])
    d = client.get("/api/indicators?place_id=country:AAA&include_disputed=true").json()
    assert d["scope"]["include_disputed"] is True
    assert client.get("/api/compare?place_id=country:AAA").json()["include_disputed"] is False
    assert client.get("/api/places/country:AAA").json()["disputed_excluded"] == []

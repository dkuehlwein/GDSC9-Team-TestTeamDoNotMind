"""Partner theme 2, protection over the years (docs/wiki/partner-themes.md PT-2):
ocean_core.progress.protection_progress, GET /api/v2/progress and MCP protection_progress.

Fixture release (no progress_units table): the estimate path and the missing-value rules; a
hand-written progress_units table: overlaps counted once, the no-year share and the pace; the
committed release for the world figures the home page shows."""
from __future__ import annotations

from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from ocean_core import progress as P
from ocean_core.indicators import compute_indicators
from ocean_core.release import Release

ROOT = Path(__file__).resolve().parents[2]
REAL = ROOT / "release"


def _ind(rel, ids, name):
    res = compute_indicators(rel, ids, indicators=name)
    return res["indicators"][0], res["scope"]["area_km2"]


def _check_shape(out):
    assert out["target"] == {"share": 0.3, "year": 2030}
    for s in out["series"]:
        assert s["group"] in ("protected", "highly")
        if s["today"] is None:  # missing is null with a status, never 0
            assert s["status"] == "not_assessed" and s["points"] == [] and s["pace"] is None
            continue
        shares = [p["share"] for p in s["points"]]
        assert shares == sorted(shares)  # cumulative, never shrinks
        assert shares[-1] <= s["today"]["share"] + 1e-6
        assert s["no_year_share"] >= 0
        # the dated area plus the area with no year is today's value
        assert shares[-1] + s["no_year_share"] == pytest.approx(s["today"]["share"], abs=1e-5)
    for c in out["caveats"]:
        assert c == "indicative_only" or out["caveat_texts"][c]


def test_fixture_world_is_an_estimate_ending_at_todays_value(rel):
    out = P.protection_progress(rel)
    _check_shape(out)
    assert out["scope"]["place_ids"] == ["world"]
    des = out["series"][0]
    ind, total = _ind(rel, ["world"], "pct_protected")
    assert des["today"]["share"] == pytest.approx(ind["value"], abs=1e-6)
    if des["status"] == "estimate":
        assert out["status"] == "estimate" and "progress_estimate" in out["caveats"]


def test_table_counts_overlaps_once_and_reports_no_year(rel, tmp_path, monkeypatch):
    ind, total = _ind(rel, ["world"], "pct_protected")
    today = ind["numerator_km2"]
    unit = next(iter(rel.units))
    # 40% of today's area from 2001, 40% from 2022, 20% with no year (as the pipeline writes it)
    t = pa.table({"unit_id": pa.array([unit] * 3, pa.int32()), "group": ["protected"] * 3,
                  "year": pa.array([2001, 2022, None], pa.int16()),
                  "area_km2": [0.4 * today, 0.4 * today, 0.2 * today]})
    path = tmp_path / "progress_units.parquet"
    pq.write_table(t, path)
    monkeypatch.setattr(P, "_table", lambda r: path)
    P._CACHE.clear()
    try:
        out = P.protection_progress(rel)
    finally:
        P._CACHE.clear()
    _check_shape(out)
    des = out["series"][0]
    assert des["status"] == "ok" and "progress_overlaps_once" in out["caveats"]
    at = {p["year"]: p["share"] for p in des["points"]}
    v = today / total
    assert at[2000] == 0
    assert at[2001] == pytest.approx(0.4 * v, abs=1e-6)
    assert at[2022] == pytest.approx(0.8 * v, abs=1e-6)
    assert des["no_year_share"] == pytest.approx(0.2 * v, abs=1e-6)
    last = out["last_year"]
    pace = des["pace"]
    assert pace["to_year"] == last - 1 and pace["from_year"] == last - 6
    assert pace["per_year"] == pytest.approx((at[last - 1] - at[last - 6]) / 5, abs=1e-6)
    left = 2030 - last
    if left > 0 and v < 0.3:
        assert pace["needed_per_year"] == pytest.approx((0.3 - v) / left, abs=1e-6)
        assert pace["on_track"] is (pace["projected_share"] >= 0.3)
    # the strict group has no rows in this table: all of today's strict area has no year
    hi = out["series"][1]
    if hi["today"] is not None:
        assert hi["no_year_share"] == pytest.approx(hi["today"]["share"], abs=1e-6)
    # the pace in km² of the scope next to the shares (places: a ratio means little near 0)
    assert pace["per_year_km2"] == pytest.approx(pace["per_year"] * total, rel=1e-3, abs=1)
    assert pace["remaining_km2"] == pytest.approx(max(0.3 * total - today, 0), abs=1)
    if pace["needed_per_year"] is not None:
        assert pace["needed_per_year_km2"] == pytest.approx(pace["needed_per_year"] * total, rel=1e-3, abs=1)
    # nothing dated after the pace window here; the world scope gets no national-target caveat
    assert pace["since_to_year_share"] == 0 and pace["since_to_year_km2"] == 0
    assert "progress_global_benchmark" not in out["caveats"]


def test_release_year_growth_is_reported_apart_from_the_pace(rel, tmp_path, monkeypatch):
    ind, total = _ind(rel, ["world"], "pct_protected")
    today = ind["numerator_km2"]
    unit = next(iter(rel.units))
    P._CACHE.clear()
    last = P.protection_progress(rel)["last_year"]
    t = pa.table({"unit_id": pa.array([unit] * 2, pa.int32()), "group": ["protected"] * 2,
                  "year": pa.array([2001, last], pa.int16()), "area_km2": [0.25 * today, 0.75 * today]})
    path = tmp_path / "progress_units.parquet"
    pq.write_table(t, path)
    monkeypatch.setattr(P, "_table", lambda r: path)
    P._CACHE.clear()
    try:
        pace = P.protection_progress(rel)["series"][0]["pace"]
    finally:
        P._CACHE.clear()
    assert pace["per_year"] == 0 and pace["per_year_km2"] == 0
    assert pace["since_to_year_share"] == pytest.approx(0.75 * today / total, abs=1e-6)
    assert pace["since_to_year_km2"] == pytest.approx(0.75 * today, rel=1e-3)
    assert pace["times_faster_needed"] is None  # no ratio against a zero pace


def test_endpoint_and_mcp(client):
    r = client.get("/api/v2/progress")
    assert r.status_code == 200
    body = r.json()
    _check_shape(body)
    assert client.get("/api/v2/progress", params={"place_id": "nope:x"}).status_code == 404
    headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
    m = client.post("/mcp/", headers=headers, json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                                     "params": {"name": "protection_progress", "arguments": {}}})
    assert m.status_code == 200, m.text
    sc = m.json()["result"]["structuredContent"]
    assert sc["series"][0]["today"] == body["series"][0]["today"]


@pytest.mark.skipif(not (REAL / "manifest.json").exists(), reason="no committed release")
def test_real_world_grows_and_is_far_from_30():
    rel = Release(REAL)
    P._CACHE.clear()
    out = P.protection_progress(rel)
    _check_shape(out)
    des, hi = out["series"]
    at = {p["year"]: p["share"] for p in des["points"]}
    assert at[2000] < at[2010] < at[2020] <= des["today"]["share"]
    assert des["pace"]["on_track"] is False and des["pace"]["needed_per_year"] > des["pace"]["per_year"]
    assert hi["today"]["share"] < des["today"]["share"]


@pytest.mark.skipif(not (REAL / "manifest.json").exists(), reason="no committed release")
def test_real_country_pace_in_km2_and_global_benchmark():
    """Portugal (package 5): the km² pace the Summary prints, the same over REST and MCP, and the
    caveat that 30% by 2030 is a global benchmark, not a national target."""
    P._CACHE.clear()
    out = P.protection_progress(Release(REAL), ["country:PRT"])
    _check_shape(out)
    assert "progress_global_benchmark" in out["caveats"]
    total = out["scope"]["area_km2"]
    des = out["series"][0]
    pace = des["pace"]
    assert pace["remaining_km2"] == pytest.approx(0.3 * total - des["today"]["km2"], abs=1)
    assert pace["per_year_km2"] == pytest.approx(pace["per_year"] * total, rel=1e-2, abs=1)
    assert pace["needed_per_year_km2"] > 100 * pace["per_year_km2"]
    for s in out["series"]:
        if s["pace"]:
            assert s["pace"]["since_to_year_share"] >= 0


def test_endpoint_and_mcp_for_a_place(client):
    pid = "country:AAA"  # in the fixture release
    r = client.get("/api/v2/progress", params={"place_id": pid})
    assert r.status_code == 200, r.text
    body = r.json()
    _check_shape(body)
    assert "progress_global_benchmark" in body["caveats"]
    headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
    m = client.post("/mcp/", headers=headers, json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                                     "params": {"name": "protection_progress",
                                                                "arguments": {"place_ids": [pid]}}})
    sc = m.json()["result"]["structuredContent"]
    assert sc["caveats"] == body["caveats"]
    assert [s["pace"] for s in sc["series"]] == [s["pace"] for s in body["series"]]

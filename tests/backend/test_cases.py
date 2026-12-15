"""Ocean Case Files, the /play game (docs/wiki/v2-app.md "Ocean Case Files"): case shape, every
number against the committed release, server-side scoring, and the /api/v2/cases routes.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from ocean_core import briefs, cases
from ocean_core.release import Release

ROOT = Path(__file__).resolve().parents[2]
REAL = ROOT / "release"
FILES = sorted(cases.CASES_DIR.glob("*.json"))
GOOD_SLOTS = {"wildlife": "seamounts.protected_share", "human": "pressure_level", "governance": "wgi.rl"}

needs_real = pytest.mark.skipif(not (REAL / "v2" / "tables" / "grid_cells.parquet").exists(),
                                reason="no committed release with the sea grid")


@pytest.fixture(scope="module")
def real_rel():
    return Release(REAL)


@pytest.fixture(scope="module")
def real_analyze():
    from ocean_core.area import analyze_area
    return lambda g: analyze_area(g, release=REAL)


def _load(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8"))


def _box(w, s, e, n):
    return {"type": "Polygon", "coordinates": [[[w, s], [e, s], [e, n], [w, n], [w, s]]]}


def test_there_is_at_least_one_case():
    assert FILES
    assert [p.stem for p in FILES] == [_load(p)["id"] for p in FILES], "file name = case id"


@pytest.mark.parametrize("path", FILES, ids=[p.stem for p in FILES])
def test_case_shape(path):
    c = _load(path)
    assert cases.shape_errors(c) == []
    assert all(n["value"] is not None for n in c["numbers"])
    if any("fishing" in n["path"] for n in c["numbers"]):
        assert any("Global Fishing Watch" in a for a in c["attribution"])


def test_shape_rejects_isra_and_bad_budget():
    c = _load(FILES[0])
    c["candidates"] = c["candidates"] + [{"site_id": "isra:X", "hint": "x"}]
    c["pings"] = {**c["pings"], "budget": len(c["pings"]["questions"])}
    errs = cases.shape_errors(c)
    assert any("ISRA" in e for e in errs) and any("budget" in e for e in errs)


@needs_real
@pytest.mark.parametrize("path", FILES, ids=[p.stem for p in FILES])
def test_case_numbers_match_release(path, real_rel):
    c = _load(path)
    bad = [r for r in briefs.verify_numbers(c, real_rel) if not r["ok"]]
    assert bad == [], (f"{c['id']}: numbers differ from release {real_rel.release_id}; run "
                       f"scripts/record_brief_numbers.py --cases local and re-read the case text: {bad}")


@needs_real
@pytest.mark.parametrize("path", FILES, ids=[p.stem for p in FILES])
def test_expert_answer_earns_every_area_star(path, real_analyze):
    c = _load(path)
    best = {k: c["slots"][k]["good"][0] for k in cases.SLOTS}
    r = cases.score_case(c["id"], c["expert"]["geometry"], best, analyze=real_analyze)
    assert r["solved"], r["stars"]
    assert set(c["expert"]["site_ids"]) <= set(r["shortlist_site_ids"])
    assert not any(sid.startswith("isra:") for sid in r["shortlist_site_ids"])
    assert "{num:" not in json.dumps(r["stars"])


# A tempting wrong answer per case, and the star it must lose (the lesson of the case).
WRONG = {
    "mountains-under-the-sea": (_box(-176.1, -27.1, -173.7, -23.9), "seamounts"),  # few seamounts
    "park-far-away": (_box(167.64, 13.3, 170.32, 15.94), "reach"),  # Bokak: far from any port
    "the-claim": (_box(-137.9, 0.2, -130.6, 12.2), "claims"),  # whole petrel area: overlaps claims
}


@needs_real
@pytest.mark.parametrize("case_id", sorted(WRONG))
def test_tempting_wrong_answer_loses_its_star(case_id, real_analyze):
    geom, star = WRONG[case_id]
    c = cases._case(case_id)
    best = {k: c["slots"][k]["good"][0] for k in cases.SLOTS}
    r = cases.score_case(case_id, geom, best, analyze=real_analyze)
    stars = {s["id"]: s for s in r["stars"]}
    assert stars["place"]["ok"], stars
    assert not stars[star]["ok"], stars
    assert stars[star]["text"] and "{" not in stars[star]["text"]


def test_star_kinds_in_shape_checks():
    c = _load(FILES[0])
    c["rules"] = {**c["rules"], "stars": [{"kind": "sites"}, {"kind": "port_max"}, {"kind": "nope"}]}
    errs = cases.shape_errors(c)
    assert any("max_km" in e for e in errs) and any("unknown kind" in e for e in errs)


def test_get_case_names_the_stars(real_rel):
    for p in FILES:
        c = _load(p)
        labels = cases.get_case(real_rel, c["id"])["star_labels"] if (REAL / "tables").exists() else None
        if labels is not None:
            assert len(labels) == 3 and labels[-1] == "Strong evidence"


@needs_real
def test_get_case_hides_answers(real_rel):
    c = cases.get_case(real_rel, "fiji-next-park")
    assert "rules" not in c and "expert" not in c
    assert all("good" not in s for s in c["slots"].values())
    assert {s["card"] for s in c["slots"].values()} == {"ecological_value", "use_pressure", "governance"}
    assert all(len(x["bbox"]) == 4 and x["name"] for x in c["candidates"])


@needs_real
def test_fiji_scoring(real_analyze):
    # The whole of Fiji's main waters: covers the gaps, but closes a third of the tracked fishing.
    big = cases.score_case("fiji-next-park", _box(176, -21, 181, -15), {"wildlife": "ohi.index"}, analyze=real_analyze)
    stars = {s["id"]: s["ok"] for s in big["stars"]}
    assert stars == {"place": True, "fair": False, "evidence": False}
    assert not big["solved"]
    slots = {s["slot"]: s for s in big["slots"]}
    assert slots["wildlife"]["good"] is False and slots["human"]["feedback"] == "This slot is still empty."
    # Vatu-i-Ra is already about a third protected: no "place" star.
    vatu = cases.score_case("fiji-next-park", _box(178.03, -17.77, 178.89, -16.85), GOOD_SLOTS, analyze=real_analyze)
    assert {s["id"]: s["ok"] for s in vatu["stars"]}["place"] is False


def test_score_rejects_unknown_slot():
    with pytest.raises(Exception) as e:
        cases.score_case("fiji-next-park", _box(0, 0, 1, 1), {"colour": "x"}, analyze=lambda g: {"status": "ok"})
    assert "slots" in str(e.value)


def test_score_passes_through_unavailable_analysis():
    r = cases.score_case("fiji-next-park", _box(0, 0, 1, 1), None,
                         analyze=lambda g: {"status": "not_available_yet", "message": "later"})
    assert r == {"status": "not_available_yet", "case_id": "fiji-next-park", "message": "later"}


# -- routes (fixture release) ---------------------------------------------------------------------
def test_api_list_and_unknown(client):
    body = client.get("/api/v2/cases").json()
    assert body["total"] == len(FILES) and body["cases"][0]["id"]
    assert "rules" not in body["cases"][0]
    r = client.get("/api/v2/cases/nope")
    assert r.status_code == 404 and r.json()["error"]["code"] == "unknown_case"


def test_api_score_validates_body(client):
    assert client.post("/api/v2/cases/fiji-next-park/score", content=b"{").status_code == 400
    assert client.post("/api/v2/cases/fiji-next-park/score", json={"slots": {}}).status_code == 400
    r = client.post("/api/v2/cases/fiji-next-park/score", json={"geojson": _box(0, 0, 1, 1)})
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    assert r.json()["case_id"] == "fiji-next-park"


def test_cases_in_llms_txt(client):
    assert "/api/v2/cases" in client.get("/llms.txt").text

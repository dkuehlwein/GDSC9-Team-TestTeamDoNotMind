"""Research briefs (docs/wiki/v2-app.md "Research briefs"): shape, every number against the
committed release, and the /api/v2/briefs routes. Quotes are checked against their pages by
scripts/check_brief_sources.py (network, run by hand), not here.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from ocean_core import briefs
from ocean_core.release import Release

ROOT = Path(__file__).resolve().parents[2]
REAL = ROOT / "release"
FILES = sorted(briefs.BRIEFS_DIR.glob("*.json"))

needs_real = pytest.mark.skipif(not (REAL / "tables" / "sites.parquet").exists(), reason="no committed release")


@pytest.fixture(scope="module")
def real_rel():
    return Release(REAL)


def _load(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8"))


def test_there_are_three_to_six_briefs():
    assert 3 <= len(FILES) <= 6
    ids = [_load(p)["id"] for p in FILES]
    assert [p.stem for p in FILES] == ids, "file name = brief id"


@pytest.mark.parametrize("path", FILES, ids=[p.stem for p in FILES])
def test_brief_shape(path):
    b = _load(path)
    assert briefs.shape_errors(b) == []
    # Honest review state: nobody is named as reviewer until a person has reviewed it.
    assert b["review"]["status"] in briefs.REVIEW_STATUSES
    if b["review"]["status"] == "human_review_required":
        assert b["review"]["reviewed_by"] is None
    # Every number was recorded (not left null) and the release it was checked against is named.
    assert re.match(r"^\d{4}-\d{2}-\d{2}\.\d+$", b["checked_release"])
    assert all(n["value"] is not None for n in b["numbers"])
    # Fishing figures carry the GFW attribution and AIS caveat.
    if any("fishing" in n["path"] or "share_in_protected" in n["path"] for n in b["numbers"]):
        assert any("Global Fishing Watch" in a for a in b.get("attribution", []))


@needs_real
@pytest.mark.parametrize("path", FILES, ids=[p.stem for p in FILES])
def test_brief_numbers_match_release(path, real_rel):
    b = _load(path)
    bad = [r for r in briefs.verify_numbers(b, real_rel) if not r["ok"]]
    assert bad == [], (f"{b['id']}: numbers differ from release {real_rel.release_id}; rerun "
                       f"scripts/record_brief_numbers.py and re-read the brief's text: {bad}")
    assert b["checked_release"] == real_rel.release_id


@needs_real
@pytest.mark.parametrize("path", FILES, ids=[p.stem for p in FILES])
def test_brief_places_and_sites_exist(path, real_rel):
    from ocean_core.gaps import get_site
    from ocean_core.places import resolve_scope
    b = _load(path)
    resolve_scope(real_rel, b["place"]["place_ids"], True)
    for sid in b["place"].get("site_ids", []):
        get_site(real_rel, sid.split(":", 1)[0], sid)


def test_extract_paths():
    doc = {"indicators": [{"indicator": "a", "value": 1}, {"indicator": "b", "value": 2}], "x": {"y": [5, 6]}}
    assert briefs.extract(doc, "indicators[indicator=b].value") == 2
    assert briefs.extract(doc, "x.y.1") == 6
    with pytest.raises(KeyError):
        briefs.extract(doc, "indicators[indicator=c].value")


@needs_real
def test_verify_catches_a_wrong_number(real_rel):
    b = _load(FILES[0])
    b["numbers"] = [dict(b["numbers"][0], value=-1)]
    assert briefs.verify_numbers(b, real_rel)[0]["ok"] is False


def test_shape_errors_catch_unsourced_findings():
    b = _load(FILES[0])
    b["findings"][0]["evidence"] = []
    b["review"] = {"status": "reviewed", "reviewed_by": None, "reviewed_on": None}
    errs = briefs.shape_errors(b)
    assert any("no evidence" in e for e in errs) and any("reviewed_by" in e for e in errs)


# -- HTTP ---------------------------------------------------------------------------------------
def test_api_list_and_get(client):
    body = client.get("/api/v2/briefs").json()
    assert body["total"] == len(FILES)
    row = body["briefs"][0]
    for k in ("id", "title", "place_ids", "site_ids", "map", "review", "checked_release", "stale"):
        assert k in row
    one = client.get(f"/api/v2/briefs/{row['id']}").json()
    assert one["id"] == row["id"] and one["numbers"] and one["sources"]
    # The fixture release is not the release the briefs were checked against: flagged, not hidden.
    assert one["stale"] is True


def test_api_unknown_brief_404(client):
    r = client.get("/api/v2/briefs/nope")
    assert r.status_code == 404 and r.json()["error"]["code"] == "not_found"


def test_briefs_in_llms_txt(client):
    assert "/api/v2/briefs" in client.get("/llms.txt").text

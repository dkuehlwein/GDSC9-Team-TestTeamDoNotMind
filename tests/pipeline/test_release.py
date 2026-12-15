"""Guards on the built release/ (run after pipeline/build_release.sh)."""
from pathlib import Path

import pandas as pd
import pytest

RELEASE = Path(__file__).resolve().parents[2] / "release"
pytestmark = pytest.mark.skipif(not (RELEASE / "tables" / "places.parquet").exists(), reason="no release built")


def test_un_regions_present():
    # 2026-11-14: a rebuild without pipeline/data/m49.csv silently dropped every UN region.
    kinds = pd.read_parquet(RELEASE / "tables" / "places.parquet").place_id.str.split(":").str[0].value_counts()
    assert kinds.get("region", 0) >= 7 and kinds.get("subregion", 0) >= 20
    ids = set(pd.read_parquet(RELEASE / "tables" / "places.parquet").place_id)
    assert {"region:latin-america-and-the-caribbean", "region:arctic", "region:africa"} <= ids


def test_released_important_datasets_have_sites():
    sites = pd.read_parquet(RELEASE / "tables" / "sites.parquet")
    assert {"ebsa", "imma", "kba"} <= set(sites.feature_id.str.split(":").str[0])


def test_kba_is_marine_part_only():
    # 2026-11-21: KBAs cover land too; only sites with >= 1 km2 and >= 5% at sea are kept,
    # clipped to the sea (plan.md "KBA marine scope").
    import json
    sites = pd.read_parquet(RELEASE / "tables" / "sites.parquet")
    kba = sites[sites.dataset_id == "kba"]
    assert 3000 <= len(kba) <= 3500
    assert (kba.area_km2 >= 1.0).all()
    feats = pd.read_parquet(RELEASE / "tables" / "features_kba.parquet")
    shares = [json.loads(a).get("marine_share") for a in feats["attrs"]]
    assert all(s is None or s >= 0.05 for s in shares)
    ds = {d["dataset_id"]: d for d in json.loads((RELEASE / "datasets.json").read_text())}
    assert ds["kba"]["status"] == "available" and ds["kba"]["raw_count"] == 16509
    assert ds["kba"]["layers"] == ["kba"]


def test_isra_is_in_the_release():
    # 2026-12-05.1: ISRA joins the important areas; buffers out, marine part only.
    import json
    sites = pd.read_parquet(RELEASE / "tables" / "sites.parquet")
    isra = sites[sites.dataset_id == "isra"]
    assert 900 <= len(isra) <= 989
    assert isra.feature_id.is_unique and isra.feature_id.str.startswith("isra:ISRA").all()
    ds = {d["dataset_id"]: d for d in json.loads((RELEASE / "datasets.json").read_text())}
    assert ds["isra"]["status"] == "available" and ds["isra"]["raw_count"] == 989
    assert ds["isra"]["layers"] == ["isra"] and "isra_buffers_excluded" in ds["isra"]["caveats"]
    feats = pd.read_parquet(RELEASE / "tables" / "features_isra.parquet")
    assert not feats["name"].str.lower().str.contains("recommended buffer").any()
    layers = json.loads((RELEASE / "layers.json").read_text())["layers"]
    assert any(l["layer_id"] == "isra" and l["category"] == "important" for l in layers)


def test_release_caveat_texts_match_the_adapters():
    # Caveat texts are written by pipeline.adapters; a hand edit to release/caveats.json must match.
    import json
    from pipeline.adapters.__main__ import CAVEATS
    shipped = json.loads((RELEASE / "caveats.json").read_text())
    for code in ("isra_buffers_excluded", "isra_inland_clip", "isra_not_protected_status", "isra_no_public_map"):
        assert shipped[code] == CAVEATS[code], code
    # 2026-12-06: the organizers told us to show ISRA, so no caveat may say it can't be shown.
    assert "does not allow showing" not in shipped["isra_no_public_map"]

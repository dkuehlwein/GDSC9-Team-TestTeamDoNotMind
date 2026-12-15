"""Tests for v2 marine wildlife ("What lives here"):
- Phase 1: Known for (IMMA & ISRA qualifying species with WoRMS/preferred common names)
- Phase 2: Recorded here (precomputed speciesgrids tables + not_available_yet fallback)
- Phase 3: Live OBIS for drawn areas (with failure -> unavailable, never 0)
- MCP `species_in_area` registered; in the chat for places and sites only (`CHAT_DROPPED_PARAMS`)
"""
from __future__ import annotations

from pathlib import Path
import shutil

import pytest

from ocean_core import species as sp
from ocean_core.release import Release
from pipeline.v2.adapters.species import build_species_tables, filter_species_row

ROOT = Path(__file__).resolve().parents[2]
REAL_RELEASE = ROOT / "release"


@pytest.fixture(autouse=True)
def _reset_species_caches():
    sp.clear_caches()
    yield
    sp.clear_caches()


def test_preferred_common_names_and_clean_latin():
    assert sp.clean_latin("Phoca vitulinavitulina") == "Phoca vitulina"
    assert sp.clean_latin("Balaenoptera acutorostrata spp.") == "Balaenoptera acutorostrata"
    m = sp.lookup_species_meta("Megaptera novaeangliae", fallback_group="mammals")
    assert m["common_name"] == "Humpback whale"
    assert m["group"] == "mammals"
    m2 = sp.lookup_species_meta("Cetorhinus maximus", fallback_group="sharks_rays")
    assert m2["common_name"] == "Basking shark"
    assert m2["group"] == "sharks_rays"


def test_survey_effort_uses_records_and_cell_coverage():
    # High record count + good cell coverage -> well surveyed
    e1 = sp.survey_effort(4200, cells_sampled=80, cells_total=100, first_year=1960, last_year=2023)
    assert e1["level"] == "well_surveyed"
    assert "80%" in e1["detail"]
    assert "1960–2023" in e1["detail"]

    # Low record count -> barely surveyed (calm label, never 0-claim)
    e2 = sp.survey_effort(12, cells_sampled=2, cells_total=200)
    assert e2["level"] == "barely_surveyed"
    assert "Fewer than 100 records" in e2["detail"]

    # Huge EEZ with 300 records across only 1% of cells -> barely surveyed
    e3 = sp.survey_effort(300, cells_sampled=10, cells_total=1000)
    assert e3["level"] == "barely_surveyed"


def test_known_for_real_release_imma_and_isra():
    if not (REAL_RELEASE / "tables" / "features_imma.parquet").exists():
        pytest.skip("no committed release tables")
    rel = Release(REAL_RELEASE)
    idx = sp._load_known_for_index(rel)
    imma_ids = [k for k, (ds, _) in idx.items() if ds == "imma"]
    isra_ids = [k for k, (ds, _) in idx.items() if ds == "isra"]
    assert len(imma_ids) > 100
    assert len(isra_ids) > 500

    # Site-level IMMA lookup
    res_imma = sp.get_species(rel, site_id=imma_ids[0])
    assert res_imma["known_for"]["status"] == "available"
    assert len(res_imma["known_for"]["species"]) >= 1
    assert res_imma["known_for"]["sources"] == ["imma"]

    # Site-level ISRA lookup respects include_isra flag
    res_isra = sp.get_species(rel, site_id=isra_ids[0], include_isra=True)
    assert len(res_isra["known_for"]["species"]) >= 1
    assert res_isra["known_for"]["isra_included"] is True

    res_no_isra = sp.get_species(rel, site_id=isra_ids[0], include_isra=False)
    assert res_no_isra["known_for"]["species"] == []


def test_recorded_not_available_yet_without_tables(rel):
    res = sp.get_species(rel, place_id="world")
    assert res["recorded"]["status"] == "not_available_yet"
    assert res["recorded"]["species_count"] is None
    assert res["recorded"]["threatened_count"] is None
    assert res["recorded"]["survey_effort"] is None


def test_pipeline_species_adapter_and_precomputed_query(rel, tmp_path):
    # Copy fixture release so we can attach synthetic v2 species tables cleanly
    rel_copy = tmp_path / "rel"
    shutil.copytree(rel.root, rel_copy)
    out_dir = rel_copy / "v2" / "tables"

    raw_rows = [
        # Valid CR shark
        {"h3": "c1", "kingdom": "Animalia", "marine": True, "AphiaID": 105865, "species": "Dipturus batis",
         "class": "Elasmobranchii", "category": "CR", "records": 40, "min_year": 1970, "max_year": 2022},
        # Valid VU fish
        {"h3": "c1", "kingdom": "Animalia", "marine": True, "AphiaID": 126436, "species": "Gadus morhua",
         "class": "Teleostei", "category": "VU", "records": 1200, "min_year": 1955, "max_year": 2023},
        # Pre-1950 singleton: kept in full list, hidden from headline cards
        {"h3": "c2", "kingdom": "Animalia", "marine": True, "AphiaID": 999001, "species": "Vagrantus antiquus",
         "class": "Teleostei", "category": "CR", "records": 1, "min_year": 1912, "max_year": 1912},
        # Dropped: non-Animalia
        {"h3": "c1", "kingdom": "Plantae", "marine": True, "AphiaID": 555001, "species": "Zostera marina",
         "records": 50},
        # Dropped: non-marine
        {"h3": "c1", "kingdom": "Animalia", "marine": False, "AphiaID": 555002, "species": "Canis lupus",
         "records": 10},
        # Dropped: uncertain name
        {"h3": "c1", "kingdom": "Animalia", "marine": True, "AphiaID": 555003, "species": "Gadus sp.",
         "records": 10},
    ]

    assert filter_species_row(raw_rows[3]) is None
    assert filter_species_row(raw_rows[4]) is None
    assert filter_species_row(raw_rows[5]) is None

    stats = build_species_tables(
        raw_rows,
        entity_cells={"world": {"c1", "c2", "c3"}},
        out_dir=out_dir,
        entity_total_cells={"world": 4},
    )
    assert stats["kept_rows"] == 3
    assert stats["species_catalog"] == 3
    assert stats["entities_summarised"] == 1

    rel2 = Release(rel_copy)
    res = sp.get_species(rel2, place_id="world")
    rec = res["recorded"]
    assert rec["status"] == "available"
    assert rec["species_count"] == 3
    assert rec["threatened_count"] == 3
    assert rec["survey_effort"]["level"] == "well_surveyed"
    assert rec["survey_effort"]["cells_sampled"] == 2
    assert rec["survey_effort"]["cells_total"] == 4

    # Pre-1950 singleton is excluded from headline cards, but present in full list
    hl_names = [x["scientific_name"] for x in rec["headline"]]
    assert "Dipturus batis" in hl_names
    assert "Gadus morhua" in hl_names
    assert "Vagrantus antiquus" not in hl_names

    all_names = [x["scientific_name"] for x in rec["items"]]
    assert "Vagrantus antiquus" in all_names

    # Filter by plain group
    sharks = sp.get_species(rel2, place_id="world", group="sharks_rays")
    assert sharks["recorded"]["total"] == 1
    assert sharks["recorded"]["items"][0]["common_name"] == "Common skate"


def test_species_for_area_live_obis_and_error_fallback():
    poly = {
        "type": "Polygon",
        "coordinates": [[[1.0, 54.0], [3.0, 54.0], [3.0, 55.2], [1.0, 55.2], [1.0, 54.0]]],
    }

    def fake_obis(wkt: str):
        assert wkt.startswith("POLYGON")
        return {
            "all": {
                "total": 2,
                "results": [
                    {"taxonID": 126436, "kingdom": "Animalia", "scientificName": "Gadus morhua",
                     "class": "Teleostei", "records": 500, "max_year": 2023},
                    {"taxonID": 105837, "kingdom": "Animalia", "scientificName": "Cetorhinus maximus",
                     "class": "Elasmobranchii", "records": 12, "max_year": 2022},
                ],
            },
            "redlist": {
                "total": 2,
                "results": [
                    {"taxonID": 105837, "kingdom": "Animalia", "scientificName": "Cetorhinus maximus",
                     "class": "Elasmobranchii", "category": "EN", "records": 12, "max_year": 2022},
                    {"taxonID": 126436, "kingdom": "Animalia", "scientificName": "Gadus morhua",
                     "class": "Teleostei", "category": "VU", "records": 500, "max_year": 2023},
                ],
            },
        }

    ok = sp.species_for_area(poly, obis_fetcher=fake_obis)
    assert ok["recorded"]["status"] == "available"
    assert ok["recorded"]["source"] == "live_obis"
    assert ok["recorded"]["source_label"] == "Live from OBIS"
    assert ok["recorded"]["species_count"] == 2
    assert ok["recorded"]["threatened_count"] == 2
    # EN comes before VU
    assert ok["recorded"]["headline"][0]["common_name"] == "Basking shark"
    assert ok["recorded"]["headline"][1]["common_name"] == "Atlantic cod"

    # Failure must return unavailable with null counts, never 0
    def failing_obis(_wkt: str):
        raise RuntimeError("OBIS down")

    fail = sp.species_for_area(poly, obis_fetcher=failing_obis)
    assert fail["recorded"]["status"] == "unavailable"
    assert fail["recorded"]["species_count"] is None
    assert fail["recorded"]["threatened_count"] is None
    assert "unavailable" in (fail["recorded"]["note"] or "").lower()


def test_api_species_route_and_mcp_registration(client):
    r = client.get("/api/v2/species", params={"place_id": "world"})
    assert r.status_code == 200
    body = r.json()
    assert body["entity_id"] == "world"
    assert "known_for" in body and "recorded" in body

    # Bad call: neither place_id nor site_id -> 400
    r_bad = client.get("/api/v2/species")
    assert r_bad.status_code == 400

    # /api/v2/datasets includes OBIS speciesgrids row on a v2 release
    if (REAL_RELEASE / "v2" / "manifest.json").exists():
        from ocean_core import v2 as v2core
        real_rel = Release(REAL_RELEASE)
        real_v2 = v2core.V2Release(REAL_RELEASE / "v2")
        ds = v2core.v2_datasets(rel=real_rel, v2=real_v2)["datasets"]
        sp_ds = next((d for d in ds if d["dataset_id"] == "species"), None)
        assert sp_ds is not None
        assert sp_ds["group"] == "ecology"
        assert "CC BY-NC 4.0" in (sp_ds["licence"] or "")

    # MCP tool registered; in the chat for places and sites only (package 8, 2026-12-14)
    from backend.api import chat
    from backend.api.mcp_server import TOOL_NAMES
    assert "species_in_area" in TOOL_NAMES
    assert "species_in_area" not in chat.EXCLUDED_TOOLS
    assert chat.CHAT_DROPPED_PARAMS["species_in_area"] == ("geojson",)


def test_redlist_category_comes_from_committed_table_when_snapshot_has_none():
    # The 20261014 speciesgrids snapshot has no `category` column (2026-12-13 bug: Greece showed
    # "no threatened species" next to sperm whale, fin whale and monk seal cards).
    row = {"h3": "c1", "kingdom": "Animalia", "marine": True, "AphiaID": 137119,
           "species": "Physeter macrocephalus", "class": "Mammalia", "records": 61}
    assert filter_species_row(row)["redlist_category"] == "VU"
    # A category on the row itself still wins.
    assert filter_species_row({**row, "category": "EN"})["redlist_category"] == "EN"


def test_headline_puts_named_animals_before_latin_only_ones():
    items = [
        {"scientific_name": "Obscurus piscis", "common_name": None, "group": "fish",
         "redlist_category": "CR", "records": 300},
        {"scientific_name": "Physeter macrocephalus", "common_name": "Sperm whale", "group": "mammals",
         "redlist_category": "VU", "records": 61},
        {"scientific_name": "Tursiops truncatus", "common_name": "Bottlenose dolphin", "group": "mammals",
         "redlist_category": None, "records": 4160},
    ]
    order = [x["scientific_name"] for x in sorted(items, key=sp.headline_sort_key)]
    assert order == ["Physeter macrocephalus", "Tursiops truncatus", "Obscurus piscis"]


@pytest.mark.skipif(not (REAL_RELEASE / "v2" / "tables" / "species_summaries.parquet").exists(),
                    reason="no species tables in the release")
def test_release_counts_threatened_species_in_greece():
    rel = Release(REAL_RELEASE)
    rec = sp.get_species(rel, place_id="country:GRC")["recorded"]
    assert rec["threatened_count"] and rec["threatened_count"] > 0
    names = {x["common_name"] for x in rec["headline"]}
    assert {"Sperm whale", "Fin whale"} <= names


@pytest.mark.skipif(not (REAL_RELEASE / "v2" / "tables" / "species_summaries.parquet").exists(),
                    reason="no species tables in the release")
@pytest.mark.parametrize("key", ["wdpa-mpa:555637887", "wdpa:555637887"])
def test_mpa_site_is_named_and_never_zero(key):
    """2026-12-13: the Saguenay-St. Lawrence marine park's Wildlife tab said
    "Wildlife in wdpa-mpa:555637887" with 0 kinds. Site scope: real name; a count of its own
    (species build from 2026-12-13 on) or null counts with not_assessed, never 0."""
    rel = Release(REAL_RELEASE)
    res = sp.get_species(rel, site_id=key)
    assert res["scope"] == "site"
    assert res["entity_id"] == "wdpa-mpa:555637887"
    assert res["name"] == "Parc marin du Saguenay-Saint-Laurent"
    assert res["kind"] == "site:wdpa-mpa"
    rec = res["recorded"]
    if rec["status"] == "not_assessed":
        assert rec["species_count"] is None and rec["threatened_count"] is None
        assert rec["note"]
    else:
        assert rec["status"] == "available" and rec["species_count"] > 0


def test_summaries_are_read_on_demand_not_held_in_memory(tmp_path):
    """33,000 summary rows as dicts were ~230 MB; the server reads one entity at a time."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    path = tmp_path / "species_summaries.parquet"
    pq.write_table(pa.table({"entity_id": ["a", "b", "wdpa-mpa:1"], "species_count": [1, 2, 3]}), path,
                   row_group_size=1)
    s = sp._Summaries(path)
    assert s.get("wdpa-mpa:1")["species_count"] == 3
    assert s.get("missing") is None
    assert len(s._lru) == 2


@pytest.mark.skipif(not (REAL_RELEASE / "v2" / "tables" / "species_summaries.parquet").exists(),
                    reason="no species tables in the release")
def test_place_scope_is_labelled_place_and_important_site_keeps_its_counts():
    rel = Release(REAL_RELEASE)
    assert sp.get_species(rel, place_id="country:GRC")["scope"] == "place"
    site = sp.get_species(rel, site_id="ebsa:WC_13")
    assert site["scope"] == "site" and site["name"] == "Sargasso Sea"
    assert site["recorded"]["status"] == "available" and site["recorded"]["species_count"] > 0


@pytest.mark.skipif(not (REAL_RELEASE / "v2" / "tables" / "features_seamounts.parquet").exists(),
                    reason="no v2 deep-sea tables in the release")
def test_get_site_opens_seamounts_and_vents():
    """?site=seamounts:… must resolve after a reload too, not only from a map popup."""
    from ocean_core.errors import NotFound
    from ocean_core.gaps import get_site

    rel = Release(REAL_RELEASE)
    s = get_site(rel, "seamounts", "seamounts:S1")
    assert s["dataset"] == "seamounts" and s["kind"] == "seamount" and s["name"]
    assert get_site(rel, "seamounts", "S1")["id"] == "seamounts:S1"
    with pytest.raises(NotFound):
        get_site(rel, "seamounts", "no-such-seamount")

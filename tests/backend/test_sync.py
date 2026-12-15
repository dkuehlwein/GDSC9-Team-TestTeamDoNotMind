"""The API, the MCP server, /llms.txt and the Ask chat describe the same service.

Each client of the data layer has its own text (llms.txt, MCP instructions and tool docs, the
chat's system prompt and UI tools, response models). These checks fail when one of them drifts
from the release or from the code: a tool, indicator, dataset, layer or view that one side
knows and another does not, a response model that strips a field the core returns, or a
caveat that still announces an old date.
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import get_args

import pytest

from backend.api import models
from backend.api.mcp_server import INSTRUCTIONS, TOOL_NAMES, mcp
from backend.api.routes.api import LAYER_MODES, MAP_VIEWS
from ocean_core.indicators import INDICATORS

ROOT = Path(__file__).resolve().parents[2]
REAL_RELEASE = ROOT / "release"


@pytest.fixture(scope="module")
def llms(client) -> str:
    return client.get("/llms.txt").text


@pytest.fixture(scope="module")
def tool_list():
    import anyio
    return anyio.run(mcp.list_tools)


def test_llms_txt_lists_exactly_the_mcp_tools(llms, tool_list):
    m = re.search(r"Tools: ([a-z_, \n]+)\.", llms)
    assert m, "llms.txt has no MCP tool list"
    listed = {t.strip() for t in m.group(1).replace("\n", " ").split(",")}
    served = {t.name for t in tool_list}
    assert listed == served == set(TOOL_NAMES)


def test_indicator_names_agree_everywhere(llms, tool_list):
    assert set(get_args(models.IndicatorName)) == set(INDICATORS)
    assert set(get_args(models.IndicatorResult.model_fields["indicator"].annotation)) == set(INDICATORS)
    explain = next(t for t in tool_list if t.name == "explain_indicator")
    for name in INDICATORS:
        assert name in llms, f"llms.txt does not explain {name}"
        assert name in explain.description, f"explain_indicator does not name {name}"


@pytest.mark.parametrize("root", ["fixture", "real"])
def test_every_release_dataset_is_known_to_the_models(rel, root):
    path = rel.root if root == "fixture" else REAL_RELEASE
    if not (path / "datasets.json").exists():
        pytest.skip("no committed release")
    ids = {d["dataset_id"] for d in json.loads((path / "datasets.json").read_text(encoding="utf-8"))}
    assert ids <= set(get_args(models.DatasetId)), "add the new dataset id to models.DatasetId"


def test_llms_txt_names_every_dataset_layer_and_view(rel, llms):
    for d in rel.datasets:
        assert d["dataset_id"] in llms
    for layer_id in rel.layers:
        assert layer_id in llms, f"llms.txt does not list layer {layer_id}"
    for v in MAP_VIEWS + LAYER_MODES:
        assert v in llms, f"llms.txt does not mention {v}"


def test_map_views_match_mcp_and_chat(tool_list):
    from backend.api.chat import ui_tool_specs
    map_link = next(t for t in tool_list if t.name == "map_link").parameters["properties"]
    enum = next(a["enum"] for a in map_link["view"]["anyOf"] if "enum" in a)
    assert set(enum) == set(MAP_VIEWS)
    enum = next(a["enum"] for a in map_link["layer_mode"]["anyOf"] if "enum" in a)
    assert set(enum) == set(LAYER_MODES)
    set_filters = next(s for s in ui_tool_specs() if s["toolSpec"]["name"] == "set_filters")
    props = set_filters["toolSpec"]["inputSchema"]["json"]["properties"]
    assert set(props["view"]["enum"]) == set(MAP_VIEWS) and set(props["layermode"]["enum"]) == set(LAYER_MODES)


def test_pressure_is_explained_to_agents_and_the_chat(llms):
    from backend.api.chat import SYSTEM_PROMPT
    for text in (INSTRUCTIONS, SYSTEM_PROMPT, llms):
        assert "pressure_level" in text and "not proof of no fishing" in text
        assert "fishing_intensity" in text


def test_upload_limits_in_mcp_doc_follow_the_code(tool_list):
    from ocean_core.uploads import MAX_BYTES, MAX_FEATURES
    doc = next(t for t in tool_list if t.name == "upload_geojson").description
    assert f"{MAX_BYTES // (1024 * 1024)} MB" in doc and f"{MAX_FEATURES:,} features" in doc


# -- response models must not strip what the core returns -----------------------------------
@pytest.fixture(scope="module")
def pressure_rel(tmp_path_factory, rel):
    """The fixture release plus GFW pressure tables, including per-site pressure."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    from ocean_core.release import Release

    root = tmp_path_factory.mktemp("sync") / "release"
    shutil.copytree(rel.root, root)
    t = root / "tables"
    pq.write_table(pa.table({"unit_id": pa.array([1], pa.int32()), "combo_id": pa.array([0], pa.int32()),
                             "geartype": ["trawlers"], "fishing_hours": [100.0]}), t / "pressure_faces.parquet")
    (t / "pressure_meta.json").write_text(json.dumps(
        {"window": [2020, 2024], "level_thresholds": {"medium": 0.1, "high": 0.2, "very_high": 0.5}}))
    site = rel.sites[0]
    pq.write_table(pa.table({"feature_id": [str(site["feature_id"])], "fishing_hours": [42.0],
                             "fishing_intensity": [0.5]}), t / "pressure_sites.parquet")
    ds = [d for d in json.loads((root / "datasets.json").read_text(encoding="utf-8")) if d.get("dataset_id") != "gfw"]
    ds.append({"dataset_id": "gfw", "category": "pressure", "version": "3.0.0", "status": "available",
               "caveats": ["gfw_ais_coverage"]})
    (root / "datasets.json").write_text(json.dumps(ds))
    return Release(root)


def test_site_pressure_survives_rest_model_and_gaps(pressure_rel, rel):
    from ocean_core.gaps import get_gaps, get_site
    s = pressure_rel.sites[0]
    out = get_site(pressure_rel, s["dataset_id"], str(s["feature_id"]))
    assert set(out) - {"places"} <= set(models.SiteResponse.model_fields), "SiteResponse would drop fields"
    dumped = models.SiteResponse.model_validate(out).model_dump()
    assert dumped["fishing_hours"] == 42.0 and dumped["fishing_intensity"] == 0.5
    # without pressure tables the keys are there and null (never 0, never missing)
    plain = get_site(rel, s["dataset_id"], str(s["feature_id"]))
    assert plain["fishing_hours"] is None and plain["fishing_intensity"] is None
    rows = get_gaps(rel, ["country:AAA"], limit=5)["sites"]
    assert rows and all("fishing_intensity" in r and r["fishing_intensity"] is None for r in rows)


def test_report_carries_the_pressure_columns(client):
    from backend.api.routes.report import PRESSURE_COLUMNS
    header = client.get("/api/report?place_id=country:AAA").text.splitlines()[2].split(",")
    assert set(PRESSURE_COLUMNS) <= set(header)
    row = client.get("/api/report?place_id=country:AAA&format=json").json()["rows"][0]
    assert row["pressure_level_status"] == "not_available_yet" and row["pressure_class"] is None


# -- dates: one schedule, no stale copies ----------------------------------------------------
def test_caveats_do_not_contradict_dataset_dates():
    """A caveat that an upcoming dataset carries and that names a date must name that dataset's
    release_date (the GFW caveat said 2026-12-05 after the date moved to 2026-11-29). The same
    check on the pipeline's own texts is in tests/pipeline/test_adapters.py."""
    if not (REAL_RELEASE / "datasets.json").exists():
        pytest.skip("no committed release")
    datasets = json.loads((REAL_RELEASE / "datasets.json").read_text(encoding="utf-8"))
    caveats = json.loads((REAL_RELEASE / "caveats.json").read_text(encoding="utf-8"))
    for d in datasets:
        if d.get("status") == "available" or not d.get("release_date"):
            continue
        for code in d.get("caveats") or []:
            dates = re.findall(r"\d{4}-\d{2}-\d{2}", caveats.get(code, ""))
            assert all(x == d["release_date"][:10] for x in dates), (
                f"release/caveats.json '{code}' says {dates}, but {d['dataset_id']} is due {d['release_date']}")


def test_glossary_never_promises_a_past_date():
    from datetime import date

    from ocean_core.glossary import upcoming_date
    assert upcoming_date("2026-12-05", today=date(2026, 11, 29)) == "2026-12-05"
    assert upcoming_date("2026-11-29", today=date(2026, 11, 29)) == "2026-11-29"
    assert upcoming_date("2026-11-29", today=date(2026, 11, 30)) is None
    assert upcoming_date(None) is None

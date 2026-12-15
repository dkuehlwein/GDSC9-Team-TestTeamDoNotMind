"""Rules that the backend and the map style must apply identically. Each lives in
ocean_core/release.py and again in frontend/src/layers.ts (and
pipeline/build/sites.py for the gap rule); this fails when they drift."""
import re
from pathlib import Path

from ocean_core import release

LAYERS_TS = Path(__file__).resolve().parents[2] / "frontend" / "src" / "layers.ts"


def _ts_const(name: str) -> float:
    m = re.search(rf"export const {name}\s*=\s*([0-9.eE+-]+)\s*;", LAYERS_TS.read_text(encoding="utf-8"))
    assert m, f"{name} not found in {LAYERS_TS}"
    return float(m.group(1))


def test_gap_rule_matches_frontend():
    assert _ts_const("GAP_MAX_SHARE") == release.GAP_MAX_SHARE


def test_well_protected_rule_matches_frontend():
    assert _ts_const("WELL_PROTECTED_MIN_SHARE") == release.WELL_PROTECTED_MIN_SHARE


def test_gap_rule_matches_pipeline():
    sites = Path(__file__).resolve().parents[2] / "pipeline" / "build" / "sites.py"
    m = re.search(r"^GAP_MAX_SHARE\s*=\s*([0-9.eE+-]+)", sites.read_text(encoding="utf-8"), re.M)
    assert m and float(m.group(1)) == release.GAP_MAX_SHARE

"""GET /quality/report - defect counts (starter shape), summed over the release's
quality/<dataset_id>.json reports."""
from __future__ import annotations

from fastapi import APIRouter

from ocean_core import catalog, get_release

router = APIRouter(tags=["compat"])


@router.get("/quality/report")
def get_quality_report() -> dict:
    return catalog.compat_quality_report(get_release())

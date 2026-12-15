"""GET /stats/summary - raw record counts per source (starter shape, from
release/tables/source_counts.json)."""
from __future__ import annotations

from fastapi import APIRouter

from ocean_core import catalog, get_release

router = APIRouter(tags=["compat"])


@router.get("/stats/summary")
def get_stats_summary() -> dict:
    return catalog.compat_stats_summary(get_release())

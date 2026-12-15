"""GET /regions - starter-shaped GeoJSON for the demo map.

The server holds no geometry (memory budget), so each feature is its bounding box,
marked `geometry_kind: "bbox"`. Real shapes are served as PMTiles under /tiles.
"""
from __future__ import annotations

from fastapi import APIRouter, Query

from ocean_core import catalog, get_release

router = APIRouter(tags=["compat"])


@router.get("/regions")
def get_regions(
    week: int = Query(1, ge=1, le=5, description="Kept for starter compatibility; the current release is used"),
    dataset: str | None = Query(None, description="Filter to one dataset, e.g. WDPA/EBSA/MPATLAS or a dataset_id"),
    limit: int = Query(300, ge=1, le=5000, description="Max features to return"),
) -> dict:
    return catalog.compat_regions(get_release(), dataset, limit)

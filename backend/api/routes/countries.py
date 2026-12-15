"""GET /countries and GET /countries/{iso3}/summary (starter shapes, from release/).

`/countries` lists every ISO3 code that has at least one WDPA record (MPA or OECM);
the summary counts those records and sums their reported area, like the starter's
ground truth.
"""
from __future__ import annotations

from fastapi import APIRouter

from ocean_core import NotFound, catalog, get_release

router = APIRouter(tags=["compat"])


@router.get("/countries")
def get_countries() -> dict:
    return catalog.compat_countries(get_release())


@router.get("/countries/{iso3}/summary")
def get_country_summary(iso3: str) -> dict:
    summary = catalog.compat_country_summary(get_release(), iso3)
    if summary is None:
        raise NotFound(f"No data ingested for ISO3 '{iso3.upper()}'", hint="GET /countries lists valid codes.",
                       code="country_not_found")
    return summary

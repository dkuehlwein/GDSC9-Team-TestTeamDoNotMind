"""v2 routes under /api/v2 (docs/wiki/v2-app.md "API").

GET handlers are plain `def` (threadpool) and cached like v1 by EdgeMiddleware (every GET
under /api). POST /api/v2/analyze-area is never cached (the middleware only caches GET).
"""
from __future__ import annotations

import json
from typing import Literal

from fastapi import APIRouter, Query, Request
from fastapi.concurrency import run_in_threadpool

from backend.api.models import ErrorResponse
from ocean_core import v2 as core
from ocean_core.errors import InvalidParameter
from ocean_core.uploads import MAX_BYTES, UploadTooLarge

router = APIRouter(prefix="/api/v2", tags=["v2"], responses={400: {"model": ErrorResponse},
                                                              404: {"model": ErrorResponse}})


def _tile_layers() -> list[str] | None:
    from backend.api.static import tiles_layers
    try:
        return tiles_layers()
    except Exception:  # noqa: BLE001 - unknown: the row just lacks tiles_available
        return None


@router.get("/datasets", operation_id="v2ListDatasets",
            summary="v1 and v2 datasets with plain names, groups, licences and permissions")
def v2_datasets():
    return core.v2_datasets(tile_layers=_tile_layers())


@router.get("/metrics", operation_id="v2ListMetrics",
            summary="Context metrics (metrics.json) plus the spatial metric definitions")
def v2_metrics():
    return core.v2_metrics()


@router.get("/context", operation_id="v2PlaceContext",
            summary="Place dossier: habitats, human use, governance (three cards, no composite score)")
def v2_context(place_id: str = Query(..., max_length=200, description="country:FJI, eez:<MRGID>, highseas:<slug>, "
                                                                      "iho:<slug>, region:<slug>, world, bioregion:<slug>"),
               include_territories: bool = Query(True, description="Include a country's overseas territories")):
    return core.place_context(place_id, include_territories)


@router.get("/neighbours", operation_id="v2Neighbours",
            summary="Countries whose waters touch a country, territory or EEZ (home waters first)")
def v2_neighbours(place_id: str = Query(..., max_length=200, description="country:FRA, country:GUF, eez:<MRGID>"),
                  limit: int = Query(8, ge=1, le=50)):
    from ocean_core import get_release
    from ocean_core.countries import neighbours
    return neighbours(get_release(), place_id, limit)


@router.get("/drivers", operation_id="v2CountryDrivers",
            summary="What holds a place back from 30x30: distance to 30% and six plain checks (no score)")
def v2_drivers(place_id: str = Query(..., max_length=200, description="country:SEN, eez:<MRGID>, iho:<slug>, ..."),
               include_territories: bool = Query(True, description="Include a country's overseas territories")):
    from ocean_core import get_release
    from ocean_core.countries import country_drivers
    return country_drivers(get_release(), place_id, include_territories)


@router.get("/progress", operation_id="v2ProtectionProgress",
            summary="Protection over the years and the pace toward 30% by 2030 (designated and fully/highly)")
def v2_progress(place_id: list[str] | None = Query(None, description="Default the whole ocean (world)"),
                include_territories: bool = Query(True, description="Include a country's overseas territories"),
                include_disputed: bool = Query(False),
                from_year: int = Query(2000, ge=1900, le=2100, description="First year of the series")):
    from ocean_core import get_release
    from ocean_core.progress import protection_progress
    return protection_progress(get_release(), place_id, include_territories, include_disputed, from_year)


@router.get("/deep-sea", operation_id="v2SearchDeepSea",
            summary="Seamounts or hydrothermal vent fields, filtered by place, protection, mining and high seas")
def v2_deep_sea(kind: Literal["seamount", "vent"] = Query("seamount", description="seamount or vent"),
                place_id: str | None = Query(None, max_length=200, description="Only features in this place"),
                unprotected: bool | None = Query(None, description="true = gaps (protected_share < 0.001)"),
                mining: bool | None = Query(None, description="true = inside an ISA exploration contract"),
                high_seas: bool | None = Query(None, description="true = (mostly) on the high seas"),
                sort: Literal["area", "depth", "name", "protected_share"] | None = Query(
                    None, description="Default: area for seamounts, name for vents"),
                include_territories: bool = Query(True),
                limit: int = Query(50, ge=1, le=core.MAX_DEEP_SEA_LIMIT),
                offset: int = Query(0, ge=0)):
    return core.search_deep_sea(kind, place_id, unprotected, mining, high_seas, sort, limit, offset,
                                include_territories)


@router.get("/bioregions", operation_id="v2Bioregions",
            summary="Marine ecoregions (MEOW) and pelagic provinces (PPOW) with their protection")
def v2_bioregions(kind: Literal["meow", "ppow", "all"] = Query("all"),
                  max_pct: float | None = Query(None, ge=0, le=1, description="Only bioregions at most this share protected"),
                  sort: Literal["pct_protected", "name", "area_km2"] = Query("pct_protected"),
                  limit: int = Query(core.MAX_BIOREGION_LIMIT, ge=1, le=core.MAX_BIOREGION_LIMIT),
                  offset: int = Query(0, ge=0)):
    return core.bioregions(kind, max_pct, sort, limit, offset)


@router.get("/choropleth", operation_id="v2Choropleth",
            summary="Country-shade values for one metric, keyed like the eez tiles (place_id / country_id)")
def v2_choropleth(metric_id: str = Query(..., max_length=100, description="e.g. wgi.rl, iuu.overall, "
                                                                          "dark.dark_fleet_share, ohi.index")):
    return core.choropleth(metric_id)


def _release_id() -> str | None:
    from ocean_core import manifest_release_id
    try:
        return manifest_release_id()
    except Exception:  # noqa: BLE001 - briefs are static files; serve them without a release too
        return None


@router.get("/briefs", operation_id="v2ListBriefs",
            summary="Research briefs for shortlisted places (agent-researched, every number and quote checked)")
def v2_briefs():
    from ocean_core.briefs import list_briefs
    return list_briefs(_release_id())


@router.get("/briefs/{brief_id}", operation_id="v2GetBrief",
            summary="One research brief: numbers (with the MCP call that gives each), findings with quotes, sources")
def v2_brief(brief_id: str):
    from ocean_core.briefs import get_brief
    return get_brief(brief_id, _release_id())


@router.get("/cases", operation_id="v2ListCases",
            summary="Ocean Case Files: the /play game's cases (real places, scripted questions, checked numbers)")
def v2_cases():
    from ocean_core.cases import list_cases
    return list_cases(_release_id())


@router.get("/cases/{case_id}", operation_id="v2GetCase",
            summary="One case as the player sees it: story, candidate sites, evidence slots, questions (no answers)")
def v2_case(case_id: str):
    from ocean_core.cases import get_case
    from ocean_core.release import get_release
    return get_case(get_release(), case_id)


@router.post("/cases/{case_id}/score", operation_id="v2ScoreCase",
             summary="Stars for a drawn park: the area is checked like Draw area (approximate); not cached")
async def v2_score_case(case_id: str, request: Request):
    """Body: {"geojson": Polygon | Feature | FeatureCollection, "slots": {"wildlife": metric_id | null,
    "human": …, "governance": …}}. Same size limits as POST /api/v2/analyze-area."""
    from fastapi.responses import JSONResponse

    from ocean_core.cases import score_case
    raw = await request.body()
    if len(raw) > MAX_BYTES + 1024:
        raise UploadTooLarge(f"Request body is {len(raw):,} bytes; the limit is {MAX_BYTES:,} bytes (5 MB).",
                             hint="Simplify the polygon.", code="area_too_large")
    try:
        body = json.loads(raw or b"null")
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise InvalidParameter("The body is not valid JSON", hint='POST {"geojson": {...}, "slots": {...}}',
                               code="invalid_json")
    if not isinstance(body, dict) or "geojson" not in body:
        raise InvalidParameter('The body needs a "geojson" field', hint='POST {"geojson": {...}, "slots": {...}}')
    res = await run_in_threadpool(score_case, case_id, body["geojson"], body.get("slots"))
    return JSONResponse(res, headers={"Cache-Control": "no-store"})


@router.get("/shortlist", operation_id="v2ShortlistWhatIf",
            summary="What if these important sites were protected: a place's protection before and after")
def v2_shortlist(site_id: list[str] = Query(..., description="Important-site ids (ebsa:…, imma:…, kba:…, isra:…), "
                                                             "repeat or comma-separate; at most 25"),
                 scope: str = Query("world", max_length=200, description="Place whose protection total the gain "
                                                                         "counts toward: world, country:FJI, highseas:all…"),
                 include_territories: bool = Query(True)):
    return core.shortlist_what_if(site_id, scope, include_territories)


@router.get("/priorities", operation_id="v2RankPriorities",
            summary="Unified 3-pillar priority leaderboard across wildlife sites, ocean ecosystems, or deep-sea features")
def v2_priorities(
    scope: Literal["sites", "ecosystems", "deep_sea"] = Query("sites"),
    strategy: Literal["balanced", "urgent_threats", "easier_to_enforce", "wildlife_first", "custom"] = Query("balanced"),
    w_wildlife: float | None = Query(None, ge=0, le=3),
    w_human: float | None = Query(None, ge=0, le=3),
    w_governance: float | None = Query(None, ge=0, le=3),
    human_mode: Literal["threat", "conflict"] | None = Query(None),
    gov_mode: Literal["enforce", "support"] | None = Query(None),
    dataset_weights: str | None = Query(None, max_length=500, description="Comma-separated id:weight pairs"),
    place_id: str | None = Query(None, max_length=200),
    dataset: str | None = Query(None, max_length=200),
    unprotected: bool | None = Query(None),
    mining: bool | None = Query(None),
    high_seas: bool | None = Query(None),
    kind: str | None = Query(None, max_length=40),
    q: str | None = Query(None, max_length=200),
    include_territories: bool = Query(True),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    from ocean_core.priorities import rank_priorities
    return rank_priorities(
        scope=scope, strategy=strategy, w_wildlife=w_wildlife, w_human=w_human, w_governance=w_governance,
        human_mode=human_mode, gov_mode=gov_mode, dataset_weights=dataset_weights, place_id=place_id,
        dataset=dataset, unprotected=unprotected, mining=mining, high_seas=high_seas, kind=kind, q=q,
        include_territories=include_territories, limit=limit, offset=offset,
    )


@router.post("/analyze-area", operation_id="v2AnalyzeArea",
             summary="Statistics for a drawn or uploaded polygon (approximate, 0.1° sea grid); not cached")
async def v2_analyze_area(request: Request):
    """Body: {"geojson": Feature | FeatureCollection | Polygon | MultiPolygon, "include_territories": true}.
    Same size limits as POST /api/upload."""
    cl = request.headers.get("content-length")
    if cl and cl.isdigit() and int(cl) > MAX_BYTES + 1024:
        raise UploadTooLarge(f"Request body is {int(cl):,} bytes; the limit is {MAX_BYTES:,} bytes (5 MB).",
                             hint="Simplify the polygon.", code="area_too_large")
    raw = await request.body()
    if len(raw) > MAX_BYTES + 1024:
        raise UploadTooLarge(f"Request body is {len(raw):,} bytes; the limit is {MAX_BYTES:,} bytes (5 MB).",
                             hint="Simplify the polygon.", code="area_too_large")
    try:
        body = json.loads(raw or b"null")
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise InvalidParameter("The body is not valid JSON", hint='POST {"geojson": {...}}', code="invalid_json")
    if not isinstance(body, dict) or "geojson" not in body:
        raise InvalidParameter('The body needs a "geojson" field',
                               hint='POST {"geojson": {"type": "Polygon", "coordinates": [...]}}')
    terr = body.get("include_territories", True)
    if not isinstance(terr, bool):
        raise InvalidParameter("include_territories must be true or false")
    res = await run_in_threadpool(core.analyze_area, body["geojson"], terr, raw_bytes=len(raw))
    from fastapi.responses import JSONResponse
    return JSONResponse(res, headers={"Cache-Control": "no-store"})


@router.get("/species", operation_id="v2Species",
            summary="Marine wildlife recorded and named (IMMA/ISRA) for a place or important site")
def v2_species(
    place_id: str | None = Query(None, max_length=200, description="Place id, e.g. iho:north-sea, country:FRA, world"),
    site_id: str | None = Query(None, max_length=200, description="Site key <layer>:<id>: ebsa:, imma:, kba:, isra: (counted), wdpa-mpa:, wdpa-oecm:, seamounts:, vents: (named, counts not measured yet)"),
    place: str | None = Query(None, max_length=200, description="Alias for place_id"),
    site: str | None = Query(None, max_length=200, description="Alias for site_id"),
    group: str | None = Query(None, max_length=40, description="Plain group filter: fish, sharks_rays, mammals, seabirds, turtles, corals, cephalopods, invertebrates, other"),
    threatened_only: bool = Query(False, description="Only IUCN threatened species (CR, EN, VU)"),
    q: str | None = Query(None, max_length=120, description="Search common or Latin name"),
    include_isra: bool = Query(True, description="Include ISRA shark/ray qualifying species"),
    include_territories: bool = Query(True),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    from ocean_core.species import get_species
    return get_species(
        place_id=place_id or place,
        site_id=site_id or site,
        group=group,
        threatened_only=threatened_only,
        q=q,
        include_isra=include_isra,
        include_territories=include_territories,
        limit=limit,
        offset=offset,
    )


@router.post("/species/area", operation_id="v2SpeciesForArea",
             summary="Marine species recorded inside a drawn or uploaded polygon (live from OBIS, server-cached)")
async def v2_species_area(request: Request):
    """Body: {"geojson": Feature | FeatureCollection | Polygon | MultiPolygon, "group"?: ..., "threatened_only"?: false, "q"?: ..., "limit"?: 50, "offset"?: 0}."""
    from fastapi.responses import JSONResponse
    from ocean_core.species import species_for_area

    cl = request.headers.get("content-length")
    if cl and cl.isdigit() and int(cl) > MAX_BYTES + 1024:
        raise UploadTooLarge(f"Request body is {int(cl):,} bytes; the limit is {MAX_BYTES:,} bytes (5 MB).",
                             hint="Simplify the polygon.", code="area_too_large")
    raw = await request.body()
    if len(raw) > MAX_BYTES + 1024:
        raise UploadTooLarge(f"Request body is {len(raw):,} bytes; the limit is {MAX_BYTES:,} bytes (5 MB).",
                             hint="Simplify the polygon.", code="area_too_large")
    try:
        body = json.loads(raw or b"null")
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise InvalidParameter("The body is not valid JSON", hint='POST {"geojson": {...}}', code="invalid_json")
    if not isinstance(body, dict) or "geojson" not in body:
        raise InvalidParameter('The body needs a "geojson" field',
                               hint='POST {"geojson": {"type": "Polygon", "coordinates": [...]}}')

    res = await run_in_threadpool(
        species_for_area,
        body["geojson"],
        group=body.get("group"),
        threatened_only=bool(body.get("threatened_only", False)),
        q=body.get("q"),
        limit=int(body.get("limit", 50)),
        offset=int(body.get("offset", 0)),
    )
    return JSONResponse(res, headers={"Cache-Control": "no-store"})

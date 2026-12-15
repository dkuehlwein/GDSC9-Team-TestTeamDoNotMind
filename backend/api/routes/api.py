"""Contract routes under /api (docs/wiki/contracts.md "HTTP API").

Handlers are plain `def`, so FastAPI runs them in its threadpool and the event loop
(and /health) never waits on a release load or a large scope sum.
"""
from __future__ import annotations

import os
from typing import Literal
from urllib.parse import urlencode

from fastapi import APIRouter, Query, Request

from backend.api.models import (CaveatsResponse, CompareResponse, DatasetsResponse, ErrorResponse, ExplainResponse,
                                 GapsResponse, HelpResponse, IndicatorsResponse, MapLinkResponse, OverlapResponse,
                                 PlaceDetail, PlacesResponse, SiteResponse, SiteSearchResponse, WellProtectedResponse)
from ocean_core import catalog, get_release
from ocean_core.errors import InvalidParameter
from ocean_core.gaps import get_gaps
from ocean_core.indicators import INDICATORS, compare_places, compute_indicators, explain_indicator
from ocean_core.places import get_place, place_detail, search_places_result, split_ids

router = APIRouter(prefix="/api", tags=["api"], responses={400: {"model": ErrorResponse},
                                                          404: {"model": ErrorResponse}})

PlaceIds = Query(..., description="One or more place ids. Repeat or comma-separate: "
                                  "place_id=country:FRA&place_id=eez:5677. A bare ISO3 (FRA) means country:FRA.")
Layers = Query(None, description="Layer OR dataset ids to count (repeat or comma-separate); default per indicator. "
                                 "A dataset id (wdpa-mpa, ebsa) expands to its layers.")
IncludeTerritories = Query(True, description="Include a country's overseas territories in the scope (default true).")
IncludeDisputed = Query(False, description="Count waters claimed by more than one country (Marine Regions "
                                           "'Overlapping claim', e.g. Falklands / Malvinas) for every claimant. "
                                           "Default false: left out of country figures (WWF office hours).")


@router.get("/places", response_model=PlacesResponse, operation_id="searchPlaces",
            summary="Search places by name, alias or ISO3")
def api_places(
    q: str | None = Query(None, max_length=200,
                          description="Name, alias, demonym or ISO3; fuzzy, accent/case-insensitive"),
    kind: Literal["country", "eez", "iho", "region", "subregion", "highseas", "world"] | None =
        Query(None, description="Restrict to one place kind"),
    limit: int = Query(10, ge=1, le=500, description="Max results; up to 500 so a client can list every country"),
):
    return search_places_result(get_release(), q, kind, limit)


@router.get("/places/{place_id:path}", response_model=PlaceDetail, operation_id="getPlace",
            summary="One place with area, territory info and a label point")
def api_place(place_id: str):
    return place_detail(get_release(), place_id)


@router.get("/datasets", response_model=DatasetsResponse, operation_id="listDatasets",
            summary="All datasets and layers in the release")
def api_datasets():
    return catalog.list_datasets(get_release())


@router.get("/datasets/{dataset_id}", operation_id="getDataset", summary="One dataset's provenance and quality")
def api_dataset(dataset_id: str):
    return catalog.get_dataset(get_release(), dataset_id)


@router.get("/caveats", response_model=CaveatsResponse, operation_id="getCaveats",
            summary="Caveat texts, grouped by dataset, with the high-impact ones flagged")
def api_caveats():
    return catalog.caveat_groups(get_release())


@router.get("/help", response_model=HelpResponse, operation_id="getHelp",
            summary="UI help strings (one source for UI and docs)")
def api_help():
    """UI help strings (upload limits, indicator definitions with the current important
    datasets) so the UI and the docs share one source."""
    return catalog.help_strings(get_release())


def _compact(result: dict, inline_caveats: bool, fields: list[str] | None) -> dict:
    """Post-process /api/indicators: lift the shared scope to the top once (compact),
    inline caveat texts as {code,text}, and/or keep only the chosen indicators (fields=)."""
    inds = result["indicators"]
    if fields:
        want = set(fields)
        inds = [i for i in inds if i["indicator"] in want]
    rel = get_release()
    for i in inds:
        i.pop("scope", None)  # scope is identical for every indicator; keep it once at top level
        if inline_caveats:
            i["caveats"] = [{"code": c, "text": rel.caveat_text(c)} for c in i["caveats"]]
    return {"scope": result["scope"], "release": result["release"], "indicators": inds}


@router.get("/indicators", response_model=IndicatorsResponse, operation_id="getIndicators",
            summary="Protection indicators for one combined scope")
def api_indicators(
    place_id: list[str] = PlaceIds,
    layers: list[str] | None = Layers,
    include_territories: bool = IncludeTerritories,
    include_disputed: bool = IncludeDisputed,
    indicator: list[Literal["pct_protected", "pct_highly_protected", "pct_important_protected", "pressure_level"]]
        | None = Query(None, description="Subset of indicators to compute"),
    compact: bool = Query(False, description="Lift the shared scope to the top level once, "
                                             "so indicators do not each repeat it"),
    inline_caveats: bool = Query(False, description="Return caveats as {code, text} instead of just codes"),
    fields: list[str] | None = Query(None, description="Keep only these indicators (alias of `indicator`)"),
):
    res = compute_indicators(get_release(), place_id, layers, include_territories, indicator, include_disputed)
    if compact or inline_caveats or fields:
        # Shape differs from IndicatorsResponse (scope lifted, caveats possibly {code,text}),
        # so bypass the response_model with an explicit JSON response.
        from fastapi.responses import JSONResponse
        return JSONResponse(_compact(res, inline_caveats, split_ids(fields) or None))
    return res


@router.get("/indicators/{indicator}/explain", response_model=ExplainResponse, operation_id="explainIndicator",
            summary="Definition, formula, statuses and caveats for one indicator")
def api_explain(indicator: str):
    return explain_indicator(get_release(), indicator)


@router.get("/compare", response_model=CompareResponse, operation_id="comparePlaces",
            summary="Rank places by one indicator (each on its own)")
def api_compare(place_id: list[str] = PlaceIds,
                indicator: Literal["pct_protected", "pct_highly_protected", "pct_important_protected",
                                   "pressure_level"] = Query("pct_protected", description="Indicator to rank by"),
                layers: list[str] | None = Layers, include_territories: bool = IncludeTerritories,
                include_disputed: bool = IncludeDisputed,
                with_neighbours: bool = Query(False, description="Add the countries whose waters touch the first "
                                                                 "place (home waters first, up to 6)")):
    return compare_places(get_release(), place_id, indicator, layers, include_territories, include_disputed,
                          with_neighbours)


@router.get("/sites", response_model=SiteSearchResponse, operation_id="searchSites",
            summary="Find important sites, MPAs and OECMs by name")
def api_site_search(q: str = Query(..., min_length=2, max_length=200,
                                   description="Site name or part of it; case/accent-insensitive"),
                    dataset: str | None = Query(None, description="Dataset ids, comma-separated: ebsa, imma, kba, "
                                                                  "wdpa-mpa, wdpa-oecm. Default: all of them"),
                    limit: int = Query(10, ge=1, le=50, description="Max results")):
    """Week-4 item 3. Open a hit with GET /api/sites/{dataset}/{id}, or on the map with
    /api/map-link?site={dataset}:{id}."""
    from ocean_core.site_search import search_sites
    return search_sites(get_release(), q, dataset, limit)


@router.get("/sites/{dataset}/{site_id:path}", response_model=SiteResponse, operation_id="getSite",
            summary="One important-area site by dataset and id")
def api_site(dataset: str, site_id: str):
    from ocean_core.gaps import get_site
    return get_site(get_release(), dataset, site_id)


@router.get("/gaps", response_model=GapsResponse, operation_id="getGaps",
            summary="Important-area sites in scope with gap status")
def api_gaps(place_id: list[str] = PlaceIds,
             dataset: str | None = Query(None, description="Important-area dataset(s), comma-separated: ebsa, imma, kba. Default: all important datasets"),
             include_territories: bool = IncludeTerritories,
             only_gaps: bool = Query(False, description="Return only gaps (protected_share below max_share)"),
             max_share: float | None = Query(None, gt=0, le=1, description="Gap rule: a site is a gap when protected_share is below this. Default 0.001 (Tutorial 3 'no overlap' rule, our 0.1% sliver tolerance); e.g. 0.3 = under 30% protected"),
             limit: int = Query(50, ge=1, le=500, description="Page size"),
             offset: int = Query(0, ge=0, description="Page offset; use next_offset to page"),
             level: str | None = Query(None, description="MPAtlas level filter, comma-separated: well_protected, not_well_protected, partly_assessed, not_assessed"),
             well_min_share: float | None = Query(None, gt=0, le=1, description="Well protected when MPAtlas rates at least this share of the site fully/highly protected. Default 0.3"),
             include_disputed: bool = IncludeDisputed):
    return get_gaps(get_release(), place_id, dataset, include_territories, only_gaps, limit, offset, max_share,
                    level, well_min_share, include_disputed=include_disputed)


# -- week-4 items 5-7: well protected sites, overlaps ------------------------------------------

@router.get("/well-protected", response_model=WellProtectedResponse, operation_id="getWellProtected",
            summary="Important sites MPAtlas rates well protected (fully/highly), with feature ids for the map")
def api_well_protected(place_id: list[str] | None = Query(None, description="Places; default the world"),
                       dataset: str | None = Query(None, description="Important-area dataset(s): ebsa, imma, kba"),
                       include_territories: bool = IncludeTerritories,
                       well_min_share: float | None = Query(None, gt=0, le=1, description="Default 0.3"),
                       include_disputed: bool = IncludeDisputed):
    from ocean_core.gaps import well_protected
    return well_protected(get_release(), place_id, dataset, include_territories, well_min_share, include_disputed)


@router.get("/overlap", response_model=OverlapResponse, operation_id="getOverlap",
            summary="Area where important-area types (or chosen layers/categories) overlap")
def api_overlap(place_id: list[str] = PlaceIds,
                layers: list[str] | None = Query(None, description="Dataset or layer ids to overlap; default every important-area dataset. Spanning 2+ categories groups them by category."),
                mode: Literal["two_or_more", "all"] = Query("two_or_more", description="two_or_more: area in at least 2 groups; all: area in every group"),
                include_territories: bool = IncludeTerritories, include_disputed: bool = IncludeDisputed):
    from ocean_core.overlap import compute_overlap
    return compute_overlap(get_release(), place_id, layers, mode, include_territories, include_disputed)


@router.get("/quality", operation_id="getQuality", summary="Data-quality reports per dataset")
def api_quality(dataset: str | None = Query(None, description="One dataset id, or all when omitted")):
    return catalog.quality_reports(get_release(), dataset)


MAP_VIEWS = ("gaps", "well-protected", "overlap", "off")
# Retired 2026-12-11: the "gaps under X%" view. Old links and callers still work: view=gaps-share
# opens the gaps view and gap_share is ignored. /api/gaps?max_share= still gives any threshold.
RETIRED_VIEWS = {"gaps-share": "gaps"}
# How the data layers draw: stack (default, on top of each other) or overlap (only where the
# chosen layers/categories overlap; ocean_core/overlap.py).
LAYER_MODES = ("stack", "overlap")
GROUP_NAME_MAX = 60  # a named custom region (week-4 item 2), shown as the map label


def clean_group_name(name) -> str:
    """A custom region name: plain text, one line, at most GROUP_NAME_MAX characters."""
    if not isinstance(name, str):
        raise InvalidParameter("group must be a text name", hint='e.g. group="Pacific region"')
    n = " ".join("".join(ch if ch.isprintable() else " " for ch in name).split())
    if not n or len(n) > GROUP_NAME_MAX:
        raise InvalidParameter(f"group must be 1..{GROUP_NAME_MAX} characters", hint='e.g. group="Pacific region"')
    return n


def _site_param(site) -> str:
    """'dataset:id' (the UI's ?site=), checked against the release so the link opens a real site."""
    from ocean_core.gaps import get_site
    if isinstance(site, dict):
        ds, sid = str(site.get("dataset") or ""), str(site.get("id") or "")
    else:
        ds, _, sid = str(site or "").partition(":")
    if not ds or not sid:
        raise InvalidParameter("site must be dataset:id", hint="e.g. site=ebsa:ebsa:ARC_2; find ids with GET /api/sites?q=")
    s = get_site(get_release(), ds, sid)  # 404 site_not_found when unknown
    return f"{s['dataset']}:{s['id']}"


def build_map_link(base: str, place_ids=None, layers=None, cat=None, view=None, gap_share=None, *,
                   gaptypes=None, site=None, terr=None, group=None, center=None, zoom=None, layer_mode=None) -> str:
    """view: the analysis view on the map (gaps = Tutorial 3 no-overlap rule, well-protected = MPAtlas fully/highly protected sites, overlap =
    where 2+ important-area types overlap, off = data only). The UI defaults to gaps.
    gap_share and view=gaps-share are accepted for old callers and give the gaps view.
    Week 4: layer_mode (stack, or overlap = only where the chosen layers/categories overlap),
    gaptypes (important datasets in the gap views), site (dataset:id, opens its card),
    terr (False = mainland only), group (name of a custom region of several places) and a camera
    (center [lon, lat] + zoom). 2026-12-03: the camera also goes with a place or site; the UI
    then opens that camera instead of fitting the place (?at= wins on load)."""
    params = {}
    if layer_mode is not None and layer_mode not in LAYER_MODES:
        raise InvalidParameter(f"Unknown layer_mode '{layer_mode}'", hint=f"Use one of: {', '.join(LAYER_MODES)}.",
                               code="unknown_layer_mode")
    if gap_share is not None and view is None:
        view = "gaps"  # old callers: gap_share alone used to mean the gaps-share view
    view = RETIRED_VIEWS.get(view, view)
    if view is not None and view not in MAP_VIEWS:
        raise InvalidParameter(f"Unknown view '{view}'", hint=f"Use one of: {', '.join(MAP_VIEWS)}.", code="unknown_view")
    if place_ids:
        # Unknown ids raise place_not_found (404), like every other endpoint; ids are
        # normalised (bare FRA -> country:FRA) so the link always opens a real place.
        rel = get_release()
        params["place"] = ",".join(get_place(rel, pid).place_id for pid in split_ids(place_ids))
    if group is not None:
        if not place_ids:
            raise InvalidParameter("group names a selection: give place_ids too", hint="e.g. place_id=country:FJI,country:PNG&group=Pacific")
        params["group"] = clean_group_name(group)
    if layers:
        params["layers"] = ",".join(split_ids(layers))
    if cat:
        params["cat"] = ",".join(split_ids(cat))
    if view:
        params["view"] = view
    if layer_mode == "overlap":
        params["layermode"] = "overlap"
    if gaptypes:
        imp = catalog.important_dataset_ids(get_release())
        ids = split_ids(gaptypes)
        unknown = [g for g in ids if g not in imp]
        if unknown:
            raise InvalidParameter(f"Unknown gap types: {', '.join(unknown)}", hint=f"Use: {', '.join(imp)}.", code="unknown_dataset")
        params["gaptypes"] = ",".join(dict.fromkeys(ids))
    if terr is False:
        params["terr"] = "0"
    if site:
        params["site"] = _site_param(site)
    if center is not None or zoom is not None:
        try:
            parts = center.split(",") if isinstance(center, str) else list(center or [])
            lon, lat = (float(x) for x in parts)
            z = float(zoom)
        except (TypeError, ValueError):
            raise InvalidParameter("give center=lon,lat and zoom together", hint="e.g. center=150,-15&zoom=4") from None
        if not (-180 <= lon <= 180 and -90 <= lat <= 90 and 0 <= z <= 12):
            raise InvalidParameter("center must be lon -180..180, lat -90..90; zoom 0..12")
        params["at"] = f"{lon:.3f},{lat:.3f},{z:.2f}"  # the UI's ?at=lon,lat,zoom
    qs = urlencode(params, safe=":,")
    return f"{base.rstrip('/')}/" + (f"?{qs}" if qs else "")


def public_base(request: Request | None) -> str:
    """The canonical public base URL. PUBLIC_BASE_URL wins (set in the image). Only when it
    is unset do we fall back to the request host, and only for traffic that came through the
    CloudFront edge (X-Forwarded-Proto-Edge present); otherwise we return an empty base so a
    link is never built from an arbitrary Host header (contract item 5)."""
    env = os.environ.get("PUBLIC_BASE_URL")
    if env:
        return env.rstrip("/")
    if request is None:
        return ""
    if "x-forwarded-proto-edge" not in request.headers:
        return ""
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
    return f"{proto}://{host}"


@router.get("/map-link", response_model=MapLinkResponse, operation_id="getMapLink",
            summary="URL that opens the web map in a given view")
def api_map_link(request: Request,
                 place_id: list[str] | None = Query(None, description="Places to select"),
                 layers: list[str] | None = Query(None, description="Layers to turn on: dataset ids (wdpa-mpa, ebsa, ...); world-regions adds continent and ocean outlines with names"),
                 cat: list[str] | None = Query(None, description="Categories: protected, important, pressure"),
                 view: str | None = Query(None, description="Analysis view: gaps (Tutorial 3 no-overlap rule, the default), well-protected (MPAtlas fully/highly protected sites), overlap (where 2+ important-area types overlap) or off"),
                 gap_share: float | None = Query(None, include_in_schema=False),  # retired view, ignored
                 gaptypes: list[str] | None = Query(None, description="Important-area datasets counted in the gap views (ebsa, imma, kba); default all"),
                 site: str | None = Query(None, description="Open one site's card: dataset:id, e.g. ebsa:ebsa:ARC_2 (ids from GET /api/sites?q=)"),
                 terr: bool | None = Query(None, description="false = countries without their overseas territories"),
                 group: str | None = Query(None, max_length=200, description="Name for a custom region of several places, shown as the map label (needs place_id)"),
                 center: str | None = Query(None, description="Map centre lon,lat (needs zoom); with a place or site it replaces their fit"),
                 zoom: float | None = Query(None, description="Map zoom 0-12 with center"),
                 layer_mode: str | None = Query(None, description="stack (default: layers on top of each other) or overlap (only where the chosen layers/categories overlap)")):
    return {"url": build_map_link(public_base(request), place_id, layers, cat, view, gap_share, gaptypes=gaptypes,
                                  site=site, terr=terr, group=group, center=center, zoom=zoom,
                                  layer_mode=layer_mode)}

"""FastMCP server mounted at /mcp (stateless streamable HTTP, JSON responses).

Tools are thin wrappers over the same ocean_core functions as the REST routes, and run
in a worker thread so they never block the event loop.
"""
from __future__ import annotations

from typing import Annotated, Literal

from anyio import to_thread
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from pydantic import Field

from ocean_core import OceanError, catalog, get_release
from ocean_core.gaps import get_gaps as _gaps
from ocean_core.indicators import compare_places as _compare
from ocean_core.indicators import compute_indicators, explain_indicator as _explain
from ocean_core.places import search_places as _search

INSTRUCTIONS = """Ocean protection gap tool (WWF / GDSC 2026). Find a place id with search_places, then call
get_indicators (one combined scope over all given places), get_gaps (important sites and whether they are
protected) or compare_places. Find a named site (EBSA, IMMA, KBA, MPA or OECM) with search_sites, then get_site.
Values are shares 0-1; a null value always comes with a status
(not_assessed / not_available_yet) and must not be reported as 0. Cite `release` and `caveats`.
get_glossary explains each dataset and region type in plain language; get_how_to explains how to do tasks in the web map.
map_link returns a URL that opens the web map in the same view. "Well protected" sites: get_gaps level_counts /
mpatlas_level (MPAtlas fully/highly protected >= 30% of the site; not_assessed where its protected parts have no known
level, never "not well protected"). pct_highly_protected is a share of the whole scope's sea area; data_coverage is the
share of recorded protection with a known MPAtlas level; share_unresolved is area whose level could not be placed.
Where important-area types overlap: get_overlap (overlap_km2, share_of_union).
Fishing pressure (Global Fishing Watch): get_indicators pressure_level, value = AIS fishing hours per km2 per year
with `level` low..very_high and share_in_protected (share of the fishing inside protected areas); sites carry
fishing_hours and fishing_intensity. AIS misses most small vessels, so a low value is not proof of no fishing.
v2 (our added datasets): get_place_context gives a place's habitats, human use and governance in three cards (no
composite score; multi-country places list values per country, never averaged; on the high seas country
governance is not_applicable). search_deep_sea finds seamounts and vent fields, compare_bioregions ranks
ecoregions by protection, get_choropleth gives one country metric for every country, analyze_area takes a
GeoJSON polygon."""

# User-visible server name. The internal package / service id stays "gdsc-ocean".
mcp = FastMCP("Ocean Protection Gaps", instructions=INSTRUCTIONS)

TOOL_NAMES = ("search_places", "list_datasets", "get_indicators", "get_gaps", "get_quality_report",
              "compare_places", "explain_indicator", "map_link", "get_report", "get_site", "upload_geojson",
              "search_sites", "get_glossary", "get_overlap", "get_how_to", "export_analysis",
              # v2 (docs/wiki/v2-app.md "MCP")
              "get_place_context", "search_deep_sea", "compare_bioregions", "analyze_area", "get_choropleth",
              "rank_priorities", "species_in_area",
              # partner theme 3 (docs/wiki/partner-themes.md PT-3)
              "country_drivers",
              # partner theme 2 (docs/wiki/partner-themes.md PT-2)
              "protection_progress",
              # v2 /plan shortlist (docs/wiki/v2-app.md "Shortlist what-if")
              "shortlist_what_if")


async def _run(fn, *args):
    try:
        return await to_thread.run_sync(fn, *args)
    except OceanError as e:
        raise ToolError(f"{e.code}: {e.message}" + (f" Hint: {e.hint}" if e.hint else "")) from e


PlaceIds = Annotated[list[str], Field(description="Place ids such as country:FRA, eez:5677, iho:north-sea")]


@mcp.tool
async def search_places(q: Annotated[str, Field(description="Name, alias or ISO3 (case/accent-insensitive)")],
                        kind: Annotated[str | None, Field(description="country|eez|iho|region|subregion|highseas")] = None,
                        limit: int = 10) -> dict:
    """Find countries, EEZs, IHO seas, UN M49 regions and high-seas areas; returns stable place ids."""
    return await _run(lambda: {"places": _search(get_release(), q, kind, limit)})


@mcp.tool
async def list_datasets() -> dict:
    """Datasets in the current release: provenance, licence, version, counts, caveats, quality summary,
    layers; upcoming datasets are listed with their release date."""
    return await _run(lambda: catalog.list_datasets(get_release()))


@mcp.tool
async def get_indicators(place_ids: PlaceIds,
                         layers: Annotated[list[str] | None, Field(description="Layer ids; default per indicator")] = None,
                         include_territories: bool = True,
                         include_disputed: Annotated[bool, Field(description="Count waters claimed by several countries (e.g. Falklands / Malvinas) for every claimant; default false leaves them out of country figures")] = False) -> dict:
    """% protected, % highly protected, % important areas protected and pressure for ONE combined scope
    (the de-duplicated union of the places)."""
    return await _run(lambda: compute_indicators(get_release(), place_ids, layers, include_territories, None,
                                                 include_disputed))


@mcp.tool
async def get_gaps(place_ids: PlaceIds, dataset: str | None = None, only_gaps: bool = False,
                   include_territories: bool = True, limit: int = 50, offset: int = 0,
                   max_share: Annotated[float | None, Field(gt=0, le=1, description="Gap rule: gap when protected_share is below this. Default 0.001 (Tutorial 3 no-overlap rule, our 0.1% sliver tolerance); 0.3 = under 30% protected")] = None,
                   level: Annotated[str | None, Field(description="MPAtlas level filter, comma-separated: well_protected, not_well_protected, partly_assessed, not_assessed")] = None,
                   well_min_share: Annotated[float | None, Field(gt=0, le=1, description="Well protected when MPAtlas rates at least this share of the site fully/highly protected. Default 0.3")] = None,
                   include_disputed: Annotated[bool, Field(description="Count waters claimed by several countries (e.g. Falklands / Malvinas) for every claimant; default false leaves them out of country figures")] = False) -> dict:
    """Important-area sites in scope with protected_share (0-1) and is_gap (default: under 0.1% protected; set
    max_share for a stricter rule). dataset: ebsa, imma, kba, or several comma-separated (default: all important datasets; KBAs are their marine part).
    Each site also has its MPAtlas level: highly_protected_share (share of the whole site MPAtlas rates
    fully/highly protected) and mpatlas_level (well_protected when >= 0.3; not_assessed where its protected parts
    have no known MPAtlas level, never "not well protected"); level_counts covers the scope and level= filters by it.
    `total` is the full count; paged with limit/offset."""
    return await _run(lambda: _gaps(get_release(), place_ids, dataset, include_territories, only_gaps,
                                    limit, offset, max_share, level, well_min_share,
                                    include_disputed=include_disputed))


@mcp.tool
async def get_overlap(place_ids: PlaceIds,
                      layers: Annotated[list[str] | None, Field(description="Dataset or layer ids; default every important-area dataset (EBSA, IMMA, KBA, ...)")] = None,
                      mode: Annotated[Literal["two_or_more", "all"], Field(description="two_or_more: area in at least 2 groups; all: area in every group")] = "two_or_more",
                      include_territories: bool = True,
                      include_disputed: Annotated[bool, Field(description="Count waters claimed by several countries (e.g. Falklands / Malvinas) for every claimant; default false leaves them out of country figures")] = False) -> dict:
    """Where important-area types (or any chosen layers) overlap in a scope: overlap_km2, share_of_union, area per
    type, per pair and by number of overlapping types. Layers from 2+ categories (e.g. wdpa-mpa + ebsa) are grouped
    by category. overlap_km2 is null (status not_assessed) when no chosen layer lies in the scope."""
    from ocean_core.overlap import compute_overlap
    return await _run(lambda: compute_overlap(get_release(), place_ids, layers, mode, include_territories,
                                              include_disputed))


@mcp.tool
async def get_quality_report(dataset: str | None = None) -> dict:
    """Data-quality reports (uniqueness, completeness, referential consistency, outliers) per dataset."""
    return await _run(lambda: catalog.quality_reports(get_release(), dataset))


@mcp.tool
async def compare_places(place_ids: PlaceIds, indicator: str = "pct_protected",
                         include_territories: bool = True,
                         include_disputed: Annotated[bool, Field(description="Count waters claimed by several countries (e.g. Falklands / Malvinas) for every claimant; default false leaves them out of country figures")] = False,
                         with_neighbours: Annotated[bool, Field(description="Add the countries whose waters touch the first place (home waters first, up to 6)")] = False) -> dict:
    """Rank places by one indicator (each place on its own). Nulls rank last with their status.
    For pct_protected / pct_highly_protected each row has target_30: gap_share and gap_km2 still missing to
    reach 30% (0 when met). with_neighbours=true adds the countries whose waters touch the first place (home
    waters first, up to 6), e.g. place_ids=[country:SEN] compares Senegal with Guinea-Bissau, Gambia, ..."""
    return await _run(lambda: _compare(get_release(), place_ids, indicator, None, include_territories,
                                       include_disputed, with_neighbours))


@mcp.tool
async def explain_indicator(indicator: str) -> dict:
    """Definition, formula, default layers, statuses and caveat texts for an indicator
    (pct_protected, pct_highly_protected, pct_important_protected, pressure_level)."""
    return await _run(lambda: _explain(get_release(), indicator))


@mcp.tool
async def map_link(place_ids: list[str] | None = None,
                   layers: Annotated[list[str] | None, Field(description="Layers to turn on: dataset ids (wdpa-mpa, ebsa, ...); world-regions adds continent and ocean outlines with names")] = None,
                   cat: Annotated[list[str] | None, Field(description="protected|important|pressure")] = None,
                   view: Annotated[Literal["gaps", "well-protected", "overlap", "off"] | None, Field(description="Analysis view: gaps (Tutorial 3 no-overlap rule, default), well-protected (MPAtlas fully/highly protected sites), overlap (2+ important-area types) or off")] = None,
                   gaptypes: Annotated[list[str] | None, Field(description="Important-area datasets counted in the gap views, e.g. ['ebsa']; default all")] = None,
                   site: Annotated[str | None, Field(description="Open one site's card: 'dataset:id' from search_sites, e.g. 'ebsa:ebsa:ARC_2'")] = None,
                   terr: Annotated[bool | None, Field(description="false = countries without overseas territories")] = None,
                   group: Annotated[str | None, Field(description="Name of a custom region made of place_ids, shown as the map label, e.g. 'Pacific region'")] = None,
                   center: Annotated[list[float] | None, Field(description="[lon, lat] map centre (with zoom); with a place or site it replaces their fit")] = None,
                   zoom: Annotated[float | None, Field(ge=0, le=12, description="Map zoom with center")] = None,
                   layer_mode: Annotated[Literal["stack", "overlap"] | None, Field(description="stack (default) or overlap: show only where the chosen layers/categories overlap")] = None) -> dict:
    """URL that opens the web map with these places (optionally named as one custom region), layers,
    categories, analysis view and gap types, layer mode, a site's card, or a map camera."""
    from backend.api.routes.api import build_map_link, public_base
    try:
        from fastmcp.server.dependencies import get_http_request
        req = get_http_request()
    except Exception:  # noqa: BLE001 - no HTTP context (in-process client)
        req = None
    return await _run(lambda: {"url": build_map_link(public_base(req), place_ids, layers, cat, view,
                                                     gaptypes=gaptypes, site=site, terr=terr, group=group,
                                                     center=center, zoom=zoom,
                                                     layer_mode=layer_mode)})


@mcp.tool
async def search_sites(q: Annotated[str, Field(description="Site name or part of it (case/accent-insensitive), e.g. 'great barrier' or 'Sargasso'")],
                       dataset: Annotated[str | None, Field(description="Comma-separated: ebsa, imma, kba, wdpa-mpa, wdpa-oecm (default all)")] = None,
                       limit: Annotated[int, Field(ge=1, le=50)] = 10) -> dict:
    """Find important sites (EBSA, IMMA, KBA), MPAs and OECMs by name; best match first. Each hit has
    dataset, id, name, area_km2 and bbox; open one with get_site or map_link(site='dataset:id')."""
    from ocean_core.site_search import search_sites as _search_sites
    return await _run(lambda: _search_sites(get_release(), q, dataset, limit))


@mcp.tool
async def get_glossary() -> dict:
    """What each dataset and region type means in plain language: EEZ, IHO sea, high seas, UN region,
    MPA, OECM, MPAtlas levels, EBSA, IMMA, KBA, ISRA, important area, gap and pressure."""
    from ocean_core.glossary import glossary
    return await _run(lambda: {"release": get_release().release_id, "glossary": glossary(get_release())})


@mcp.tool
async def get_how_to() -> dict:
    """How to do common tasks in the web map (find a place, compare places, layers, overlap, gaps,
    export, share a link, draw an area, upload, navigate, data sources, chat), with the page's
    control names in quotes. Same text as GET /api/help `how_to`."""
    from ocean_core.howto import how_to
    return {"how_to": how_to()}


@mcp.tool
async def get_report(place_ids: PlaceIds,
                     layers: Annotated[list[str] | None, Field(description="Layer ids; default per indicator")] = None
                     ) -> dict:
    """Key insights for one or several places (same as GET /api/report): one row per place
    plus a combined row. Returns the JSON report and a ready-to-save CSV string."""
    from backend.api.routes.report import build_report, report_csv
    def _build():
        rep = build_report(place_ids, layers)
        return {"report": rep, "csv": report_csv(rep)}
    return await _run(_build)


@mcp.tool
async def export_analysis(
        place_ids: Annotated[list[str] | None, Field(description="Places; default the world")] = None,
        view: Annotated[str, Field(description="gaps | well-protected | overlap | off")] = "gaps",
        dataset: Annotated[str | None, Field(description="Important-area types counted, comma-separated (default all)")] = None,
        ) -> dict:
    """The map's analysis view as an export (same as GET /api/analysis-export): summary rows per
    place and every site the view lists (all pages). Returns the JSON and a ready-to-save CSV."""
    from backend.api.routes.report import analysis_csv, build_analysis
    def _build():
        rep = build_analysis(place_ids, view, dataset)
        return {"analysis": rep, "csv": analysis_csv(rep)}
    return await _run(_build)


@mcp.tool
async def get_site(dataset: Annotated[str, Field(description="Dataset or layer id, e.g. ebsa, imma, kba")],
                   site_id: Annotated[str, Field(description="Site id as carried by the vector tiles")]) -> dict:
    """One important-area site, MPA or OECM: name, area, bbox, protected share, gap status, MPAtlas level,
    fishing pressure (fishing_hours, fishing_intensity; null without GFW data) and the places it overlaps."""
    from ocean_core.gaps import get_site as _get_site
    return await _run(lambda: _get_site(get_release(), dataset, site_id))


from ocean_core.uploads import MAX_BYTES as _UP_BYTES, MAX_FEATURES as _UP_FEATURES  # noqa: E402


@mcp.tool(description=f"Validate and store a GeoJSON FeatureCollection (same limits as POST /api/upload: "
                      f"<= {_UP_BYTES // (1024 * 1024)} MB, <= {_UP_FEATURES:,} features). Returns an upload id, "
                      "quality findings and the stored features.")
async def upload_geojson(geojson: Annotated[dict, Field(description="A GeoJSON FeatureCollection object")]) -> dict:
    import json as _json
    from ocean_core import uploads as up

    def _do():
        raw = _json.dumps(geojson).encode("utf-8")
        features = up.parse_geojson("upload.geojson", raw)
        try:
            rel = get_release()
            known = {c for u in rel.units.values() for c in (u.sovereigns + u.territories)}
            known.update(p.iso3 for p in rel.places.values() if p.iso3)
        except OceanError:
            known = None
        quality = up.quality_check(features, known)
        rec = up.store_upload("upload.geojson", features, quality)
        return {"status": "ok", "upload_id": rec["upload_id"], "feature_count": rec["feature_count"],
                "expires": rec["expires"],
                "limits": {"max_bytes": up.MAX_BYTES, "max_features": up.MAX_FEATURES, "formats": ["GeoJSON"]},
                "quality": rec["quality"], "untrusted_content_note": up.UNTRUSTED_NOTE,
                "geojson": rec["geojson"]}

    return await _run(_do)



# -- v2 tools (docs/wiki/v2-app.md "MCP"), same functions as /api/v2 -------------------------------
@mcp.tool
async def get_place_context(
        place_id: Annotated[str, Field(description="country:FJI, eez:<MRGID>, highseas:<slug>, iho:<slug>, region:<slug>, world")],
        include_territories: bool = True) -> dict:
    """A place's dossier in three cards (same as GET /api/v2/context): ecological_value (habitats and wildlife:
    seamounts, vents, coral, bioregions, ocean health), use_pressure (fishing, mining exploration, shipping, ports)
    and governance (rule of law, illegal fishing risk, unmonitored fishing). No composite score. Each metric has
    value + status (available, not_assessed, not_applicable, not_available_yet, multi_country); a null value is
    never 0. Seas and regions spanning several countries list values per country in per_country."""
    from ocean_core.v2 import place_context
    return await _run(lambda: place_context(place_id, include_territories))


@mcp.tool
async def search_deep_sea(
        kind: Annotated[Literal["seamount", "vent"], Field(description="seamount or vent (hydrothermal vent field)")] = "seamount",
        place_id: Annotated[str | None, Field(description="Only features in this place")] = None,
        unprotected: Annotated[bool | None, Field(description="true = gaps (under 0.1% protected)")] = None,
        mining: Annotated[bool | None, Field(description="true = inside an ISA exploration contract")] = None,
        high_seas: Annotated[bool | None, Field(description="true = (mostly) on the high seas")] = None,
        sort: Annotated[Literal["area", "depth", "name", "protected_share"] | None, Field(description="Default area (seamounts) / name (vents)")] = None,
        limit: Annotated[int, Field(ge=1, le=500)] = 50, offset: Annotated[int, Field(ge=0)] = 0) -> dict:
    """Seamounts (underwater mountains) or hydrothermal vent fields (deep-sea hot springs) with protection,
    mining-exploration and high-seas filters (same as GET /api/v2/deep-sea). `total` counts all pages; fields
    that need the next data release are null with status not_available_yet."""
    from ocean_core.v2 import search_deep_sea as _deep
    return await _run(lambda: _deep(kind, place_id, unprotected, mining, high_seas, sort, limit, offset))


@mcp.tool
async def compare_bioregions(
        kind: Annotated[Literal["meow", "ppow", "all"], Field(description="meow = coastal ecoregions, ppow = open-ocean pelagic provinces")] = "all",
        max_pct: Annotated[float | None, Field(ge=0, le=1, description="Only bioregions at most this share protected, e.g. 0.1")] = None,
        sort: Literal["pct_protected", "name", "area_km2"] = "pct_protected",
        limit: Annotated[int, Field(ge=1, le=500)] = 50, offset: Annotated[int, Field(ge=0)] = 0) -> dict:
    """Marine ecoregions and pelagic provinces ranked by protected share (same as GET /api/v2/bioregions), with a
    summary (how many meet 30%, how many are under 5%)."""
    from ocean_core.v2 import bioregions
    return await _run(lambda: bioregions(kind, max_pct, sort, limit, offset))


@mcp.tool
async def get_choropleth(
        metric_id: Annotated[str, Field(description="A context metric id, e.g. wgi.rl, iuu.overall, dark.dark_fleet_share, ohi.index")]) -> dict:
    """One country metric for every country and EEZ (same as GET /api/v2/choropleth): value, status and a
    class 0-4 (quintiles), keyed by eez:<MRGID> and country:<ISO3>."""
    from ocean_core.v2 import choropleth
    return await _run(lambda: choropleth(metric_id))


@mcp.tool(description=f"Statistics for a drawn or uploaded area (same as POST /api/v2/analyze-area): sea area, places, "
                      f"protection, important sites, deep-sea context and the what-if gain. Approximate (0.1 degree "
                      f"sea grid). Same limits as uploads (<= {_UP_BYTES // (1024 * 1024)} MB, <= {_UP_FEATURES:,} "
                      "features). status not_available_yet until the grid is in the release.")
async def analyze_area(geojson: Annotated[dict, Field(description="GeoJSON Feature, FeatureCollection, Polygon or MultiPolygon")],
                       include_territories: bool = True) -> dict:
    from ocean_core.v2 import analyze_area as _analyze
    return await _run(lambda: _analyze(geojson, include_territories))


@mcp.tool
async def rank_priorities(
        scope: Annotated[Literal["sites", "ecosystems", "deep_sea"], Field(description="sites (EBSA/IMMA/KBA/ISRA), ecosystems (MEOW/PPOW) or deep_sea (seamounts/vents)")] = "sites",
        strategy: Annotated[Literal["balanced", "urgent_threats", "easier_to_enforce", "wildlife_first", "custom"], Field(description="Weighting strategy preset")] = "balanced",
        w_wildlife: Annotated[float | None, Field(ge=0, le=3)] = None,
        w_human: Annotated[float | None, Field(ge=0, le=3)] = None,
        w_governance: Annotated[float | None, Field(ge=0, le=3)] = None,
        human_mode: Annotated[Literal["threat", "conflict"] | None, Field(description="threat = higher use raises priority; conflict = lower use raises priority")] = None,
        gov_mode: Annotated[Literal["enforce", "support"] | None, Field(description="enforce = stronger governance first; support = weaker governance first")] = None,
        place_id: str | None = None,
        dataset: str | None = None,
        unprotected: bool | None = None,
        mining: bool | None = None,
        high_seas: bool | None = None,
        kind: str | None = None,
        q: str | None = None,
        limit: Annotated[int, Field(ge=1, le=200)] = 50,
        offset: Annotated[int, Field(ge=0)] = 0) -> dict:
    """Transparent 3-pillar priority ranking (same as GET /api/v2/priorities) across Wildlife value, Human use, and Governance.
    A screening of global data with stated weights, not advice to protect any site."""
    from ocean_core.priorities import rank_priorities as _rank
    return await _run(lambda: _rank(
        scope=scope, strategy=strategy, w_wildlife=w_wildlife, w_human=w_human, w_governance=w_governance,
        human_mode=human_mode, gov_mode=gov_mode, place_id=place_id, dataset=dataset, unprotected=unprotected,
        mining=mining, high_seas=high_seas, kind=kind, q=q, limit=limit, offset=offset,
    ))


@mcp.tool
async def country_drivers(
        place_id: Annotated[str, Field(description="Place id, usually a country (country:SEN); also eez:, iho:, region:")],
        include_territories: bool = True) -> dict:
    """What holds a place back from 30x30 (same as GET /api/v2/drivers): its distance to 30% (all protection and
    strict protection, share points and km2) and six plain checks on real figures (protected share, strict share,
    wildlife areas protected, fishing pressure, rule of law, illegal fishing risk). Each factor has its value,
    the threshold in `rule`, holds_back true/false, or null when not measured. No composite score, no ranking.
    For neighbours to compare with, use compare_places with with_neighbours=true."""
    from ocean_core.countries import country_drivers as _drivers
    return await _run(lambda: _drivers(get_release(), place_id, include_territories))


@mcp.tool
async def protection_progress(
        place_ids: Annotated[list[str] | None, Field(description="Place ids (default the whole ocean): country:FRA, region:europe, highseas:all")] = None,
        include_territories: bool = True,
        from_year: Annotated[int, Field(ge=1900, le=2100)] = 2000) -> dict:
    """How protection grew over the years and whether the pace reaches 30% by 2030 (same as GET /api/v2/progress).
    Two series: designated (MPAs + OECMs by WDPA designation year) and confirmed fully/highly protected (MPAtlas,
    by the year rules came into force), each as the share of the whole scope at the end of every year, ending at
    today's value. no_year_share is area with no recorded year (in today's value only). pace = average yearly gain
    of the last 5 complete years, projected_share at 2030, needed_per_year to reach 30%; per_year_km2,
    needed_per_year_km2 and remaining_km2 give the same in km² (use these for a country: times_faster_needed is
    meaningless when the recent pace is near 0); since_to_year_share/_km2 is dated growth after the pace window
    (the release year), in today's value but not in the pace. For a place, 30% by 2030 is the global benchmark,
    not a national target (caveat progress_global_benchmark). Removed or downgraded
    parks are not in the data; status "estimate" means overlaps are shared out rather than counted once."""
    from ocean_core.progress import protection_progress as _progress
    return await _run(lambda: _progress(get_release(), place_ids, include_territories, False, from_year))


@mcp.tool
async def species_in_area(
        place_id: Annotated[str | None, Field(description="Place id (e.g. iho:north-sea, country:FRA) for precomputed OBIS + IMMA/ISRA species")] = None,
        site_id: Annotated[str | None, Field(description="Site key <layer>:<id>: ebsa:, imma:, kba:, isra: (counted), wdpa-mpa:, wdpa-oecm:, seamounts:, vents: (named, counts not measured yet)")] = None,
        geojson: Annotated[dict | None, Field(description="GeoJSON Polygon, MultiPolygon, Feature, or FeatureCollection (queried live from OBIS with server cache)")] = None,
        group: Annotated[str | None, Field(description="Plain group filter: fish, sharks_rays, mammals, seabirds, turtles, corals, cephalopods, invertebrates, other")] = None,
        threatened_only: Annotated[bool, Field(description="Only IUCN threatened species (CR, EN, VU)")] = False,
        q: Annotated[str | None, Field(description="Search common or Latin name")] = None,
        include_isra: Annotated[bool, Field(description="Include ISRA shark/ray qualifying species")] = True,
        limit: Annotated[int, Field(ge=1, le=200)] = 50,
        offset: Annotated[int, Field(ge=0)] = 0) -> dict:
    """Marine species known for (IMMA/ISRA) and recorded in (OBIS + GBIF) a place, site, or drawn polygon.
    Pass exactly one of place_id, site_id, or geojson. Every count carries a survey-effort label because a short
    list usually means little sampling, not an empty ocean."""
    from ocean_core.errors import InvalidParameter
    from ocean_core.species import get_species, species_for_area

    chosen = sum(x is not None for x in (place_id, site_id, geojson))
    if chosen != 1:
        raise ToolError("invalid_parameter: Pass exactly one of place_id, site_id, or geojson.")
    if geojson is not None:
        return await _run(lambda: species_for_area(
            geojson, group=group, threatened_only=threatened_only, q=q, limit=limit, offset=offset,
        ))
    return await _run(lambda: get_species(
        place_id=place_id, site_id=site_id, group=group, threatened_only=threatened_only, q=q,
        include_isra=include_isra, limit=limit, offset=offset,
    ))


@mcp.tool
async def shortlist_what_if(
        site_ids: Annotated[list[str], Field(description="Important-site ids (ebsa:…, imma:…, kba:…, isra:…), at most 25; "
                                                         "find them with rank_priorities or get_gaps")],
        scope: Annotated[str, Field(description="Place whose protection total the gain counts toward: world, "
                                                "country:PRT, eez:5688, highseas:all…")] = "world",
        include_territories: bool = True) -> dict:
    """What if these important sites were designated (same as GET /api/v2/shortlist): the scope's pct_protected
    (designated MPAs + OECMs) before and after, gain_km2 and gain_pct_points. Exact: the sites are cut into
    pieces by sea unit, protection and each other, so overlapping sites count once (method "exact site pieces",
    approximate false). Each site lists its places (countries, territories, high seas) with sea_km2 and gain_km2
    inside each, dominant first; warnings disputed_not_counted (disputed waters no country counts) and
    outside_scope. Designation is not the same as full or high protection."""
    from ocean_core.v2 import shortlist_what_if as _shortlist
    return await _run(lambda: _shortlist(site_ids, scope, include_territories))


def build_mcp_app():
    return mcp.http_app(path="/", stateless_http=True, json_response=True)

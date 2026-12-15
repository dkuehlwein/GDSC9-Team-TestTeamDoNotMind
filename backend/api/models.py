"""Pydantic response models (published in /api/openapi.json for typed clients)."""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class ErrorBody(BaseModel):
    code: str
    message: str
    hint: str = ""


class ErrorResponse(BaseModel):
    error: ErrorBody


class Scope(BaseModel):
    place_ids: list[str]
    include_territories: bool = True
    unit_count: int | None = None
    area_km2: float | None = None
    sea_area_count: int | None = Field(None, description="Distinct IHO sea areas in this scope (respects include_territories)")
    territories_available: bool | None = Field(
        None, description="True when a country in scope has overseas territories, so include_territories changes the result")
    include_disputed: bool = False
    disputed_available: bool | None = Field(
        None, description="True when a country in scope has disputed waters ('Overlapping claim'), so include_disputed "
                          "changes the result")
    disputed_excluded: list[str] | None = Field(None, description="Disputed pieces left out of this scope")
    disputed_included: list[str] | None = Field(
        None, description="Disputed pieces counted in this scope (include_disputed=true, or every piece of the place is disputed)")
    layers: dict[str, list[str]] | None = None


class IndicatorResult(BaseModel):
    indicator: Literal["pct_protected", "pct_highly_protected", "pct_important_protected", "pressure_level"]
    value: float | None = Field(description="Share 0-1, or null with a status. Never 0 for missing data.")
    numerator_km2: float | None
    denominator_km2: float | None
    data_coverage: float | None = Field(
        description="Share 0-1 of the inputs that are known. pct_highly_protected: share of the recorded protection "
                    "(WDPA or any MPAtlas zone) whose MPAtlas level is resolved; other indicators: of the scope area")
    status: Literal["ok", "partial", "not_assessed", "not_available_yet"]
    scope: Scope
    datasets: list[str]
    release: str
    method: str
    caveats: list[str] = Field(description="Caveat codes; texts in GET /api/caveats")
    # pct_protected only: MPAs and OECMs apart (WWF office hours 2026-11-12).
    share_mpa: float | None = Field(None, description="pct_protected only: share 0-1 of the scope inside a designated MPA")
    share_oecm: float | None = Field(None, description="pct_protected only: share 0-1 of the scope inside an OECM")
    share_mpa_and_oecm: float | None = Field(
        None, description="pct_protected only: share 0-1 inside both (counted once in value)")
    # pct_highly_protected only: MPAtlas groups (release 2026-12-13 on), shares of the scope area since 2026-12-15.1.
    share_less_protected: float | None = Field(
        None, description="pct_highly_protected only: share 0-1 of the scope area whose best MPAtlas level is lightly, "
                          "minimally protected or incompatible")
    share_unassessed: float | None = Field(
        None, description="pct_highly_protected only: share 0-1 of the scope area in MPAtlas zones with no level yet "
                          "(and no better level)")
    share_unresolved: float | None = Field(
        None, description="pct_highly_protected only: share 0-1 of the scope area in MPAtlas zones that share one "
                          "identical shape with conflicting levels; not counted as strict")
    unresolved_km2: float | None = Field(None, description="pct_highly_protected only: km2 of that unresolved area")
    unresolved_records: int | None = Field(
        None, description="pct_highly_protected only: number of MPAtlas source records behind the unresolved area")
    breakdown: dict[str, float] | None = Field(
        None, description="pct_highly_protected only: km2 per cell, wdpa_<lvl> (inside a WDPA designated MPA or OECM) "
                          "and other_<lvl> (outside), lvl s=fully/highly, r=unresolved, l=less protected, u=MPAtlas zone "
                          "with no level, n=no MPAtlas record; the 10 cells add up to the scope area. other_n = no "
                          "protection recorded in either source")
    # pressure_level only (ADR 0006): value is fishing hours per km2 per year.
    level: Literal["low", "medium", "high", "very_high"] | None = Field(
        None, description="pressure_level only: level from the release's area-weighted thresholds")
    unit: str | None = Field(None, description="pressure_level only: unit of value (hours/km2/year)")
    fishing_hours_per_year: float | None = Field(None, description="pressure_level only: AIS fishing hours per year in scope")
    share_in_protected: float | None = Field(
        None, description="pressure_level only: share 0-1 of the scope's fishing hours inside the protected layers")
    share_in_highly_protected: float | None = Field(
        None, description="pressure_level only: share 0-1 of the scope's fishing hours inside MPAtlas full/high zones")
    window: list[int] | None = Field(None, description="pressure_level only: first and last year averaged")
    level_thresholds: dict[str, float] | None = Field(
        None, description="pressure_level only: lower bound (hours/km2/year) of medium, high and very_high")


class IndicatorsResponse(BaseModel):
    scope: Scope
    release: str
    indicators: list[IndicatorResult]


class PlaceBrief(BaseModel):
    place_id: str
    kind: Literal["country", "eez", "iho", "region", "subregion", "highseas", "territory", "world"]
    name: str
    iso3: str | None = None
    bbox: list[float] | None = Field(None, description="minx,miny,maxx,maxy; minx>maxx crosses the antimeridian")
    label_point: list[float] | None = Field(
        None, description="[lon, lat] label anchor: centre of the largest unit's bbox (a representative "
                          "point of the biggest polygon), so a scattered country labels on its main area")


class PlaceSummary(BaseModel):
    place_id: str
    kind: str
    name: str


class PlacesResponse(BaseModel):
    places: list[PlaceBrief]
    did_you_mean: list[PlaceSummary] = Field(
        default_factory=list, description="Fuzzy suggestions, filled only when `places` is empty")


class PlaceDetail(PlaceBrief):
    unit_count: int
    parent_ids: list[str]
    aliases: list[str]
    area_km2: float
    sea_area_count: int = Field(description="Number of distinct IHO sea areas this place touches")
    territories_included: bool = Field(
        description="True when this country's overseas territories are part of the default scope")
    area_km2_with_territories: float
    area_km2_without_territories: float
    disputed_available: bool = Field(
        False, description="True when this country has disputed waters that the default scope leaves out")
    disputed_excluded: list[str] = Field(default_factory=list, description="Names of the disputed pieces left out")
    home_bbox: list[float] | None = Field(
        None, description="[w,s,e,n] of the country's home waters (without overseas territories); "
                          "only for a country that has territories. The map frames this, not the whole bbox")


class GapsResponse(BaseModel):
    scope: dict[str, Any]
    release: str
    dataset: list[str] | None
    match_method: str
    gap_rule: str | None = None
    max_share: float | None = None
    total: int
    gap_count: int
    well_protected_rule: str | None = None
    well_min_share: float | None = None
    level_counts: dict[str, int] | None = Field(None, description="Sites per MPAtlas level: well_protected, "
                                                "not_well_protected, partly_assessed, not_assessed")
    limit: int
    offset: int
    next_offset: int | None
    sites: list[dict[str, Any]]


MpatlasLevel = Literal["well_protected", "not_well_protected", "partly_assessed", "not_assessed"]


class WellProtectedResponse(BaseModel):
    scope: dict[str, Any]
    release: str
    dataset: list[str] | None
    well_protected_rule: str
    well_min_share: float
    total: int
    level_counts: dict[str, int]
    feature_ids: dict[str, list[str]] = Field(description="Site feature_ids (as in the vector tiles) for "
                                                         "well_protected, not_well_protected, partly_assessed and not_assessed")
    caveats: list[str]


class OverlapGroup(BaseModel):
    id: str
    label: str
    layers: list[str]
    datasets: list[str]
    area_km2: float | None


class OverlapResponse(BaseModel):
    scope: dict[str, Any]
    release: str
    method: str
    mode: Literal["two_or_more", "all"]
    group_by: Literal["dataset", "category"]
    rule: str
    groups: list[OverlapGroup]
    status: Literal["ok", "not_assessed"]
    overlap_km2: float | None = Field(description="Area where the groups overlap (mode); null when no chosen layer is in scope")
    union_km2: float | None
    share_of_union: float | None
    share_of_scope: float | None
    by_count: dict[str, float] = Field(description="Area by number of overlapping groups (2, 3, ...)")
    pairs: list[dict[str, Any]]
    caveats: list[str]


class HealthResponse(BaseModel):
    status: str
    release: str | None
    ready: bool
    ground_truth_generated_at: str | None = None


# -- Literal enums reused by routes and MCP ----------------------------------
IndicatorName = Literal["pct_protected", "pct_highly_protected", "pct_important_protected", "pressure_level"]
PlaceKind = Literal["country", "eez", "iho", "region", "subregion", "highseas", "world"]
DatasetId = Literal["eez", "wdpa-mpa", "wdpa-oecm", "mpatlas", "ebsa", "imma", "kba", "isra", "gfw"]


class DatasetsResponse(BaseModel):
    release: str
    datasets: list[dict[str, Any]]
    layers: list[dict[str, Any]]


class CaveatsResponse(BaseModel):
    release: str
    caveats: dict[str, str]
    groups: dict[str, list[str]] = Field(description="Caveat codes grouped by the dataset that carries them")
    high_impact: list[str] = Field(description="Caveats that change how a headline number reads")


class GlossaryEntry(BaseModel):
    id: str
    term: str
    text: str
    dataset_id: str | None = Field(None, description="Dataset this term is about; its text is the dataset's description")
    status: str | None = Field(None, description="available | upcoming, for dataset terms")


class HowToEntry(BaseModel):
    id: str
    task: str = Field(description="What the user wants to do, e.g. 'Compare two or more places'")
    steps: list[str] = Field(description="Steps naming the page's controls as shown, in quotes")


class HelpResponse(BaseModel):
    release: str
    upload: dict[str, Any]
    indicators: dict[str, str]
    important_datasets: list[str]
    important_dataset_titles: list[str]
    important_areas: list[str] = Field(description="Short names of the important-area datasets released now")
    definitions: dict[str, str] = Field(description="Plain-language definitions; important_areas follows the release")
    banner: str
    glossary: list[GlossaryEntry] = Field(default_factory=list,
                                          description="What each dataset and region type means (shown in the Data tab)")
    how_to: list[HowToEntry] = Field(default_factory=list,
                                     description="How to do common tasks in the web map; same text as MCP get_how_to")


class SiteHit(BaseModel):
    dataset: str
    id: str
    name: str | None
    kind: Literal["important", "protected"]
    area_km2: float | None = None
    bbox: list[float] | None = None
    protected_share: float | None = None
    is_gap: bool | None = None
    status: str | None = None
    iso3: list[str] = Field(default_factory=list)


class SiteSearchResponse(BaseModel):
    query: str
    release: str
    datasets: list[str] = Field(description="Datasets searched")
    total: int
    sites: list[SiteHit]
    matched_without_generic_words: str | None = Field(
        None, description="Set when nothing matched the full query and these words did (e.g. 'great barrier "
                          "reef' for 'Great Barrier Reef Marine Park')")


class Target30(BaseModel):
    """Distance to the 30% goal (partner theme PT-3.3). Null gaps come with a status, never 0."""
    target_share: float = 0.3
    status: str
    value: float | None = None
    gap_share: float | None = Field(None, description="Share points still missing to reach 30% (0 when met)")
    gap_km2: float | None = Field(None, description="km² still to protect to reach 30% of the denominator area")
    met: bool | None = None
    denominator_km2: float | None = None
    data_coverage: float | None = None


class CompareRow(BaseModel):
    place_id: str
    name: str
    value: float | None
    status: str
    numerator_km2: float | None
    denominator_km2: float | None
    data_coverage: float | None
    rank: int | None = None
    target_30: Target30 | None = Field(None, description="Only for pct_protected and pct_highly_protected")


class CompareNeighbours(BaseModel):
    of: str
    status: str
    added: list[str]
    caveats: list[str] = []


class CompareResponse(BaseModel):
    indicator: IndicatorName
    release: str
    include_territories: bool
    include_disputed: bool = False
    rows: list[CompareRow]
    neighbours: CompareNeighbours | None = None


class SitePlace(BaseModel):
    id: str
    name: str


class SiteResponse(BaseModel):
    dataset: str
    id: str
    name: str | None
    area_km2: float | None
    bbox: list[float] | None
    kind: Literal["important", "protected", "seamount", "vent"] | None = Field(
        None, description="protected: the site is itself an MPA/OECM, so protected_share and is_gap do not apply; "
                          "seamount / vent: a deep-sea feature from the v2 tables")
    protected_share: float | None = None
    is_gap: bool | None = None
    highly_protected_km2: float | None = None
    highly_protected_share: float | None = Field(None, description="Share of the whole site MPAtlas rates fully/highly protected; null when not assessed")
    mpatlas_coverage: float | None = Field(None, description="Share of the site whose MPAtlas level is known (unprotected water counts as known)")
    mpatlas_level: MpatlasLevel | None = None
    well_protected: bool | None = Field(None, description="highly_protected_share >= 0.3; null when not (fully) assessed")
    fishing_hours: float | None = Field(
        None, description="AIS fishing hours per year in the whole site (GFW, ADR 0006); null when not computed, never 0")
    fishing_intensity: float | None = Field(
        None, description="fishing_hours per km2 of the site per year; null when not computed, never 0")
    places: list[SitePlace]
    release: str
    designation: str | None = None
    iucn_cat: str | None = None
    status: str | None = None
    depth_m: float | None = Field(None, description="Vent fields: mean depth in metres")
    peak_depth_m: float | None = Field(None, description="Seamounts: summit depth in metres")
    active: bool | None = Field(None, description="Vent fields: active or inactive; null when unknown")
    in_mining_claim: bool | None = Field(None, description="Seamounts/vents: inside an ISA mining contract area")
    mining_types: list[str] | None = None


class MapLinkResponse(BaseModel):
    url: str = Field(description="UI URL that opens the web map in this view")


class ExplainResponse(BaseModel):
    indicator: str
    title: str
    formula: str
    default_layers: list[str]
    notes: str
    method: str
    statuses: dict[str, str]
    caveats: dict[str, str]
    result_fields: list[str]

// Shapes from docs/wiki/contracts.md (HTTP API v1).

export type BBox = [number, number, number, number]; // minx, miny, maxx, maxy; minx > maxx crosses the antimeridian

export interface PlaceSummary {
  place_id: string;
  kind: string; // country | eez | iho | region | subregion | highseas
  name: string;
  iso3: string | null;
  bbox: BBox | null;
}

export interface PlaceDetail extends PlaceSummary {
  parent_ids?: string[];
  aliases?: string[];
  unit_ids?: number[] | number; // list (preferred) or a count
  unit_count?: number;
  // Scope facts (feature-detected; names may vary by backend).
  sea_area_count?: number;
  area_km2?: number;
  includes_territories?: boolean;
  /** Backend: the country has overseas territories (with/without differ). */
  territories_included?: boolean;
  /** Backend: [w,s,e,n] of the home waters of a country with overseas territories. */
  home_bbox?: BBox | null;
  // A point to anchor the map label to the largest polygon.
  label_point?: [number, number];
}

/** A single clicked site from GET /api/sites/{dataset}/{id}. */
export interface SiteDetail {
  dataset: string;
  id: string;
  name: string;
  designation?: string;
  iucn_cat?: string;
  status?: string;
  area_km2?: number;
  bbox?: BBox;
  // "protected": the site is itself an MPA/OECM, so the gap fields do not apply.
  // "seamount" / "vent": a deep-sea feature from the v2 tables (depth fields below).
  kind?: "important" | "protected" | "seamount" | "vent" | null;
  protected_share?: number | null;
  is_gap?: boolean | null;
  // MPAtlas level of the whole site (null share = not assessed, never 0).
  highly_protected_km2?: number | null;
  highly_protected_share?: number | null;
  mpatlas_coverage?: number | null;
  mpatlas_level?: MpatlasLevel | null;
  well_protected?: boolean | null;
  fishing_hours?: number | null;
  fishing_intensity?: number | null;
  places?: { id: string; name: string }[];
  release?: string;
  depth_m?: number | null;
  peak_depth_m?: number | null;
  active?: boolean | null;
  in_mining_claim?: boolean | null;
  mining_types?: string[] | null;
}

export type MpatlasLevel = "well_protected" | "not_well_protected" | "partly_assessed" | "not_assessed";
export type LevelCounts = Record<MpatlasLevel, number>;

/** GET /api/gaps?limit=1 (all sites, not only gaps): counts per MPAtlas level. */
export interface SiteLevels {
  total: number;
  level_counts: LevelCounts | null;
  well_min_share?: number;
}

/** GET /api/well-protected: feature ids per level, for the map view. */
export interface WellProtectedResponse {
  release?: string;
  well_min_share: number;
  total: number;
  level_counts: LevelCounts;
  feature_ids: {
    well_protected: string[];
    not_well_protected: string[];
    partly_assessed: string[];
    not_assessed: string[];
  };
}

/** GET /api/overlap: where important-area types (or chosen layers) overlap. */
export interface OverlapResponse {
  release?: string;
  mode: "two_or_more" | "all";
  group_by: "dataset" | "category";
  groups: { id: string; label: string; layers: string[]; datasets: string[]; area_km2: number | null }[];
  status: "ok" | "not_assessed";
  overlap_km2: number | null;
  union_km2: number | null;
  share_of_union: number | null;
  by_count: Record<string, number>;
  caveats?: string[];
}

/** One gap row from GET /api/gaps. */
export interface GapRow {
  name: string;
  dataset: string;
  id?: string;
  area_km2?: number;
  /** Share of the whole site covered by MPAs/OECMs; null when unknown. */
  protected_share?: number | null;
  bbox?: BBox;
  place_id?: string;
  iso3?: string[];
  fishing_hours?: number | null;
  fishing_intensity?: number | null;
}
export interface GapsResponse {
  scope?: unknown;
  release?: string;
  gaps: GapRow[];
  /** All gaps in scope, across pages (the API's `total`). */
  total: number;
}

/** Backend limits/definitions from GET /api/help (all optional; two shapes supported). */
export interface HelpInfo {
  // Flat shape.
  upload_limit_mb?: number;
  upload_limit_bytes?: number;
  // Nested shape (real backend): { upload: { max_mb, max_bytes, ... } }.
  upload?: { max_mb?: number; max_bytes?: number; max_features?: number; text?: string };
  important_areas?: string[];
  definitions?: Record<string, string>;
  /** What each dataset and region type means (one source with REST/MCP/llms.txt). */
  glossary?: GlossaryEntry[];
}

export interface GlossaryEntry {
  id: string;
  term: string;
  text: string;
  dataset_id?: string | null;
  status?: string | null;
}

export type DatasetCategory = "protected" | "important" | "pressure" | "other";

export interface QualityCounts {
  checked?: number;
  fixed?: number;
  flagged?: number;
  quarantined?: number;
  count?: number;
}

export interface Dataset {
  dataset_id: string;
  title: string;
  /** A plain-language description (layer info popover, Data tab). */
  description?: string | null;
  short_name?: string;
  category?: DatasetCategory;
  source_url?: string;
  licence?: string;
  /** How the source asks to be cited (Data tab). */
  citation?: string | null;
  version?: string | null;
  release_date?: string | null;
  status: "available" | "upcoming" | string;
  raw_count?: number | null;
  kept_count?: number | null;
  caveats?: string[];
  quality?: (QualityCounts & { categories?: Record<string, QualityCounts> }) | null;
  layers?: string[];
  tiles?: string; // tile name, defaults to dataset_id
}

export type IndicatorStatus = "ok" | "partial" | "not_assessed" | "not_available_yet" | string;

export interface IndicatorResult {
  indicator: "pct_protected" | "pct_highly_protected" | "pct_important_protected" | "pressure_level" | string;
  value: number | string | null;
  numerator_km2?: number | null;
  denominator_km2?: number | null;
  data_coverage?: number | null;
  status: IndicatorStatus;
  datasets?: string[];
  release?: string;
  method?: string;
  caveats?: string[];
  /** pressure_level only (ADR 0006): value is fishing hours per km2 per year. */
  level?: "low" | "medium" | "high" | "very_high" | null;
  unit?: string | null;
  fishing_hours_per_year?: number | null;
  share_in_protected?: number | null;
  share_in_highly_protected?: number | null;
  window?: number[] | null;
  /** pct_protected only: MPAs and OECMs apart (shares 0-1 of the scope; the overlap counts once in value). */
  share_mpa?: number | null;
  share_oecm?: number | null;
  share_mpa_and_oecm?: number | null;
  /** pct_highly_protected only (release 2026-12-13 on): MPAtlas less protected and no-level zones; shares
   *  of the whole scope since 2026-12-15.1, with the unresolved area (one shape, conflicting levels) and
   *  the 10-cell breakdown in km² (wdpa_s … other_n). */
  share_less_protected?: number | null;
  share_unassessed?: number | null;
  share_unresolved?: number | null;
  unresolved_km2?: number | null;
  unresolved_records?: number | null;
  breakdown?: Record<string, number> | null;
}

export interface ScopeInfo {
  place_ids?: string[];
  include_territories?: boolean;
  includes_territories?: boolean;
  sea_area_count?: number;
  sea_areas?: number;
  /** True when a selected country has overseas territories, so the toggle changes something. */
  territories_available?: boolean;
  /** True when a selected country has disputed waters, so the disputed toggle changes something. */
  disputed_available?: boolean;
  disputed_excluded?: string[];
  disputed_included?: string[];
  include_disputed?: boolean;
  area_km2?: number;
  total_km2?: number;
}

export interface IndicatorsResponse {
  scope?: ScopeInfo;
  release?: string;
  indicators: IndicatorResult[];
}

export interface UploadResponse {
  status?: string;
  upload_id?: string;
  message?: string;
  feature_count?: number;
  geojson: GeoJSON.FeatureCollection;
}

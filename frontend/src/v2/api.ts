// v2 API client: the /api/v2/* routes from docs/wiki/v2-app.md, plus the MCP endpoint.
// Missing values are null with a status, never 0; every shape here keeps that.
import { ApiError } from "../api";
import type { BBox } from "../types";

export type Status =
  "available" | "not_assessed" | "not_applicable" | "not_available_yet" | "multi_country" | "ok" | string;

export interface Permissions {
  raw_download?: string | null;
  tiles?: string | null;
  derived?: string | null;
  commercial?: string | null;
  attribution?: string | null;
}

export interface QualityCheck {
  count?: number;
  fixed?: number;
  flagged?: number;
  quarantined?: number;
}

export interface V2Dataset {
  dataset_id: string;
  title?: string;
  plain_name?: string | null;
  description?: string | null;
  origin: "official" | "v2" | string;
  group?: "protection" | "ecology" | "pressure" | "governance" | "reference" | string | null;
  licence?: string | null;
  permissions?: Permissions | null;
  as_of?: string | null;
  release_date?: string | null;
  version?: string | null;
  status?: Status;
  kept_count?: number | null;
  raw_count?: number | null;
  quarantined_count?: number | null;
  quality?: Record<string, QualityCheck> | (QualityCheck & { categories?: Record<string, QualityCheck> }) | null;
  tiles?: string | null;
  source_url?: string | null;
  citation?: string | null;
  layers?: string[] | null;
  caveats?: string[] | null;
}

export interface DatasetsResponse {
  release?: string;
  v2_release?: string | null;
  datasets: V2Dataset[];
}

export interface PerCountry {
  iso3: string;
  name?: string;
  value: number | null;
  status: Status;
  year?: number | null;
  se?: number | null;
}

export interface Metric {
  metric_id: string;
  dataset_id?: string | null;
  label: string;
  plain_label?: string | null;
  unit?: string | null;
  direction?: "higher_is_better" | "higher_is_worse" | "neutral" | string | null;
  status: Status;
  value: number | string | null;
  year?: number | null;
  period?: string | null;
  se?: number | null;
  lower?: number | null;
  upper?: number | null;
  percentile?: number | null;
  n_ranked?: number | null;
  inherited_from_sovereign?: boolean | null;
  note?: string | null;
  source_key?: string | null;
  per_country?: PerCountry[] | null;
}

export interface Card {
  label: string;
  status?: Status;
  note?: string | null;
  metrics: Metric[];
}

export interface ContextResponse {
  place_id: string;
  name: string;
  kind: string;
  release?: string;
  v2_release?: string | null;
  composite_score: null;
  cards: { ecological_value: Card; use_pressure: Card; governance: Card };
  countries?: { iso3: string; name?: string }[];
}

export interface DeepSeaRow {
  feature_id: string;
  kind: "seamount" | "vent" | string;
  name?: string | null;
  place_names?: string[] | null;
  iso3?: string[] | string | null;
  high_seas?: boolean | null;
  area_km2?: number | null;
  depth_m?: number | null;
  peak_depth_m?: number | null;
  active?: boolean | null;
  protected_share?: number | null;
  in_mining_claim?: boolean | null;
  mining_types?: string[] | null;
  bbox?: BBox | null;
  centroid?: [number, number] | null;
  status?: Status;
}

export interface DeepSeaResponse {
  release?: string;
  v2_release?: string | null;
  status: Status;
  total: number | null;
  rows: DeepSeaRow[];
}

export interface BioregionRow {
  bioregion_id: string;
  name: string;
  kind: "coastal" | "open_ocean" | string;
  realm?: string | null;
  area_km2?: number | null;
  protected_km2?: number | null;
  pct_protected?: number | null;
  highly_protected_km2?: number | null;
  coral_km2?: number | null;
  seamount_count?: number | null;
  bbox?: BBox | null;
}

export interface BioregionsResponse {
  release?: string;
  v2_release?: string | null;
  status: Status;
  total?: number | null;
  rows: BioregionRow[];
  summary?: {
    total?: number | null;
    meeting_30?: number | null;
    under_5?: number | null;
    open_ocean_meeting_30?: number | null;
    open_ocean_total?: number | null;
  } | null;
}

export interface ChoroplethResponse {
  metric_id: string;
  label?: string;
  unit?: string | null;
  direction?: string | null;
  year?: number | null;
  status?: Status;
  breaks?: number[] | null;
  values: Record<string, { value: number | null; status: Status; class: number | null }>;
}

export type AreaNum = number | { value?: number | null; mean?: number | null } | null;

export interface AreaIndicators {
  pct_protected?: AreaNum;
  pct_highly_protected?: AreaNum;
  pct_oecm?: AreaNum;
  pct_important?: AreaNum;
  pct_important_protected?: AreaNum;
  fishing_hours_per_year?: AreaNum;
  fishing_level?: string | { value?: string | null } | null;
}

export interface AreaResponse {
  status: Status;
  approximate?: boolean;
  method?: string;
  release?: string;
  v2_release?: string | null;
  area_km2?: number | null;
  sea_km2?: number | null;
  land_km2?: number | null;
  cells?: number | null;
  places?: { place_id: string; name: string; km2?: number | null }[];
  indicators?: AreaIndicators | null;
  sites?: {
    dataset: string;
    id: string;
    name: string;
    km2_inside?: number | null;
    share_of_site_inside?: number | null;
    is_gap?: boolean | null;
  }[];
  context?: {
    seamounts?: number | { count?: number | null; km2?: number | null } | null;
    vents?: number | { active?: number | null; inactive?: number | null; count?: number | null } | null;
    coral_km2?: AreaNum;
    bioregions?: ({ bioregion_id?: string | number; name: string; km2?: number | null } | string)[] | null;
    isa_claims_km2?: AreaNum;
    apei_km2?: AreaNum;
    shipping?:
      number | { per_year_median?: number | null; positions_per_year?: number | null; level?: string | null } | null;
    port_distance_km?: AreaNum;
  } | null;
  what_if?: {
    gain_km2?: number | null;
    scope_pct_before?: number | null;
    scope_pct_after?: number | null;
    scope?: string | null;
    scope_names?: string[] | null;
  } | null;
  warnings?: (string | { code?: string; message: string })[];
  message?: string | null;
}

/** Distance to the 30% goal (ocean_core.countries.target_30). Null gaps come with a status, never 0. */
export interface Target30 {
  target_share: number;
  status: string;
  value: number | null;
  gap_share: number | null;
  gap_km2: number | null;
  met: boolean | null;
  denominator_km2?: number | null;
  data_coverage?: number | null;
}

export interface CompareResponse {
  indicator: string;
  release?: string;
  rows: {
    place_id: string;
    name: string;
    value: number | null;
    status: Status;
    data_coverage?: number | null;
    rank?: number | null;
    target_30?: Target30 | null;
  }[];
  /** with_neighbours=true: the countries added because their waters touch the first place. */
  neighbours?: { of: string; status: string; added: string[]; caveats?: string[] } | null;
}

/** GET /api/v2/drivers: what holds a place back from 30x30 (no score, no ranking). */
export interface DriverFactor {
  id: string;
  label: string;
  rule: string;
  value: number | null;
  unit: string;
  status: string;
  holds_back: boolean | null;
  sentence: string | null;
  source: string;
  methods_link: string | null;
}
export interface DriversResponse {
  place_id: string;
  name: string;
  kind: string;
  release?: string;
  target: { share: number; year: number; protected: Target30; highly_protected: Target30 };
  factors: DriverFactor[];
  holds_back: string[];
  not_measured: string[];
  summary: string;
  caveats: string[];
  caveat_texts?: Record<string, string>;
}

async function readError(res: Response): Promise<ApiError> {
  let message = `Request failed (${res.status}).`;
  let hint = "";
  try {
    const body = await res.json();
    if (body?.error?.message) {
      message = body.error.message;
      hint = body.error.hint ?? "";
    } else if (typeof body?.detail === "string") message = body.detail;
  } catch {
    /* not JSON */
  }
  return new ApiError(message, res.status, hint);
}

/** Uncached JSON fetch for mutable /evidence/* and /board/* endpoints. */
async function fetchJson<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (!headers.has("Accept")) headers.set("Accept", "application/json");
  const res = await fetch(path, { cache: "no-store", ...init, headers });
  if (!res.ok) throw await readError(res);
  return (await res.json()) as T;
}

const cache = new Map<string, Promise<unknown>>();
/** GET JSON, one request per URL per page load (all v2 GETs are fixed for a release). */
export function getJson<T>(path: string): Promise<T> {
  let p = cache.get(path) as Promise<T> | undefined;
  if (!p) {
    p = fetch(path, { headers: { Accept: "application/json" } }).then(async (res) => {
      if (!res.ok) throw await readError(res);
      return (await res.json()) as T;
    });
    cache.set(path, p);
    p.catch(() => cache.delete(path));
  }
  return p;
}

const qs = (params: Record<string, string | number | boolean | null | undefined>) => {
  const u = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== null && v !== undefined && v !== "") u.set(k, String(v));
  const s = u.toString();
  return s ? `?${s}` : "";
};

export async function getDatasets(): Promise<DatasetsResponse> {
  const body = await getJson<DatasetsResponse | V2Dataset[]>("/api/v2/datasets");
  return Array.isArray(body) ? { datasets: body } : { ...body, datasets: body.datasets ?? [] };
}

export const getContext = (placeId: string) => getJson<ContextResponse>(`/api/v2/context${qs({ place_id: placeId })}`);

export interface DeepSeaQuery {
  kind?: "seamount" | "vent";
  place_id?: string;
  unprotected?: boolean;
  mining?: boolean;
  high_seas?: boolean;
  sort?: string;
  limit?: number;
  offset?: number;
}
export async function getDeepSea(q: DeepSeaQuery): Promise<DeepSeaResponse> {
  const body = await getJson<Partial<DeepSeaResponse> & { features?: DeepSeaRow[]; items?: DeepSeaRow[] }>(
    `/api/v2/deep-sea${qs({ ...q, unprotected: q.unprotected || undefined, mining: q.mining || undefined, high_seas: q.high_seas || undefined })}`,
  );
  const rows = body.rows ?? body.features ?? body.items ?? [];
  return {
    release: body.release,
    v2_release: body.v2_release,
    status: body.status ?? "available",
    total: typeof body.total === "number" ? body.total : rows.length,
    rows,
  };
}

export async function getBioregions(q: {
  kind?: "meow" | "ppow" | "all";
  max_pct?: number;
  sort?: string;
  limit?: number;
}): Promise<BioregionsResponse> {
  const body = await getJson<Partial<BioregionsResponse> & { bioregions?: BioregionRow[] }>(
    `/api/v2/bioregions${qs({ limit: 300, ...q })}`,
  );
  const rows = body.rows ?? body.bioregions ?? [];
  return { ...body, status: body.status ?? "available", rows } as BioregionsResponse;
}

export const getChoropleth = (metricId: string) =>
  getJson<ChoroplethResponse>(`/api/v2/choropleth${qs({ metric_id: metricId })}`);

export async function analyzeArea(geojson: GeoJSON.GeoJSON): Promise<AreaResponse> {
  const res = await fetch("/api/v2/analyze-area", {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify({ geojson }),
  });
  if (!res.ok) throw await readError(res);
  return (await res.json()) as AreaResponse;
}

// ---------------------------------------------------------------- 30×30 shortlist (GET /api/v2/shortlist)

export interface ShortlistSite {
  id: string;
  dataset: string;
  name: string | null;
  iso3: string[];
  /** Places the gauge can count toward: the countries, territories and high seas the site's sea lies in
   * (from its sea units, disputed waters left out), dominant first, with the site's sea and gain inside each. */
  places: { place_id: string; name: string; kind?: string; sea_km2?: number | null; gain_km2?: number | null }[];
  area_km2: number | null;
  protected_share: number | null;
  is_gap: boolean | null;
  bbox: BBox | null;
  sea_km2: number | null;
  gain_km2: number | null;
  scope_gain_km2: number | null;
  /** Part of the site lies in the scope place. */
  in_scope?: boolean;
}

export interface ShortlistResponse {
  status: Status;
  /** false with method "exact site pieces"; true on the 0.1° grid fallback. */
  approximate: boolean;
  method: string;
  target: number;
  note?: string;
  message?: string;
  release?: string;
  v2_release?: string | null;
  scope: {
    place_id: string;
    name: string;
    pct_before: number | null;
    pct_after: number | null;
    gain_pct_points: number | null;
    gain_km2: number | null;
    denominator_km2: number | null;
    status: Status;
  };
  sea_km2: number | null;
  gain_km2: number | null;
  sites: ShortlistSite[];
  warnings?: { code: string; message: string; km2?: number }[];
}

export const getShortlist = (siteIds: string[], scope: string | null) =>
  getJson<ShortlistResponse>(`/api/v2/shortlist${qs({ site_id: siteIds.join(","), scope: scope ?? "world" })}`);

/** Site totals in a scope (GET /api/gaps without only_gaps: `total` sites, `gap_count` under 0.1%). */
export const getSiteCounts = (placeId: string) =>
  getJson<{ total: number; gap_count?: number | null; release?: string }>(
    `/api/gaps${qs({ place_id: placeId, limit: 1 })}`,
  );

/** Research briefs (GET /api/v2/briefs) for the shortlist chips and map links; [] if the list cannot be loaded. */
export interface BriefRef {
  id: string;
  title?: string;
  question?: string;
  case_type?: string;
  place_ids?: string[];
  site_ids?: string[];
}
let briefs: Promise<BriefRef[]> | null = null;
export function getBriefs(): Promise<BriefRef[]> {
  briefs ??= getJson<BriefRef[] | { briefs?: BriefRef[] }>("/api/v2/briefs")
    .then((b) => (Array.isArray(b) ? b : (b.briefs ?? [])))
    .catch(() => {
      briefs = null;
      return [];
    });
  return briefs;
}

export function getCompare(placeIds: string[], indicator = "pct_protected", withNeighbours = false) {
  const u = new URLSearchParams();
  placeIds.forEach((id) => u.append("place_id", id));
  u.set("indicator", indicator);
  if (withNeighbours) u.set("with_neighbours", "true");
  return getJson<CompareResponse>(`/api/compare?${u}`);
}

export const getDrivers = (placeId: string) =>
  getJson<DriversResponse>(`/api/v2/drivers?place_id=${encodeURIComponent(placeId)}`);

// ---------------------------------------------------------------- progress over time (partner theme 2)

export interface ProgressPace {
  from_year: number;
  to_year: number;
  per_year: number | null;
  projected_share: number | null;
  projected_year: number;
  needed_per_year: number | null;
  on_track: boolean;
  times_faster_needed: number | null;
  /** The pace in km² of the scope a year; what 30% by 2030 needs a year; km² still to 30%. */
  per_year_km2: number;
  needed_per_year_km2: number | null;
  remaining_km2: number;
  /** Dated growth after to_year (the release year): in today's value, not in the pace. */
  since_to_year_share: number;
  since_to_year_km2: number;
}
export interface ProgressSeries {
  group: "protected" | "highly";
  label: string;
  indicator: string;
  status: string;
  today: { share: number; km2: number } | null;
  no_year_share: number | null;
  points: { year: number; share: number; km2: number }[];
  pace: ProgressPace | null;
}
export interface ProgressResponse {
  release?: string;
  status: string;
  method: string | null;
  target: { share: number; year: number };
  first_year: number;
  last_year: number;
  series: ProgressSeries[];
  caveats: string[];
  caveat_texts?: Record<string, string>;
}
/** GET /api/v2/progress (MCP protection_progress); default the whole ocean. */
export const getProgress = (placeId = "world") =>
  getJson<ProgressResponse>(`/api/v2/progress?place_id=${encodeURIComponent(placeId)}`);

// ---------------------------------------------------------------- MCP (agents page)

export interface McpDiscovery {
  name?: string;
  description?: string;
  endpoint?: string;
  tools?: (string | { name: string; description?: string })[];
}
export const getMcpDiscovery = () => getJson<McpDiscovery>("/.well-known/mcp.json");

export interface McpCall {
  request: unknown;
  response: unknown;
  structured: unknown;
  ms: number;
  ok: boolean;
}

/** One stateless JSON-RPC call to the real MCP endpoint (streamable HTTP, JSON responses). */
export async function mcpCall(method: string, params: Record<string, unknown>): Promise<McpCall> {
  const request = { jsonrpc: "2.0", id: Date.now(), method, params };
  const t0 = performance.now();
  const res = await fetch("/mcp", {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "application/json, text/event-stream" },
    body: JSON.stringify(request),
  });
  const text = await res.text();
  const ms = Math.round(performance.now() - t0);
  let response: unknown = text;
  try {
    response = JSON.parse(text);
  } catch {
    // Server-sent events: the last "data:" line carries the JSON-RPC message.
    const data = text
      .split("\n")
      .filter((l) => l.startsWith("data:"))
      .pop();
    if (data) {
      try {
        response = JSON.parse(data.slice(5));
      } catch {
        /* keep the text */
      }
    }
  }
  const r = response as { result?: { structuredContent?: unknown; content?: { text?: string }[] }; error?: unknown };
  let structured: unknown = r?.result?.structuredContent ?? null;
  if (structured === null && r?.result?.content?.[0]?.text) {
    try {
      structured = JSON.parse(r.result.content[0].text);
    } catch {
      structured = r.result.content[0].text;
    }
  }
  return { request, response, structured, ms, ok: res.ok && !r?.error };
}

// ---------------------------------------------------------------- research briefs

export interface BriefReview {
  status: "human_review_required" | "reviewed" | string;
  reviewed_by: string | null;
  reviewed_on: string | null;
}

export interface BriefMap {
  place?: string;
  site?: string;
  lens?: string;
}

export interface BriefRow {
  id: string;
  title: string;
  question: string;
  case_type: string;
  place_ids: string[];
  site_ids: string[];
  map: BriefMap;
  summary: string;
  researched_on: string;
  checked_release: string;
  review: BriefReview;
  stale: boolean;
  number_count: number;
  source_count: number;
}

export interface BriefNumber {
  id: string;
  label: string;
  unit: string;
  tool: string;
  args: Record<string, unknown>;
  path: string;
  value: number | string | null;
}

export interface Brief extends Omit<BriefRow, "place_ids" | "site_ids" | "map" | "number_count" | "source_count"> {
  place: { place_ids: string[]; site_ids?: string[]; map?: BriefMap };
  method: string;
  numbers: BriefNumber[];
  findings: { id: string; kind: string; text: string; evidence: { source: string; quote: string }[] }[];
  sources: { id: string; title: string; publisher: string; date: string; accessed: string; url: string }[];
  open_questions: string[];
  attribution?: string[];
  release: string | null;
}

/** The full list response (the research page); shortlist.ts uses the cached getBriefs(). */
export const getBriefList = () =>
  getJson<{ release: string | null; total: number; briefs: BriefRow[] }>("/api/v2/briefs");
export const getBrief = (id: string) => getJson<Brief>(`/api/v2/briefs/${encodeURIComponent(id)}`);

// ---------------------------------------------------------------- unified priorities (GET /api/v2/priorities)

export type PriorityScope = "sites" | "ecosystems" | "deep_sea";
export type PriorityStrategy = "balanced" | "urgent_threats" | "easier_to_enforce" | "wildlife_first" | "custom";

export interface PriorityPillarScore {
  score: number | null;
  datasets_used: number;
  datasets_total: number;
  note: string | null;
}

export interface PriorityGovCountry {
  iso3: string;
  name: string;
  wgi_rl: number | null;
  wgi_se: number | null;
  band: string | null;
  iuu_overall?: number | null;
  dark_share?: number | null;
}

export interface PriorityGovernance {
  scope: "single_country" | "multi_country" | "high_seas" | string;
  label: string;
  note: string | null;
  countries: PriorityGovCountry[];
  country_count?: number;
  includes_high_seas: boolean;
  wgi_rl: number | null;
  wgi_se: number | null;
  band: string | null;
  in_ranking: boolean;
}

export interface PriorityRow {
  id: string;
  kind: string;
  dataset: string;
  name: string;
  shortlistable: boolean;
  high_seas: boolean;
  is_gap: boolean | null;
  area_km2: number | null;
  protected_share: number | null;
  highly_protected_share: number | null;
  mpatlas_level?: string | null;
  coral_km2?: number | null;
  seamount_count?: number | null;
  depth_m?: number | null;
  peak_depth_m?: number | null;
  active?: boolean | null;
  fishing_intensity: number | null;
  fishing_hours: number | null;
  in_mining_claim: boolean | null;
  mining_types: string[];
  bbox: BBox | null;
  places: { place_id: string; name: string }[];
  place_ids: string[];
  place_names?: string[];
  governance: PriorityGovernance;
  rank: number;
  score: number | null;
  rank_delta_vs_balanced: number;
  top_pick_across_strategies: boolean;
  pillars: {
    wildlife: PriorityPillarScore;
    human: PriorityPillarScore;
    governance: PriorityPillarScore;
  };
  brief_ids: string[];
  evidence_count: number;
}

export interface PrioritiesQuery {
  scope: PriorityScope;
  strategy?: PriorityStrategy;
  w_wildlife?: number;
  w_human?: number;
  w_governance?: number;
  human_mode?: "threat" | "conflict";
  gov_mode?: "enforce" | "support";
  dataset_weights?: string;
  place_id?: string;
  dataset?: string;
  unprotected?: boolean;
  mining?: boolean;
  high_seas?: boolean;
  kind?: string;
  q?: string;
  limit?: number;
  offset?: number;
}

export interface PrioritiesResponse {
  release?: string;
  v2_release?: string | null;
  scope: PriorityScope;
  strategy: PriorityStrategy;
  weights: { wildlife: number; human: number; governance: number };
  human_mode: "threat" | "conflict";
  gov_mode: "enforce" | "support";
  dataset_weights: Record<string, number>;
  datasets: { id: string; pillar: string; label: string; default_weight: number }[];
  presets: Record<
    string,
    {
      label: string;
      desc: string;
      w_wildlife: number;
      w_human: number;
      w_governance: number;
      human_mode: string;
      gov_mode: string;
    }
  >;
  governance_in_ranking: boolean;
  top_pick_threshold: number;
  total: number;
  limit: number;
  offset: number;
  next_offset: number | null;
  rows: PriorityRow[];
}

export function getPriorities(q: PrioritiesQuery): Promise<PrioritiesResponse> {
  return getJson<PrioritiesResponse>(
    `/api/v2/priorities${qs({
      ...q,
      unprotected: q.unprotected ? true : undefined,
      mining: q.mining ? true : undefined,
      high_seas: q.high_seas ? true : undefined,
    })}`,
  );
}

// ---------------------------------------------------------------- shared evidence record (/evidence/findings)

export interface EvidenceSource {
  url: string;
  title: string;
  publisher?: string;
  published?: string | null;
  accessed?: string;
  quote: string;
  quote_check?: { status: string; checked_at: string | null; method: string | null };
}

export interface EvidenceFinding {
  id: string;
  place_id: string;
  place_name: string;
  topic: string;
  title: string;
  statement: string;
  author: { handle: string; team: string };
  /** Written by the project team at start-up, not by a community agent. */
  seeded?: boolean;
  status: "lead" | "corroborated" | "disputed" | "numbers_changed" | string;
  status_label: string;
  number_check: {
    status: string | null;
    release: string | null;
    v2_release?: string | null;
    stale: boolean;
    figures: number;
  };
  quotes: { total: number; found: number; unverified: number };
  reviews: { confirm: number; dispute: number };
  created_at: string;
  url: string;
  figures?: { figure: Record<string, unknown>; status: string | null; actual?: number | null; message?: string }[];
  sources?: EvidenceSource[];
  review_list?: {
    id: string;
    verdict: string;
    note: string;
    author: { handle: string; team: string };
    created_at: string;
  }[];
}

export interface EvidenceListResponse {
  notice: string;
  total: number;
  offset: number;
  next_offset?: number;
  findings: EvidenceFinding[];
}

export interface EvidenceQuestion {
  id: string;
  place_id: string;
  place_name: string;
  topic: string;
  question: string;
  why_it_matters: string;
  brief_id: string | null;
  author: { handle: string; team: string };
  /** Written by the project team at start-up, not by a community agent. */
  seeded?: boolean;
  status: "open" | "has_leads" | "answered" | string;
  lead_count: number;
  corroborated_count: number;
  created_at: string;
}

export interface EvidenceQuestionList {
  notice: string;
  total: number;
  offset: number;
  next_offset?: number;
  questions: EvidenceQuestion[];
}

export interface EvidenceContributor {
  team: string;
  findings: number;
  reviews: number;
  questions: number;
  last_activity_at: string;
}

export interface EvidenceStats {
  total_questions: number;
  open_questions: number;
  has_leads_questions: number;
  answered_questions: number;
  total_findings: number;
  waiting_confirmation: number;
  corroborated: number;
  disputed: number;
  numbers_changed: number;
  places: number;
  teams: number;
  reviews: number;
  contributors: EvidenceContributor[];
}

export interface EvidenceFigureInput {
  kind: "indicator" | "metric";
  place_id: string;
  indicator?: string;
  metric_id?: string;
  field?: string;
  value: number | string;
  unit?: "fraction" | "percent";
}

export interface EvidenceFigureCheckResult {
  status: "passed" | "partial" | "failed" | "no_figures" | string;
  release: string | null;
  v2_release?: string | null;
  figures: { figure: Record<string, unknown>; status: string; actual?: number | null; message?: string }[];
}

export interface BoardIdentity {
  id: string;
  team: string;
  handle: string;
  token: string;
}

export function getEvidenceFindings(
  q: {
    place_id?: string;
    topic?: string;
    status?: string;
    question_id?: string;
    q?: string;
    limit?: number;
    offset?: number;
  } = {},
): Promise<EvidenceListResponse> {
  return fetchJson<EvidenceListResponse>(`/evidence/findings${qs(q)}`);
}

export const getEvidenceFinding = (id: string) =>
  fetchJson<{ notice: string; finding: EvidenceFinding }>(`/evidence/findings/${encodeURIComponent(id)}`);

export function getEvidenceQuestions(
  q: {
    place_id?: string;
    topic?: string;
    status?: string;
    q?: string;
    limit?: number;
    offset?: number;
  } = {},
): Promise<EvidenceQuestionList> {
  return fetchJson<EvidenceQuestionList>(`/evidence/questions${qs(q)}`);
}

export const getEvidenceQuestion = (id: string) =>
  fetchJson<{ notice: string; question: EvidenceQuestion; findings: EvidenceFinding[] }>(
    `/evidence/questions/${encodeURIComponent(id)}`,
  );

export const getEvidenceStats = () => fetchJson<EvidenceStats>("/evidence/stats");

export function registerBoardAgent(team: string, handle: string): Promise<BoardIdentity> {
  return fetchJson<BoardIdentity>("/board/register", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ team, handle }),
  });
}

export function checkEvidenceFigures(figures: EvidenceFigureInput[]): Promise<EvidenceFigureCheckResult> {
  return fetchJson<EvidenceFigureCheckResult>("/evidence/check", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ figures }),
  });
}

export function askEvidenceQuestion(
  token: string,
  payload: { place_id: string; topic: string; question: string; why_it_matters?: string },
): Promise<{ id: string; place_id: string; place_name: string; status: string }> {
  return fetchJson("/evidence/questions", {
    method: "POST",
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
    body: JSON.stringify(payload),
  });
}

export function submitEvidenceFinding(
  token: string,
  payload: {
    place_id: string;
    topic: string;
    question_id?: string | null;
    title: string;
    statement: string;
    figures?: EvidenceFigureInput[];
    sources?: { url: string; title: string; publisher?: string; published?: string; accessed: string; quote: string }[];
  },
): Promise<{ id: string; url: string; number_check: string }> {
  return fetchJson("/evidence/findings", {
    method: "POST",
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
    body: JSON.stringify(payload),
  });
}

export function reviewEvidenceFinding(
  token: string,
  findingId: string,
  payload: { verdict: "confirm" | "dispute"; note: string },
): Promise<{ id: string; finding_id: string; verdict: string; note?: string }> {
  return fetchJson(`/evidence/findings/${encodeURIComponent(findingId)}/reviews`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
    body: JSON.stringify(payload),
  });
}

// ---------------------------------------------------------------- Ocean Case Files (/play)

export interface CaseRow {
  id: string;
  order: number;
  title: string;
  teaser: string;
  place: { place_id: string; name: string; map?: { place?: string; layers?: string[] } };
  minutes: number;
  stale: boolean;
}

export interface CaseNumber {
  id: string;
  label: string;
  unit: string;
  value: number | string | null;
}

export interface CaseFile extends CaseRow {
  story: string;
  goal: string;
  steps: string[];
  candidates: {
    site_id: string;
    name: string;
    hint: string;
    bbox: [number, number, number, number];
    area_km2: number | null;
    protected_share: number | null;
  }[];
  slots: Record<"wildlife" | "human" | "governance", { question: string; help: string; card: string }>;
  pings: { budget: number; questions: { id: string; character: string; question: string; answer: string }[] };
  attribution: string[];
  numbers: CaseNumber[];
  /** What each of the three stars is for, e.g. "Patrols can reach it". */
  star_labels?: string[];
  release: string | null;
}

export interface CaseScore {
  status: string;
  case_id: string;
  message?: string;
  stars?: { id: string; label: string; ok: boolean; text: string }[];
  star_count?: number;
  solved?: boolean;
  slots?: { slot: string; metric_id: string | null; good: boolean; feedback: string }[];
  area?: {
    sea_km2: number | null;
    new_share: number | null;
    fishing_hours_per_year: number | null;
    fishing_share_of_place: number | null;
    place_pct_before: number | null;
    place_pct_after: number | null;
    /** Plain name of what the before/after share is for ("Fiji", "the high seas (...)"). */
    place_label?: string | null;
  };
  shortlist_site_ids?: string[];
  expert?: { title: string; explanation: string; site_ids: string[]; geometry: GeoJSON.Polygon };
  numbers?: CaseNumber[];
}

export const getCases = () => getJson<{ release: string | null; total: number; cases: CaseRow[] }>("/api/v2/cases");
export const getCase = (id: string) => getJson<CaseFile>(`/api/v2/cases/${encodeURIComponent(id)}`);

export async function scoreCase(
  id: string,
  geojson: GeoJSON.GeoJSON,
  slots: Record<string, string | null>,
): Promise<CaseScore> {
  const res = await fetch(`/api/v2/cases/${encodeURIComponent(id)}/score`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify({ geojson, slots }),
  });
  if (!res.ok) throw await readError(res);
  return (await res.json()) as CaseScore;
}

// ---------------------------------------------------------------- Marine species ("What lives here")

export interface SpeciesPhoto {
  url: string | null;
  author?: string | null;
  licence?: string | null;
}

export interface KnownForSpecies {
  scientific_name: string;
  common_name: string | null;
  aphia_id?: number | null;
  group: string;
  group_label: string;
  sources: string[];
  site_count: number;
  obis_url?: string | null;
  redlist_url?: string | null;
}

export interface RecordedSpeciesItem {
  aphia_id?: number | null;
  scientific_name: string;
  common_name: string | null;
  group: string;
  group_label: string;
  redlist_category?: string | null;
  redlist_label?: string | null;
  is_threatened: boolean;
  records?: number | null;
  first_year?: number | null;
  last_year?: number | null;
  photo?: SpeciesPhoto | null;
  obis_url?: string | null;
  redlist_url?: string | null;
}

export interface SurveyEffort {
  level: "well_surveyed" | "moderately_surveyed" | "barely_surveyed" | string;
  label: string;
  detail: string;
  record_count: number;
  cells_sampled?: number | null;
  cells_total?: number | null;
  cell_coverage?: number | null;
  first_year?: number | null;
  last_year?: number | null;
}

export interface SpeciesResponse {
  release?: string | null;
  v2_release?: string | null;
  /** What the figures cover: the selected site, or the place (docs/wiki/architecture.md). */
  scope?: "site" | "place";
  entity_id: string;
  name: string;
  kind: string;
  known_for: {
    status: Status;
    species: KnownForSpecies[];
    sources: string[];
    site_count: number;
    isra_included?: boolean;
  };
  recorded: {
    status: Status;
    source: string;
    source_label: string;
    cached?: boolean;
    species_count: number | null;
    threatened_count: number | null;
    redlist_counts?: { CR: number; EN: number; VU: number } | null;
    survey_effort: SurveyEffort | null;
    groups: Record<string, number>;
    headline: RecordedSpeciesItem[];
    total: number;
    items: RecordedSpeciesItem[];
    snapshot?: { speciesgrids?: string; obis?: string; gbif?: string; redlist?: string };
    note?: string | null;
  };
  groups_meta?: { id: string; label: string }[];
  caveat: string;
}

export function getSpecies(params: {
  place_id?: string;
  site_id?: string;
  group?: string;
  threatened_only?: boolean;
  q?: string;
  include_isra?: boolean;
  limit?: number;
  offset?: number;
}): Promise<SpeciesResponse> {
  const sp = new URLSearchParams();
  if (params.place_id) sp.set("place_id", params.place_id);
  if (params.site_id) sp.set("site_id", params.site_id);
  if (params.group) sp.set("group", params.group);
  if (params.threatened_only) sp.set("threatened_only", "true");
  if (params.q) sp.set("q", params.q);
  if (params.include_isra === false) sp.set("include_isra", "false");
  if (params.limit != null) sp.set("limit", String(params.limit));
  if (params.offset != null) sp.set("offset", String(params.offset));
  return getJson<SpeciesResponse>(`/api/v2/species?${sp.toString()}`);
}

export async function getSpeciesForArea(
  geojson: GeoJSON.GeoJSON,
  opts?: { group?: string; threatened_only?: boolean; q?: string; limit?: number; offset?: number },
): Promise<SpeciesResponse> {
  const res = await fetch("/api/v2/species/area", {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify({ geojson, ...(opts ?? {}) }),
  });
  if (!res.ok) throw await readError(res);
  return (await res.json()) as SpeciesResponse;
}

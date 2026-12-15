import type {
  BBox,
  Dataset,
  GapsResponse,
  HelpInfo,
  IndicatorsResponse,
  OverlapResponse,
  PlaceDetail,
  PlaceSummary,
  SiteDetail,
  SiteLevels,
  UploadResponse,
  WellProtectedResponse,
} from "./types";

// Same origin: the backend serves frontend/dist, /api and /tiles.
export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
    public hint = "",
  ) {
    super(message);
  }
}

async function readError(res: Response): Promise<ApiError> {
  let message = `Request failed (${res.status}).`;
  let hint = "";
  try {
    const body = await res.json();
    if (body?.error?.message) {
      message = body.error.message;
      hint = body.error.hint ?? "";
    } else if (typeof body?.detail === "string") {
      message = body.detail; // FastAPI HTTPException shape (starter upload route)
    } else if (Array.isArray(body?.detail) && body.detail[0]?.msg) {
      message = body.detail[0].msg;
    }
  } catch {
    /* not JSON */
  }
  return new ApiError(message, res.status, hint);
}

async function getJson<T>(path: string, signal?: AbortSignal): Promise<T> {
  const res = await fetch(path, { signal, headers: { Accept: "application/json" } });
  if (!res.ok) throw await readError(res);
  return (await res.json()) as T;
}

/** Stats and gaps are fixed for a data release, so one page load asks for each URL once: callers
 *  asking for the same URL (the world headline, the gaps list, a re-toggle) share one request.
 *  A caller's AbortSignal only stops that caller waiting, never the shared request. Failures are
 *  not kept, so the next ask retries. */
const shared = new Map<string, Promise<unknown>>();
const SHARED_MAX = 200;
function getJsonShared<T>(path: string, signal?: AbortSignal): Promise<T> {
  let p = shared.get(path) as Promise<T> | undefined;
  if (!p) {
    p = getJson<T>(path);
    shared.set(path, p);
    p.catch(() => shared.delete(path));
    if (shared.size > SHARED_MAX) shared.delete(shared.keys().next().value!); // oldest first
  }
  if (!signal) return p;
  if (signal.aborted) return Promise.reject(new DOMException("Aborted", "AbortError"));
  return new Promise<T>((resolve, reject) => {
    const onAbort = () => reject(new DOMException("Aborted", "AbortError"));
    signal.addEventListener("abort", onAbort, { once: true });
    p!.then(resolve, reject).finally(() => signal.removeEventListener("abort", onAbort));
  });
}

export async function searchPlaces(q: string, opts: { kind?: string; limit?: number; signal?: AbortSignal } = {}) {
  return (await searchPlacesFull(q, opts)).places;
}

/** Full search response including did_you_mean. */
export async function searchPlacesFull(q: string, opts: { kind?: string; limit?: number; signal?: AbortSignal } = {}) {
  const params = new URLSearchParams({ q, limit: String(opts.limit ?? 10) });
  if (opts.kind) params.set("kind", opts.kind);
  const body = await getJson<{ places: PlaceSummary[]; did_you_mean?: PlaceSummary[] }>(
    `/api/places?${params}`,
    opts.signal,
  );
  return { places: body.places ?? [], didYouMean: body.did_you_mean ?? [] };
}

export const getPlace = (id: string) => getJson<PlaceDetail>(`/api/places/${encodeURIComponent(id)}`);

/** A single clicked site, restored from the URL. */
export const getSite = (dataset: string, id: string) =>
  getJson<SiteDetail>(`/api/sites/${encodeURIComponent(dataset)}/${encodeURIComponent(id)}`);

/** Backend limits and definitions. Optional endpoint; callers supply fallbacks. */
export async function getHelp(): Promise<HelpInfo | null> {
  try {
    return await getJson<HelpInfo>("/api/help");
  } catch {
    return null;
  }
}

export async function getDatasets(): Promise<Dataset[]> {
  const body = await getJson<Dataset[] | { datasets: Dataset[] }>("/api/datasets");
  return Array.isArray(body) ? body : (body.datasets ?? []);
}

/** Disputed waters (Marine Regions "Overlapping claim") are left out of country figures unless the
 *  user turns them on (URL disp=1); every scope request below carries the choice. */
let includeDisputed = false;
export function setIncludeDisputed(on: boolean) {
  includeDisputed = on;
}
const disputedParam = (params: URLSearchParams) => {
  if (includeDisputed) params.set("include_disputed", "true");
};

export function getIndicators(placeIds: string[], signal?: AbortSignal, layers?: string[], includeTerritories = true) {
  const params = new URLSearchParams();
  placeIds.forEach((id) => params.append("place_id", id));
  // Only important-area layer ids: the server keeps its default protected layers.
  if (layers?.length) params.set("layers", layers.join(","));
  params.set("include_territories", String(includeTerritories));
  disputedParam(params);
  return getJsonShared<IndicatorsResponse>(`/api/indicators?${params}`, signal);
}

/** Gaps for a place — important areas with no overlapping protection.
 *  The backend names the array `sites` (contract) or `gaps`; both are accepted, and each row's
 *  dataset/id fields (`dataset_id`/`feature_id` or `dataset`/`id`) are normalised here. */
export async function getGaps(
  placeIds: string[],
  opts: { datasets?: string[]; includeTerritories?: boolean; maxShare?: number; signal?: AbortSignal } = {},
): Promise<GapsResponse> {
  const params = new URLSearchParams();
  placeIds.forEach((id) => params.append("place_id", id));
  // The API filters by `dataset` (dataset ids, comma-separated); omitted = all important datasets.
  if (opts.datasets?.length) params.set("dataset", opts.datasets.join(","));
  // Gap rule of the active view; omitted = the official rule (under 0.1% protected).
  if (opts.maxShare !== undefined) params.set("max_share", String(opts.maxShare));
  if (opts.includeTerritories === false) params.set("include_territories", "false");
  disputedParam(params);
  params.set("only_gaps", "true");
  params.set("limit", "500"); // the API's max page; `total` is the real count either way
  const signal = opts.signal;
  const body = await getJsonShared<GapsResponse & { sites?: GapRowRaw[]; gaps?: GapRowRaw[] }>(
    `/api/gaps?${params}`,
    signal,
  );
  const raw = body.sites ?? body.gaps ?? [];
  const gaps = raw.map((r) => ({
    name: r.name,
    dataset: r.dataset ?? r.dataset_id ?? "",
    id: r.id ?? r.feature_id,
    area_km2: r.area_km2 ?? undefined,
    protected_share: r.protected_share ?? null,
    bbox: r.bbox,
    place_id: r.place_id,
    iso3: Array.isArray(r.iso3) ? r.iso3 : undefined,
    fishing_hours: r.fishing_hours ?? null,
    fishing_intensity: r.fishing_intensity ?? null,
  }));
  return {
    scope: body.scope,
    release: body.release,
    gaps,
    total: typeof body.total === "number" ? body.total : gaps.length,
  };
}

/** Every important site in scope (not only gaps), counted per MPAtlas level. */
export async function getSiteLevels(
  placeIds: string[],
  opts: { datasets?: string[]; includeTerritories?: boolean; signal?: AbortSignal } = {},
): Promise<SiteLevels> {
  const params = new URLSearchParams();
  placeIds.forEach((id) => params.append("place_id", id));
  if (opts.datasets?.length) params.set("dataset", opts.datasets.join(","));
  if (opts.includeTerritories === false) params.set("include_territories", "false");
  disputedParam(params);
  params.set("limit", "1");
  const body = await getJsonShared<{
    total?: number;
    level_counts?: SiteLevels["level_counts"];
    well_min_share?: number;
  }>(`/api/gaps?${params}`, opts.signal);
  return { total: body.total ?? 0, level_counts: body.level_counts ?? null, well_min_share: body.well_min_share };
}

/** World feature ids per MPAtlas level (what the "well protected" view draws). */
export function getWellProtected(datasets?: string[]) {
  const params = new URLSearchParams();
  if (datasets?.length) params.set("dataset", datasets.join(","));
  return getJsonShared<WellProtectedResponse>(`/api/well-protected${params.size ? `?${params}` : ""}`);
}

/** Overlap area of important-area types (default) or of chosen layers. */
export function getOverlap(
  placeIds: string[],
  opts: { layers?: string[]; mode?: "two_or_more" | "all"; includeTerritories?: boolean; signal?: AbortSignal } = {},
) {
  const params = new URLSearchParams();
  placeIds.forEach((id) => params.append("place_id", id));
  if (opts.layers?.length) params.set("layers", opts.layers.join(","));
  if (opts.mode && opts.mode !== "two_or_more") params.set("mode", opts.mode);
  if (opts.includeTerritories === false) params.set("include_territories", "false");
  disputedParam(params);
  return getJsonShared<OverlapResponse>(`/api/overlap?${params}`, opts.signal);
}
interface GapRowRaw {
  name: string;
  dataset?: string;
  dataset_id?: string;
  id?: string;
  feature_id?: string;
  area_km2?: number | null;
  protected_share?: number | null;
  bbox?: BBox;
  place_id?: string;
  iso3?: string[] | null;
  fishing_hours?: number | null;
  fishing_intensity?: number | null;
}

/** One row of GET /api/report (format=json); only the fields the Export report preview reads. */
export interface ReportRow {
  place: string;
  place_ids: string;
  area_km2?: number | null;
  pct_protected?: number | null;
  pct_highly_protected?: number | null;
  pct_important_protected?: number | null;
  pressure_class?: string | null;
  important_sites?: number | null;
  not_well_protected_sites?: number | null;
}

/** The report as JSON, for the Export report preview: the same rows the CSV / JSON download holds. */
export async function getReport(path: string, signal?: AbortSignal): Promise<{ rows: ReportRow[] }> {
  return getJsonShared<{ rows: ReportRow[] }>(path, signal);
}

/** Caveat code -> readable text. */
export async function getCaveats(): Promise<Record<string, string>> {
  const body = await getJson<{ caveats?: Record<string, string> }>("/api/caveats");
  return body.caveats ?? {};
}

export async function getHealth(): Promise<{ status: string; release?: string } | null> {
  try {
    return await getJson("/health");
  } catch {
    return null;
  }
}

export async function uploadGeoJson(file: File): Promise<UploadResponse> {
  const form = new FormData();
  form.append("file", file);
  const res = await fetch("/api/upload", { method: "POST", body: form });
  if (!res.ok) throw await readError(res);
  return (await res.json()) as UploadResponse;
}

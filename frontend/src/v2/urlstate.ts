// Real-route URL state: /, /map, /plan, /research, /data, /play (product-vision.md §3).
// Also accepts legacy ?page=... links and normalizes them into the new Page union.
import { lang } from "../i18n";

export type Page = "home" | "map" | "plan" | "research" | "data" | "play" | "methods";
export type Tab = "summary" | "context" | "sites";
export const PAGES: Page[] = ["home", "map", "plan", "research", "data", "play", "methods"];
export const TABS: Tab[] = ["summary", "context", "sites"];
/** Same cap as GET /api/v2/shortlist (ocean_core.area.MAX_SHORTLIST). */
export const MAX_SHORTLIST = 25;

export interface ViewState {
  page: Page;
  place: string | null;
  /** Visible layers, top of the stack first. */
  layers: string[];
  lens: string | null;
  tab: Tab;
  /** Camera: lon, lat, zoom. */
  at: [number, number, number] | null;
  site: string | null;
  /** Opacity per layer in percent (only those not at their default). */
  opacity: Record<string, number>;
  mode: "stack" | "overlap";
  /** Plan sub-view or Research brief id (`brief:<id>` or `?brief=`). */
  view: string | null;
  /** Non-default Plan weights and filters, validated by restorePlan. */
  plan: string | null;
  /** 30×30 shortlist: important-site ids (ebsa:…, imma:…), in the order they were added. */
  short: string[];
  /** Place the shortlist gauge counts toward (null = whole ocean). */
  scope: string | null;
  /** Ocean Case Files: the open case (on /map while playing, on /play to preselect). */
  case: string | null;
}

export const DEFAULT_STATE: ViewState = {
  page: "home",
  place: null,
  layers: [],
  lens: null,
  tab: "summary",
  at: null,
  site: null,
  opacity: {},
  mode: "stack",
  plan: null,
  view: null,
  short: [],
  scope: null,
  case: null,
};

/** What a map opened with no layer choice shows (UX review 2026-12-14 §1: "simplified
 *  protection gaps, explicit URL state preserved"): the gaps and the two kinds of designated
 *  areas. The seven-layer "Protection gaps" quick view stays one click away. */
export const MAP_DEFAULT_LAYERS = ["gaps", "wdpa-mpa", "wdpa-oecm"];

/** True when a query string chooses the map's layers itself (`layers`, even empty, a quick
 *  view or a game case); then the default never applies. */
export function choosesLayers(search: string): boolean {
  const p = new URLSearchParams(search);
  return p.has("layers") || p.has("lens") || p.has("case");
}

const PATH_BY_PAGE: Record<Page, string> = {
  home: "/",
  map: "/map",
  plan: "/plan",
  research: "/research",
  data: "/data",
  play: "/play",
  methods: "/methods",
};

const PAGE_BY_PATH: Record<string, Page> = {
  "/": "home",
  "/index.html": "home",
  "/map": "map",
  "/plan": "plan",
  "/research": "research",
  "/data": "data",
  "/play": "play",
  "/methods": "methods",
};

const LEGACY_PAGE_MAP: Record<string, Page> = {
  home: "home",
  map: "map",
  priorities: "plan",
  plan: "plan",
  agents: "research",
  research: "research",
  data: "data",
  play: "play",
};

export function pathForPage(page: Page): string {
  return PATH_BY_PAGE[page] ?? "/";
}

export function pageFromPath(pathname: string): Page | null {
  const clean = pathname.length > 1 ? pathname.replace(/\/+$/, "") : pathname;
  return PAGE_BY_PATH[clean] ?? null;
}

const list = (s: string | null) =>
  (s ?? "")
    .split(",")
    .map((x) => x.trim())
    .filter(Boolean);

export function parseState(search: string, pathname = "/"): ViewState {
  const p = new URLSearchParams(search);
  const pathPage = pageFromPath(pathname);
  const rawLegacyPage = p.get("page");
  const legacyPage = rawLegacyPage ? LEGACY_PAGE_MAP[rawLegacyPage] : undefined;
  let page: Page = pathPage ?? "home";
  if (rawLegacyPage && legacyPage) page = legacyPage;
  else if (
    page === "home" &&
    !rawLegacyPage &&
    (p.has("place") || p.has("layers") || p.has("lens") || p.has("at") || p.has("site"))
  ) {
    page = "map";
  }

  const tab = p.get("tab") as Tab | null;
  let at: ViewState["at"] = null;
  const atParts = list(p.get("at")).map(Number);
  if (atParts.length === 3 && atParts.every(Number.isFinite)) at = [atParts[0], atParts[1], atParts[2]];
  const opacity: Record<string, number> = {};
  for (const pair of list(p.get("opacity"))) {
    const [id, v] = pair.split(":");
    const n = Number(v);
    if (id && Number.isFinite(n)) opacity[id] = Math.max(10, Math.min(100, Math.round(n)));
  }

  let viewVal = p.get("view") || null;
  const briefParam = p.get("brief");
  if (briefParam && page === "research") viewVal = `brief:${briefParam}`;

  return {
    page,
    place: p.get("place") || null,
    layers: [...new Set(list(p.get("layers")))],
    lens: p.get("lens") || null,
    tab: tab && TABS.includes(tab) ? tab : "summary",
    at,
    site: p.get("site") || null,
    opacity,
    mode: p.get("mode") === "overlap" ? "overlap" : "stack",
    plan: page === "plan" ? p.get("plan") || null : null,
    view: viewVal,
    short: [...new Set(list(p.get("short")))].slice(0, MAX_SHORTLIST),
    scope: p.get("scope") || null,
    case: p.get("case") || null,
  };
}

/** Query string for a state; defaults are left out so links stay short. */
export function serializeState(s: ViewState): string {
  const p = new URLSearchParams();
  if (s.page === "research" && s.view?.startsWith("brief:")) {
    p.set("brief", s.view.slice(6));
  } else if (s.view && (s.page === "plan" || s.page === "research")) {
    p.set("view", s.view);
  }
  if (s.page === "plan" && s.plan) p.set("plan", s.plan);
  if (s.place && (s.page === "map" || s.page === "research" || s.page === "plan")) p.set("place", s.place);
  if (s.short.length && s.page !== "home" && s.page !== "data") {
    p.set("short", s.short.join(","));
    if (s.scope) p.set("scope", s.scope);
  }
  if (s.case && (s.page === "map" || s.page === "play")) p.set("case", s.case);
  if (s.page === "map") {
    // An empty stack is written as `layers=` so a deliberately empty map survives a shared
    // link, a reload and Back/Forward; a bare /map means "no choice yet" (MAP_DEFAULT_LAYERS).
    p.set("layers", s.layers.join(","));
    if (s.lens) p.set("lens", s.lens);
    if (s.tab !== "summary") p.set("tab", s.tab);
    if (s.mode !== "stack") p.set("mode", s.mode);
    const op = Object.entries(s.opacity).filter(([id]) => s.layers.includes(id));
    if (op.length) p.set("opacity", op.map(([id, v]) => `${id}:${Math.round(v)}`).join(","));
    if (s.site) p.set("site", s.site);
    if (s.at) p.set("at", `${s.at[0].toFixed(3)},${s.at[1].toFixed(3)},${s.at[2].toFixed(2)}`);
  }
  // The page language (PT-6), so a shared link opens in it; English, the default, adds nothing.
  if (lang() !== "en") p.set("lang", lang());
  // URLSearchParams escapes ":" and ","; keep them readable (both are safe in a query).
  const q = p.toString().replace(/%3A/gi, ":").replace(/%2C/gi, ",");
  return q ? `?${q}` : "";
}

/** Pages whose #fragment means something: /data#api (its tabs) and /methods#m-protected (a
 *  section, the deep link from a figure, PT-4.1). Elsewhere a hash is dropped. */
export const pageKeepsHash = (page: Page) => page === "data" || page === "methods";

/** Full relative URL (pathname + query) for a ViewState. */
export function serializeUrl(s: ViewState, hash = ""): string {
  const base = pathForPage(s.page);
  const q = serializeState(s);
  const h = pageKeepsHash(s.page) && hash ? hash : "";
  return `${base}${q}${h}`;
}

/** One-at-a-time rule for country-shade layers: turning one on removes the others. */
export function withLayer(layers: string[], id: string, exclusive: Set<string>): string[] {
  let next = layers.filter((l) => l !== id);
  if (exclusive.has(id)) next = next.filter((l) => !exclusive.has(l));
  return [id, ...next];
}

/** Move a layer one step up (-1) or down (+1) in the stack. */
export function moveLayer(layers: string[], id: string, dir: -1 | 1): string[] {
  const i = layers.indexOf(id);
  const j = i + dir;
  if (i < 0 || j < 0 || j >= layers.length) return layers;
  const next = [...layers];
  [next[i], next[j]] = [next[j], next[i]];
  return next;
}

// ---------------------------------------------------------------- site keys (?site=)

const KNOWN_SITE_DATASETS = new Set([
  "ebsa",
  "imma",
  "kba",
  "isra",
  "wdpa-mpa",
  "wdpa-oecm",
  "seamounts",
  "vents",
  "seamount",
  "vent",
]);

export function parseSiteParam(raw: string | null): { dataset: string; id: string; key: string } | null {
  if (!raw) return null;
  const idx = raw.indexOf(":");
  if (idx <= 0) return null;
  const prefix = raw.slice(0, idx);
  const rest = raw.slice(idx + 1);
  if (!rest || !KNOWN_SITE_DATASETS.has(prefix)) return null;
  const dataset = prefix === "seamount" ? "seamounts" : prefix === "vent" ? "vents" : prefix;
  return { dataset, id: rest, key: raw };
}

/** The ?site= key for a feature of a map layer: "<layer>:<id>".
 * Tiles carry feature ids with their source prefix: "ebsa:WC_13" (kept as is) but "wdpa:555637887"
 * for both MPAs and OECMs. "wdpa" is not a layer, so that key could not be looked up and
 * "Inspect site details" fell back to the place around the park (2026-12-13: the
 * Saguenay-St. Lawrence marine park opened the Canadian EEZ). Those become "wdpa-mpa:555637887". */
export function siteKey(dataset: string, id: string | undefined): string | null {
  if (!id) return null;
  const i = id.indexOf(":");
  if (i < 0) return `${dataset}:${id}`;
  if (id.slice(0, i) === "wdpa" && dataset.startsWith("wdpa-")) return `${dataset}:${id.slice(i + 1)}`;
  return id;
}

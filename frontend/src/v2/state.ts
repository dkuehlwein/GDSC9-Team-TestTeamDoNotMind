// Shared v2 state: the view (mirrored in the real URL + localStorage shortlist) and a tiny change bus.
import { byId } from "../dom";
import {
  choosesLayers,
  MAP_DEFAULT_LAYERS,
  MAX_SHORTLIST,
  pageKeepsHash,
  parseState,
  serializeUrl,
  type ViewState,
} from "./urlstate";

const SHORTLIST_KEY = "gdsc-shortlist";

function loadSavedShortlist(): { short: string[]; scope: string | null } {
  try {
    const raw = localStorage.getItem(SHORTLIST_KEY);
    if (!raw) return { short: [], scope: null };
    const parsed = JSON.parse(raw) as { short?: unknown; scope?: unknown };
    const short = Array.isArray(parsed.short)
      ? parsed.short.filter((x): x is string => typeof x === "string" && x.trim().length > 0).slice(0, MAX_SHORTLIST)
      : [];
    const scope = typeof parsed.scope === "string" && parsed.scope ? parsed.scope : null;
    return { short, scope };
  } catch {
    return { short: [], scope: null };
  }
}

function saveShortlist(short: string[], scope: string | null) {
  try {
    if (!short.length) localStorage.removeItem(SHORTLIST_KEY);
    else localStorage.setItem(SHORTLIST_KEY, JSON.stringify({ short, scope }));
  } catch {
    /* private mode */
  }
}

/** The map's default layers apply at most once per page load: the first time /map opens with no
 *  layer choice in its URL. After that the stack is the user's, even when they empty it. */
let mapDefaultDone = false;

function withMapDefault(s: ViewState): ViewState {
  if (mapDefaultDone || s.page !== "map") return s;
  mapDefaultDone = true;
  if (s.layers.length || s.lens || s.case) return s;
  return { ...s, layers: [...MAP_DEFAULT_LAYERS] };
}

function initView(): ViewState {
  let s = parseState(location.search, location.pathname);
  if (choosesLayers(location.search)) mapDefaultDone = true;
  s = withMapDefault(s);
  const hasUrlShort = new URLSearchParams(location.search).has("short");
  if (hasUrlShort) {
    saveShortlist(s.short, s.scope);
  } else {
    const saved = loadSavedShortlist();
    if (saved.short.length) {
      s.short = saved.short;
      if (!s.scope) s.scope = saved.scope;
    }
  }
  return s;
}

export const view: ViewState = initView();

/** "app" = an in-app update(); "history" = Back/Forward re-read the URL (see moveCamera's rule). */
export type ChangeOrigin = "app" | "history";
type Listener = (changed: Set<keyof ViewState>, origin: ChangeOrigin) => void;
const listeners: Listener[] = [];
export const onChange = (fn: Listener) => listeners.push(fn);

/** Update the view; history push for page/place changes (Back works), replace otherwise. */
export function update(patch: Partial<ViewState>, opts: { push?: boolean; silent?: boolean; hash?: string } = {}) {
  if (patch.page === "map" && !mapDefaultDone) {
    // First visit to the map in this page load (e.g. Home's "Explore Map"): a patch that sets
    // layers, a quick view or a case is a choice; otherwise the default view applies.
    if ("layers" in patch || patch.lens || patch.case) mapDefaultDone = true;
    else patch = { ...patch, layers: withMapDefault({ ...view, ...patch }).layers };
  }
  const changed = new Set<keyof ViewState>();
  for (const [k, v] of Object.entries(patch) as [keyof ViewState, unknown][]) {
    if (JSON.stringify(view[k]) !== JSON.stringify(v)) {
      (view as unknown as Record<string, unknown>)[k] = v;
      changed.add(k);
    }
  }
  if (!changed.size && !opts.hash) return;
  if (changed.has("short") || changed.has("scope")) {
    saveShortlist(view.short, view.scope);
  }
  writeUrl(opts.push ?? (changed.has("page") || changed.has("place")), opts.hash);
  if (!opts.silent && changed.size) for (const fn of listeners) fn(changed, "app");
}

/** The current #fragment if this page keeps one (/data tabs, /methods sections), else "". */
export const currentHash = () => (pageKeepsHash(view.page) ? location.hash : "");

export function writeUrl(push = false, hash?: string) {
  const targetHash = hash ?? currentHash();
  const url = serializeUrl(view, targetHash);
  if (url === `${location.pathname}${location.search}${location.hash}`) return;
  if (push) history.pushState(null, "", url);
  else history.replaceState(null, "", url);
}

/** Back/forward: take the whole state from the URL again (keeping localStorage shortlist if URL omits ?short=). */
export function reloadFromUrl() {
  const next = parseState(location.search, location.pathname);
  if (!new URLSearchParams(location.search).has("short")) {
    const saved = loadSavedShortlist();
    next.short = saved.short;
    next.scope = next.scope ?? saved.scope;
  }
  const changed = new Set<keyof ViewState>();
  for (const k of Object.keys(next) as (keyof ViewState)[]) {
    if (JSON.stringify(view[k]) !== JSON.stringify(next[k])) {
      (view as unknown as Record<string, unknown>)[k] = next[k];
      changed.add(k);
    }
  }
  if (changed.size) for (const fn of listeners) fn(changed, "history");
}

let toastTimer: ReturnType<typeof setTimeout> | undefined;
let toastSeq = 0;
export function toast(message: string, ms = 3200) {
  const el = byId("toast");
  clearTimeout(toastTimer);
  el.textContent = "";
  el.classList.remove("show");
  const token = ++toastSeq;
  // A short delay (not rAF, which a hidden tab can hold back) so screen readers announce it again.
  setTimeout(() => {
    if (token !== toastSeq) return;
    el.textContent = message;
    el.classList.add("show");
  }, 30);
  toastTimer = setTimeout(() => {
    if (token !== toastSeq) return;
    el.classList.remove("show");
    el.textContent = "";
  }, ms);
}

export async function copyText(text: string, done = "Copied") {
  try {
    await navigator.clipboard.writeText(text);
    toast(done);
  } catch {
    // Clipboard blocked (http, permissions): show the text so it can be copied by hand.
    window.prompt("Copy this:", text);
  }
}

/** The release ids seen in API responses (shown in footers; mock ids start with "mock-"). */
export const releases: { release?: string; v2_release?: string | null } = {};
export function noteRelease(r: { release?: string; v2_release?: string | null } | null | undefined) {
  if (!r) return;
  if (r.release) releases.release = r.release;
  if (r.v2_release !== undefined) releases.v2_release = r.v2_release;
  document.dispatchEvent(new CustomEvent("v2release"));
}

/** Single human-readable release label ("Data release 2026-12-13.1") for footers and the
 * dataset table; internal v1/v2 sub-release IDs remain in the API JSON for reproducibility. */
export function releaseLine(r: { release?: string | null; v2_release?: string | null }): string | null {
  if (r.release) return `Data release ${r.release}`;
  if (r.v2_release) return `Data release ${r.v2_release.replace(/^(mock-)?v2-/, "$1")}`;
  return null;
}

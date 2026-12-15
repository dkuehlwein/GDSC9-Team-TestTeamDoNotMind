// Selecting places: details fetch, highlight, camera fit, indicators and the compare figures.
import * as api from "./api";
import { byId, clear } from "./dom";
import { unionBBox, type Highlight } from "./mapview";
import type { BBox, IndicatorResult, PlaceDetail, PlaceSummary, ScopeInfo } from "./types";
import { loadGaps } from "./gaps";
import { loadModeOverlap } from "./layer-panel";
import { setDetailsOpen } from "./panels";
import { clearSite } from "./sites";
import { announce, mv, placeCache, state } from "./state";
import { renderCompare, renderSelection } from "./stats";
import { toast } from "./toast";
import { setCameraKept, writeUrl } from "./url";
import { statsLayerIds } from "./views";

/** A visible (not sr-only) message for a bad deep link such as ?place=country:NOPE. */
function showDeepLinkError(missing: string[], landName?: string) {
  const el = byId("deep-link-error");
  // A click on a landlocked country (or one with no EEZ in the data) has no sea area to analyse.
  el.textContent = landName
    ? `${landName} has no sea area in this tool (it is landlocked or has no EEZ in the data). Click the sea, or search for a coastal country or an ocean region.`
    : `Could not find ${missing.length > 1 ? "these places" : "that place"}: ${missing.join(", ")}. Check the link or search for a country or region.`;
  el.hidden = false;
}
function hideDeepLinkError() {
  const el = document.getElementById("deep-link-error");
  if (el) {
    el.hidden = true;
    el.textContent = "";
  }
}

// ---------------------------------------------------------------- selection

async function placeDetail(id: string, summary?: PlaceSummary): Promise<PlaceDetail | null> {
  const cached = placeCache.get(id);
  if (cached && (cached.parent_ids || cached.unit_ids !== undefined)) return cached;
  if (summary) placeCache.set(id, { ...summary });
  try {
    const d = await api.getPlace(id);
    placeCache.set(id, d);
    return d;
  } catch (e) {
    if (summary) return placeCache.get(id) ?? null;
    if ((e as api.ApiError).status === 404) return null;
    return placeCache.get(id) ?? null;
  }
}

export function addPlace(p: PlaceSummary) {
  if (state.places.includes(p.place_id)) return;
  selectPlaces([...state.places, p.place_id], { summary: p, group: state.groupName });
}

export function removePlace(id: string) {
  const rest = state.places.filter((p) => p !== id);
  selectPlaces(rest, { group: rest.length > 1 ? state.groupName : null });
}

/** Recompute the stats of the current selection in place (gap types or territories changed). */
export function refreshStats() {
  if (state.places.length) void selectPlaces(state.places, { fit: false, keepClicked: !!state.clickedEez });
}

let indicatorAbort: AbortController | null = null;
let selectSeq = 0;
/** opts.group: a name for the selection as one custom region (chat move_map `name`,
 *  ?group=). Omitted: kept while the same places stay selected, else cleared. */
export async function selectPlaces(
  ids: string[],
  opts: {
    summary?: PlaceSummary;
    fit?: boolean;
    keepClicked?: boolean;
    group?: string | null;
    landName?: string;
    /** false: no outline or map label (the evaluator layout's preselected world ocean). */
    outline?: boolean;
  } = {},
) {
  const seq = ++selectSeq;
  ids = [...new Set(ids)];
  const samePlaces = ids.length === state.places.length && ids.every((id) => state.places.includes(id));
  state.groupName = !ids.length
    ? null
    : opts.group !== undefined
      ? opts.group || null
      : samePlaces
        ? state.groupName
        : null;
  if (!opts.keepClicked) state.clickedEez = null;
  if (opts.fit !== false) setCameraKept(false); // the pick sets the camera
  state.places = ids;
  writeUrl();
  document.dispatchEvent(new CustomEvent("placeschange"));
  if (state.layerMode === "overlap") void loadModeOverlap();
  if (ids.length && !byId("site-details").hidden) clearSite();
  setDetailsOpen(ids.length > 0);
  renderSelection(true);
  // The stats request starts with the place lookups, not after the camera move (eval 2026-12-06:
  // the Arctic's stats were still "Calculating…" when the grader clicked CSV).
  indicatorAbort?.abort();
  const ctrl = (indicatorAbort = new AbortController());
  const early = ids.length ? api.getIndicators(ids, ctrl.signal, statsLayerIds(), state.includeTerritories) : null;
  early?.catch(() => undefined); // awaited below; a lookup failure must not log an unhandled rejection
  const details = await Promise.all(
    ids.map((id) => placeDetail(id, opts.summary?.place_id === id ? opts.summary : undefined)),
  );
  if (seq !== selectSeq) return;
  const missing = ids.filter((_, i) => !details[i]);
  if (missing.length) {
    state.places = ids.filter((id) => !missing.includes(id));
    writeUrl();
    document.dispatchEvent(new CustomEvent("placeschange"));
    const landName = opts.landName && missing.length === 1 ? opts.landName : undefined;
    announce("search-status", landName ? `${landName}: no sea area` : `Not found: ${missing.join(", ")}`);
    showDeepLinkError(missing, landName); // a visible message, not only for screen readers
  } else {
    hideDeepLinkError();
  }
  const found = details.filter((d): d is PlaceDetail => !!d);
  mv.setHighlight(highlightFor(opts.outline === false ? [] : found));
  const bbox = await cameraBBox(found);
  if (seq !== selectSeq) return;
  if (opts.fit !== false) {
    if (bbox) mv.fitTo(bbox);
    else if (!found.length && !opts.landName) mv.showWorld(); // a land click keeps the view
  }
  // A visible confirmation for a new pick (not on page load or a stats refresh).
  if (document.body.dataset.ready && !samePlaces && found.length)
    toast(
      state.groupName
        ? `Selected ${state.groupName}`
        : found.length === 1
          ? `Selected ${found[0].name}`
          : `${found.length} places selected`,
    );
  // Anchor the label to label_point (largest polygon) when the backend provides it.
  const labelPoint = found.length === 1 && Array.isArray(found[0].label_point) ? found[0].label_point : null;
  mv.showLabel(
    opts.outline === false
      ? null
      : (state.groupName ??
          (found.length === 1 ? found[0].name : found.length > 1 ? `${found.length} places selected` : null)),
    bbox,
    state.groupName ? null : labelPoint,
  );
  renderSelection(true);
  if (!found.length) return renderSelection(false);
  try {
    const res =
      early && state.places.length === ids.length
        ? await early
        : await api.getIndicators(state.places, ctrl.signal, statsLayerIds(), state.includeTerritories);
    if (seq !== selectSeq) return;
    lastScope = res.scope ?? null;
    renderSelection(false, res.indicators, res.release);
    void loadGaps();
    void loadCompare(seq);
  } catch (e) {
    if ((e as Error).name === "AbortError" || seq !== selectSeq) return;
    renderSelection(false, undefined, undefined, (e as Error).message);
  }
}
export let lastScope: ScopeInfo | null = null;

/** Per-place indicators for the Compare table (only when several places are selected). */
async function loadCompare(seq: number) {
  clear(byId("compare-block"));
  compareIndicators.clear();
  if (state.places.length < 2) return;
  const ids = [...state.places];
  await Promise.all(
    ids.map(async (id) => {
      try {
        const r = await api.getIndicators([id], undefined, statsLayerIds(), state.includeTerritories);
        compareIndicators.set(id, r.indicators);
      } catch {
        /* skip a place that fails */
      }
    }),
  );
  if (seq !== selectSeq) return;
  renderCompare(compareIndicators);
}

/** What the camera frames: the EEZ the user clicked, else each place's home waters (a country's
 *  overseas territories stay in the stats but would zoom Denmark out to Greenland and
 *  Germany + Netherlands out to the Caribbean). */
async function cameraBBox(found: PlaceDetail[]): Promise<BBox | null> {
  const clicked = state.clickedEez;
  if (clicked && found.length === 1) {
    const eez = await placeDetail(clicked.place_id);
    if (eez?.bbox) return eez.bbox;
  }
  return unionBBox(found.map((d) => d.home_bbox ?? d.bbox).filter((b): b is BBox => !!b));
}

function highlightFor(places: PlaceDetail[]): Highlight {
  const hl: Highlight = { countryIso3: [], eezIds: [], unitIds: [], seaNames: [] };
  for (const p of places) {
    if (p.kind === "country") hl.countryIso3.push(p.iso3 ?? p.place_id.slice("country:".length));
    else if (p.kind === "eez") hl.eezIds.push(p.place_id);
    else if (Array.isArray(p.unit_ids)) hl.unitIds.push(...p.unit_ids);
    else if (p.kind === "iho") hl.seaNames.push(p.name);
  }
  return hl;
}

const compareIndicators = new Map<string, IndicatorResult[]>();

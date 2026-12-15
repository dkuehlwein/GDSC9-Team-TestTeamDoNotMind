// App state shared by every panel: the state object, URL params, the map view and small dataset helpers.
import { byId } from "./dom";
import { arrivalText, km2, listAnd } from "./format";
import { categoryOf, shortName, type LayerMode, type ViewId } from "./layers";
import { MapView, type FeatureHit } from "./mapview";
import type { BBox, Dataset, DatasetCategory, HelpInfo, PlaceDetail } from "./types";

// ---------------------------------------------------------------- state

export type Cat = "protected" | "important" | "pressure";
export const CATS: Cat[] = ["protected", "important", "pressure"];

interface Upload {
  id: string;
  name: string;
  count: number;
  bbox: BBox | null;
}

export const state = {
  places: [] as string[],
  layers: new Set<string>(),
  view: "gaps" as ViewId | null, // the analysis view on the map (one at a time); null = off
  gapTypes: null as Set<string> | null, // important datasets in the gap views; null = all
  layerMode: "stack" as LayerMode, // layers stacked (default) or only their overlap (?layermode=overlap)
  datasets: [] as Dataset[],
  tilesReady: new Map<string, boolean>(), // dataset_id -> tiles loaded
  uploads: [] as Upload[],
  multi: false,
  includeTerritories: true, // overseas territories in scope (URL terr=0/1)
  includeDisputed: false, // disputed waters counted for every claimant (URL disp=1)
  clickedEez: null as { place_id: string; name: string } | null,
  clickedSite: null as { dataset: string; id: string; name: string } | null,
  sitesInView: [] as FeatureHit[],
  panel: "place" as Panel,
  openSources: new Set<string>(), // expanded rows in Data sources (?source=)
  caveatTexts: {} as Record<string, string>, // from GET /api/caveats
  help: null as HelpInfo | null, // limits/definitions from /api/help
  groupName: null as string | null, // the user's name for the selected places (?group=)
};
export type Panel = "results" | "place" | "analysis" | "data";
const PANELS: Panel[] = ["results", "place", "analysis", "data"];
/** Old links: ?panel=explore was the Place tab; ?panel=layers was the Layers tab, whose map layers
 *  are on the Place tab since 2026-12-07 (its analysis views are on the Analysis tab). */
export const panelFrom = (v: string | null): Panel | null =>
  v === "explore" || v === "layers" ? "place" : PANELS.includes(v as Panel) ? (v as Panel) : null;
export const placeCache = new Map<string, PlaceDetail>();

export const params = new URLSearchParams(location.search);
export const listParam = (k: string) =>
  (params.get(k) ?? "")
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);

export const mv = new MapView(byId("map"));
(window as unknown as { __gap: unknown }).__gap = { map: mv.map, state, mapView: mv };

// ---------------------------------------------------------------- helpers

export const datasetById = (id: string) => state.datasets.find((d) => d.dataset_id === id);
export const available = (d: Dataset) => d.status === "available";
// Reference datasets (EEZ boundaries) are drawn as the base map, not as a toggleable layer.
/** Datasets not released yet, soonest first. */
export const upcomingDatasets = () =>
  state.datasets
    .filter((d) => !available(d))
    .sort((a, b) => (a.release_date ?? "").localeCompare(b.release_date ?? ""));
/** "ISRA 5 Dec" (or "ISRA was due 28 Nov" once the date has passed) for the upcoming lists. */
export const upcomingLabel = (d: Dataset) => `${shortName(d)} ${arrivalText(d.release_date, { short: true })}`;

/** The important-area datasets of this release, from GET /api/datasets (not a hardcoded list):
 *  "EBSA, IMMA and KBA (marine part only); ISRA when released (5 Dec 2026)". */
export function importantAreasText(): string | null {
  const imp = state.datasets.filter((d) => catOf(d) === "important");
  if (!imp.length) return null;
  const now = imp.filter(available).map((d) => (d.dataset_id === "kba" ? "KBA (marine part only)" : shortName(d)));
  const later = imp.filter((d) => !available(d)).map((d) => `${shortName(d)} (${arrivalText(d.release_date)})`);
  const head = now.length ? listAnd(now) : "none yet";
  return later.length ? `${head}; later ${listAnd(later)}` : head;
}
export const isLayer = (d: Dataset) => available(d) && (d.category as string) !== "reference";
export const catOf = (d: Dataset): DatasetCategory => categoryOf(d);

export function announce(id: string, msg: string) {
  byId(id).textContent = msg;
}

export function datasetLabel(id: string): string {
  const d = datasetById(id) ?? state.datasets.find((x) => id.startsWith(x.dataset_id));
  return d ? shortName(d) : id;
}

export const openInfo = new Set<string>(); // layer rows whose description is shown

/** Re-render while keeping keyboard focus on the same control (ids are stable). */
export function keepFocus(fn: () => void) {
  const id = (document.activeElement as HTMLElement | null)?.id;
  fn();
  if (id) document.getElementById(id)?.focus({ preventScroll: true });
}

export const pctLabel = (share: number) => `${Math.round(share * 100)}%`;

// Millions only where it reads well; small areas keep their km² (never "0.1 M km²").
export const M_KM2 = (v: number) => (v >= 1_000_000 ? `${(v / 1_000_000).toFixed(1)} M km²` : km2(v));

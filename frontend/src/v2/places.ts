// Places: search box (GET /api/places), selection (highlight + camera) and map clicks that pick
// the EEZ, the high-seas area or the country under the pointer.
import * as api from "../api";
import { byId, clear } from "../dom";
import { kindLabel } from "../format";
import { unionBBox, type Highlight } from "../mapview";
import type { BBox, MpatlasLevel, PlaceDetail, PlaceSummary, SiteDetail } from "../types";
import type { V2Map } from "./map";
import { parseSiteParam } from "./urlstate";

export { parseSiteParam };
import { toast, update, view } from "./state";
import { h } from "./ui";

export const placeCache = new Map<string, PlaceDetail>();
export const siteDetailCache = new Map<string, SiteDetail>();
export const sitePreviewCache = new Map<string, SitePreview>();
let map: V2Map;

export const DRAWN_ID = "drawn";

export interface SitePreview {
  key: string;
  dataset: string;
  id: string;
  name: string;
  kind?: string | null;
  area_km2?: number | null;
  protected_share?: number | null;
  is_gap?: boolean | null;
  highly_protected_share?: number | null;
  mpatlas_level?: MpatlasLevel | string | null;
  fishing_intensity?: number | null;
  fishing_hours?: number | null;
  in_mining_claim?: boolean | null;
  mining_types?: string[] | null;
  depth_m?: number | null;
  peak_depth_m?: number | null;
  active?: boolean | null;
  bbox?: BBox | null;
  places?: { id: string; name: string }[];
  governanceNote?: string | null;
}

// Every site kind GET /api/sites/{dataset}/{id} resolves (seamounts and vents since 2026-12-13),
// so a ?site= link opens the same site after a reload as after a map click.
const API_SITE_DATASETS = new Set(["ebsa", "imma", "kba", "isra", "wdpa-mpa", "wdpa-oecm", "seamounts", "vents"]);
const HIGHLIGHTABLE_DATASETS = new Set(["ebsa", "imma", "kba", "isra", "wdpa-mpa", "wdpa-oecm"]);

export async function fetchSiteDetail(raw: string): Promise<SiteDetail | null> {
  const cached = siteDetailCache.get(raw);
  if (cached) return cached;
  const parsed = parseSiteParam(raw);
  if (!parsed || !API_SITE_DATASETS.has(parsed.dataset)) return null;
  try {
    const d = await api.getSite(parsed.dataset, parsed.id);
    siteDetailCache.set(raw, d);
    return d;
  } catch {
    return null;
  }
}

export const PLAIN_KIND: Record<string, string> = {
  country: "Country (incl. overseas waters)",
  eez: "National waters (EEZ)",
  highseas: "International waters (high seas)",
  iho: "Named sea",
  region: "World region",
  subregion: "Sub-region",
  territory: "Territory",
  world: "Whole ocean",
  bioregion: "Ocean ecosystem",
  drawn: "Your drawn area",
};
export const plainKind = (k: string) => PLAIN_KIND[k] ?? kindLabel(k);

export async function placeDetail(id: string): Promise<PlaceDetail | null> {
  const c = placeCache.get(id);
  if (c && (c.parent_ids || c.unit_ids !== undefined || c.area_km2 !== undefined)) return c;
  try {
    const d = await api.getPlace(id);
    placeCache.set(id, d);
    return d;
  } catch {
    return c ?? null;
  }
}

function highlightFor(p: PlaceDetail | null): Highlight {
  const hl: Highlight = { countryIso3: [], eezIds: [], unitIds: [], seaNames: [] };
  if (!p || p.kind === "world") return hl;
  if (p.kind === "country") hl.countryIso3.push(p.iso3 ?? p.place_id.slice(8));
  else if (p.kind === "eez") hl.eezIds.push(p.place_id);
  else if (Array.isArray(p.unit_ids)) hl.unitIds.push(...p.unit_ids);
  else if (p.kind === "iho") hl.seaNames.push(p.name);
  return hl;
}

// ---------------------------------------------------------------- camera
//
// One rule decides where the map points (docs/wiki/v2-app.md, "Where the map points"):
//
//   1. The newest request wins. Every request takes a ticket; a request that is still waiting
//      for a place or site lookup gives up when a newer request (or a drag, wheel, pinch or zoom
//      button press by the user) has come in since. A slow lookup can never move the camera
//      after something newer has.
//   2. In-app moves (selecting a place, a case study, a brief, /plan, the game, the chat) frame
//      an explicit box if they give one, else the site, else the place, else the whole ocean.
//      They never read `at`.
//   3. `at` in the URL is the exact camera of a shared link or of a history entry. It is read
//      only on a full page load and on Back/Forward, and then it wins over place and site.
//   4. `at` is written only while no request is waiting, so a start view or a half-finished
//      move never lands in the URL.

/** What a camera request asks for: the URL's exact camera, a box, the whole ocean, or "the
 * view" (site > place > whole ocean, looked up from the current state). */
export type CameraRequest = { at: [number, number, number] } | { box: BBox } | "world" | "view";

let ticket = 0;
let waiting = 0;

/** True while a camera request is still looking up its place or site. */
export const cameraBusy = () => waiting > 0;

// Coming from another page, the map is shown again and the area details panel below it fills in
// over the next few hundred ms, so the map's height changes after the camera has moved. Until
// the user moves the map, re-frame the same box after each size change (null = whole ocean).
// A frame asked for while the map is hidden waits until the map has a size again.
let framing: { box: BBox | null; until: number } | null = null;
const FRAME_MS = 1500;

function frame(box: BBox | null) {
  const el = map.mv.map.getContainer();
  framing = { box, until: el.clientHeight ? performance.now() + FRAME_MS : Infinity };
  if (!el.clientHeight) return; // hidden: the ResizeObserver frames it once the map is shown
  map.mv.map.resize();
  if (box) map.mv.fitTo(box);
  else map.mv.showWorld();
}

/** The user took the camera (drag, wheel, pinch, zoom buttons): drop any pending request. */
export function cancelCamera() {
  ticket++;
  framing = null;
}

function watchFraming() {
  const el = map.mv.map.getContainer();
  new ResizeObserver(() => {
    if (!framing || !el.clientHeight) return;
    if (framing.until === Infinity) framing.until = performance.now() + FRAME_MS;
    if (performance.now() > framing.until) return;
    map.mv.map.resize();
    if (framing.box) map.mv.fitTo(framing.box);
    else map.mv.showWorld();
  }).observe(el);
  map.mv.map.on("movestart", (e: { originalEvent?: unknown }) => {
    if (e.originalEvent) cancelCamera(); // a gesture by the user, not our own camera move
  });
}

/** The box to frame for the current view: site, else place, else null (whole ocean).
 * undefined = leave the camera alone (a drawn area, or an unknown place or site). */
async function viewBox(): Promise<BBox | null | undefined> {
  const { place, site } = view;
  if (place === DRAWN_ID) return undefined;
  if (site) {
    const d = await fetchSiteDetail(site);
    const b = d?.bbox ?? sitePreviewCache.get(site)?.bbox ?? null;
    if (b) return b;
  }
  if (!place) return site ? undefined : null;
  const p = await placeDetail(place);
  if (!p) return undefined;
  return p.kind === "world" ? null : (p.home_bbox ?? p.bbox ?? undefined);
}

/** Point the map (see the rule above). Resolves when the camera has been told where to go. */
export async function moveCamera(req: CameraRequest): Promise<void> {
  const mine = ++ticket;
  framing = null;
  waiting++;
  try {
    await map.ready;
    if (mine !== ticket) return;
    if (req === "world") return frame(null);
    if (typeof req === "object" && "at" in req) {
      map.mv.map.resize();
      map.mv.map.jumpTo({ center: [req.at[0], req.at[1]], zoom: req.at[2] });
      return;
    }
    if (typeof req === "object") return frame(req.box);
    const box = await viewBox();
    if (mine !== ticket || box === undefined) return;
    frame(box);
  } finally {
    waiting--;
  }
}

/** Highlight and label the place in the URL (no camera move; see moveCamera). */
export async function showPlaceOnMap() {
  await map.ready;
  const id = view.place;
  if (!id || id === DRAWN_ID) {
    map.mv.setHighlight(highlightFor(null));
    map.mv.showLabel(null, null);
    return;
  }
  const p = await placeDetail(id);
  if (view.place !== id) return;
  map.mv.setHighlight(highlightFor(p));
  if (!p) return;
  map.mv.showLabel(
    p.kind === "world" ? null : p.name,
    p.home_bbox ?? p.bbox ?? null,
    Array.isArray(p.label_point) ? p.label_point : null,
  );
}

/** Highlight the selected site in the URL (?site=; no camera move; see moveCamera). */
export async function showSiteOnMap() {
  await map.ready;
  const raw = view.site;
  const parsed = parseSiteParam(raw);
  if (!raw || !parsed || view.place === DRAWN_ID) {
    map.mv.setSiteHighlight(null);
    return;
  }
  const detail = await fetchSiteDetail(raw);
  if (view.site !== raw) return;
  map.mv.setSiteHighlight(
    HIGHLIGHTABLE_DATASETS.has(parsed.dataset)
      ? { dataset: detail?.dataset || parsed.dataset, id: detail?.id || parsed.id }
      : null,
  );
}

export function selectPlace(id: string | null, opts: { summary?: PlaceSummary; quiet?: boolean } = {}) {
  if (opts.summary)
    placeCache.set(opts.summary.place_id, { ...opts.summary, ...placeCache.get(opts.summary.place_id) });
  update({ place: id, site: null, at: null });
  if (!opts.quiet && id && id !== DRAWN_ID) toast(`Selected ${placeCache.get(id)?.name ?? id}`);
}

// ---------------------------------------------------------------- search box

export function setupPlaceSearch(m: V2Map) {
  map = m;
  watchFraming();
  const input = byId<HTMLInputElement>("place-input");
  const list = byId<HTMLUListElement>("place-results");
  let seq = 0;
  let items: PlaceSummary[] = [];
  let active = -1;
  const close = () => {
    list.hidden = true;
    input.setAttribute("aria-expanded", "false");
    active = -1;
  };
  const choose = (p: PlaceSummary) => {
    input.value = "";
    close();
    selectPlace(p.place_id, { summary: p });
  };
  const render = () => {
    clear(list);
    items.forEach((p, i) => {
      const li = h(
        "li",
        {
          role: "option",
          id: `place-opt-${i}`,
          class: `place-opt ${i === active ? "is-active" : ""}`,
          "aria-selected": String(i === active),
          onmousedown: (e: Event) => {
            e.preventDefault();
            choose(p);
          },
        },
        h("span", { class: "opt-name" }, p.name),
        h("span", { class: "opt-kind" }, plainKind(p.kind)),
      );
      list.append(li);
    });
    if (active >= 0) input.setAttribute("aria-activedescendant", `place-opt-${active}`);
    else input.removeAttribute("aria-activedescendant");
    list.hidden = !items.length;
    input.setAttribute("aria-expanded", String(!list.hidden));
  };
  let timer: ReturnType<typeof setTimeout> | undefined;
  input.addEventListener("input", () => {
    clearTimeout(timer);
    const q = input.value.trim();
    if (q.length < 2) {
      items = [];
      return render();
    }
    timer = setTimeout(async () => {
      const my = ++seq;
      try {
        const res = await api.searchPlacesFull(q, { limit: 8 });
        if (my !== seq) return;
        items = res.places.length ? res.places : res.didYouMean;
        active = items.length ? 0 : -1;
        render();
      } catch {
        items = [];
        render();
      }
    }, 160);
  });
  input.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown" && items.length) {
      active = (active + 1) % items.length;
      render();
      e.preventDefault();
    } else if (e.key === "ArrowUp" && items.length) {
      active = (active - 1 + items.length) % items.length;
      render();
      e.preventDefault();
    } else if (e.key === "Enter" && items[active]) {
      if (e.isComposing || e.keyCode === 229) return;
      choose(items[active]);
      e.preventDefault();
    } else if (e.key === "Escape") close();
  });
  input.addEventListener("blur", () => setTimeout(close, 120));
}

// ---------------------------------------------------------------- map clicks

const slug = (s: string) =>
  s
    .toLowerCase()
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "");

/** The place under a map point: land -> country, EEZ -> that EEZ, open ocean -> high seas. */
export async function placeAt(point: [number, number]): Promise<{ id: string; name: string } | null> {
  const base = map.mv.baseFeatureAt(point);
  if (base.land?.iso3) return { id: `country:${base.land.iso3}`, name: String(base.land.name ?? base.land.iso3) };
  if (base.eez?.place_id) {
    const id = String(base.eez.place_id);
    if (!placeCache.has(id))
      placeCache.set(id, { place_id: id, kind: "eez", name: String(base.eez.name ?? id), iso3: null, bbox: null });
    return { id, name: String(base.eez.name ?? id) };
  }
  const sea = base.unit?.iho_sea ? String(base.unit.iho_sea) : null;
  const highSeas = base.unit?.is_high_seas === true || base.unit?.is_high_seas === "true";
  if (base.unit && !highSeas) return null;
  if (sea) {
    const guess = `highseas:${slug(sea)}`;
    const d = await placeDetail(guess);
    if (d) return { id: d.place_id, name: d.name };
    const r = await api.searchPlaces(sea, { kind: "highseas", limit: 3 }).catch(() => []);
    if (r[0]) {
      placeCache.set(r[0].place_id, { ...r[0] });
      return { id: r[0].place_id, name: r[0].name };
    }
  }
  // Open ocean outside every EEZ: the high seas as a whole.
  const all = await placeDetail("highseas:all");
  return all ? { id: all.place_id, name: all.name } : null;
}

export { unionBBox };

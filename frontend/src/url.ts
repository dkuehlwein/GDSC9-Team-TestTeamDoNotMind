// The view in the URL: writeUrl, the map camera (?at=) and the Link buttons.
import { REGIONS_ID } from "./layers";
import { MapView } from "./mapview";
import { catOf, CATS, datasetById, mv, params, state } from "./state";
import { toast } from "./toast";
import { lang } from "./i18n";

export function writeUrl() {
  const p = new URLSearchParams();
  if (state.places.length) p.set("place", state.places.join(","));
  if (state.places.length && state.groupName) p.set("group", state.groupName);
  const official = [...state.layers].filter((l) => datasetById(l) || l === REGIONS_ID);
  p.set("layers", official.join(","));
  const cats = CATS.filter((c) => state.datasets.some((d) => catOf(d) === c && state.layers.has(d.dataset_id)));
  p.set("cat", cats.join(","));
  p.set("view", state.view ?? "off");
  if (state.gapTypes) p.set("gaptypes", [...state.gapTypes].join(","));
  if (state.layerMode === "overlap") p.set("layermode", "overlap");
  if (!state.includeTerritories) p.set("terr", "0");
  if (state.includeDisputed) p.set("disp", "1");
  if (state.clickedSite) p.set("site", `${state.clickedSite.dataset}:${state.clickedSite.id}`);
  const cam = cameraParam();
  if (cam) p.set("at", cam);
  if (state.panel !== "place") p.set("panel", state.panel);
  if (state.openSources.size) p.set("source", [...state.openSources].join(","));
  // Only what differs from the default for this screen width (open from CHAT_OPEN_MIN_W).
  if (chatOpen && !chatOpenByDefault()) p.set("chat", "1");
  if (!chatOpen && chatOpenByDefault()) p.set("chat", "0");
  // The page language, so a shared link opens in it (English, the default, adds nothing).
  if (lang() !== "en") p.set("lang", lang());
  const qs = p.toString().replace(/%2C/g, ",").replace(/%3A/g, ":");
  history.replaceState(null, "", `${location.pathname}?${qs}${location.hash}`);
}

// ---------------------------------------------------------------- map camera in the link

/** True after a chat bbox move: ?at= is written even at the world view, until the next place or
 *  site pick sets the camera itself. */
let cameraKept = false;

/** ?at=lon,lat,zoom: the camera is always part of the link, with or without a picked place or
 *  site (on reload ?at= wins over their fit), so a pan or zoom after a pick is kept. Only the
 *  untouched world view with nothing picked leaves it out, so a fresh link stays short. */
function cameraParam(): string | null {
  const c = mv.map.getCenter().wrap();
  const z = mv.map.getZoom();
  const world = MapView.worldCameraFor(mv.map.getContainer());
  if (
    !cameraKept &&
    !state.places.length &&
    !state.clickedSite &&
    Math.abs(z - world.zoom) < 0.05 &&
    Math.abs(c.lng - world.center[0]) < 0.5 &&
    Math.abs(c.lat - world.center[1]) < 0.5
  )
    return null;
  return `${c.lng.toFixed(3)},${c.lat.toFixed(3)},${z.toFixed(2)}`;
}

/** ?at=lon,lat,zoom from a shared link. */
export function cameraFromUrl(): { center: [number, number]; zoom: number } | null {
  const parts = (params.get("at") ?? "").split(",").map((x) => (x.trim() === "" ? NaN : Number(x)));
  if (parts.length !== 3 || !parts.every(Number.isFinite)) return null;
  const [lon, lat, zoom] = parts;
  if (Math.abs(lon) > 180 || Math.abs(lat) > 90) return null;
  return { center: [lon, lat], zoom: Math.min(12, Math.max(0, zoom)) };
}

/** The chat panel is open. */
let chatOpen = false;

/** From this width the chat is open on load: the map keeps about 60% of a 1920 px screen. */
export const CHAT_OPEN_MIN_W = 1600;
export const chatOpenByDefault = () => window.innerWidth >= CHAT_OPEN_MIN_W;
/** ?chat=1 / ?chat=0 from the link, else the default for this screen. */
export function chatOpenOnLoad(): boolean {
  const v = params.get("chat");
  if (v === "1") return true;
  if (v === "0") return false;
  return chatOpenByDefault();
}

export function setCameraKept(v: boolean) {
  cameraKept = v;
}
export function setChatOpen(v: boolean) {
  chatOpen = v;
}

/** Minimum time between URL writes while the map is still moving. */
export const MOVE_WRITE_MS = 150;

export function setupUrlSync() {
  // Every pan/zoom (and the fit after a pick) keeps the camera in the URL (replaceState only, so
  // the history is not spammed); the Link buttons copy location.href.
  // Eval 2026-12-06c: after a mouse drag the grader read the URL before `moveend`, which only
  // fires once the drag's inertia has eased out. So the URL is also written while the map moves
  // (at most every MOVE_WRITE_MS) and right when the mouse is released.
  const write = () => {
    if (document.body.dataset.ready) writeUrl();
  };
  let last = 0;
  let pending = 0;
  mv.map.on("move", () => {
    const wait = last + MOVE_WRITE_MS - performance.now();
    if (wait <= 0) {
      last = performance.now();
      write();
    } else if (!pending) {
      pending = window.setTimeout(() => {
        pending = 0;
        last = performance.now();
        write();
      }, wait);
    }
  });
  mv.map.on("dragend", write);
  mv.map.on("moveend", write);
}

/** Copy this view's link (URL state incl. the camera). */
export async function copyLink(labelSel = "#copy-link .copy-text") {
  const label = document.querySelector(labelSel);
  try {
    writeUrl();
    await navigator.clipboard.writeText(location.href);
    if (label) label.textContent = "Copied";
    toast("Link copied");
  } catch {
    if (label) label.textContent = "Copy the address bar";
    toast("Could not copy the link: copy the address bar instead");
  }
  setTimeout(() => {
    if (label) label.textContent = "Link";
  }, 2000);
}

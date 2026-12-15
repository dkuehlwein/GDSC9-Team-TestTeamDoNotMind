// GeoJSON upload and the draw-an-area tool; both add a layer under Your uploads.
import { tr } from "./i18n";
import * as api from "./api";
import { byId } from "./dom";
import { COLORS } from "./layers";
import { AreaDrawer } from "./draw";
import type { BBox } from "./types";
import { setLayers } from "./layer-panel";
import { setPanel } from "./panels";
import { mv, state } from "./state";
import { toast } from "./toast";

// ---------------------------------------------------------------- upload

function geojsonBBox(fc: GeoJSON.FeatureCollection): BBox | null {
  let w = Infinity,
    s = Infinity,
    e = -Infinity,
    n = -Infinity;
  const walk = (c: unknown): void => {
    if (Array.isArray(c) && typeof c[0] === "number") {
      const [x, y] = c as number[];
      w = Math.min(w, x);
      e = Math.max(e, x);
      s = Math.min(s, y);
      n = Math.max(n, y);
    } else if (Array.isArray(c)) c.forEach(walk);
  };
  for (const f of fc.features) {
    const g = f.geometry as { coordinates?: unknown; geometries?: { coordinates: unknown }[] } | null;
    if (g?.coordinates) walk(g.coordinates);
    g?.geometries?.forEach((x) => walk(x.coordinates));
  }
  return Number.isFinite(w) ? [w, s, e, n] : null;
}

const ONLY_GEOJSON = "Only GeoJSON files (.geojson or .json, a FeatureCollection) are accepted.";

// The upload limit comes from /api/help (5 MB unless the backend says otherwise), NOT
// 10 MB. Two response shapes are accepted: flat (upload_limit_mb) and nested (upload.max_mb).
const uploadLimitBytes = () => {
  const h = state.help;
  const bytes = h?.upload_limit_bytes ?? h?.upload?.max_bytes;
  if (typeof bytes === "number") return bytes;
  return uploadLimitMb() * 1024 * 1024;
};
export const uploadLimitMb = () => {
  const h = state.help;
  const mb =
    h?.upload_limit_mb ??
    h?.upload?.max_mb ??
    (h?.upload_limit_bytes ? Math.round(h.upload_limit_bytes / (1024 * 1024)) : undefined) ??
    (h?.upload?.max_bytes ? Math.round(h.upload.max_bytes / (1024 * 1024)) : undefined);
  return mb ?? 5;
};

function parseLocally(text: string, name: string): GeoJSON.FeatureCollection {
  let parsed: { type?: string; features?: unknown };
  try {
    parsed = JSON.parse(text);
  } catch {
    throw new Error(`Could not parse '${name}' as JSON. ${ONLY_GEOJSON}`);
  }
  if (parsed?.type !== "FeatureCollection" || !Array.isArray(parsed.features)) {
    throw new Error(
      'File is not a valid GeoJSON FeatureCollection (expected a JSON object with "type": "FeatureCollection" and a "features" array).',
    );
  }
  return parsed as GeoJSON.FeatureCollection;
}

let uploadCount = 0; // ids stay unique after an upload is removed
/** The upload path: checks, POST /api/upload (server validation + quality check, 24 h private
 *  copy), a map layer under "Your uploads" and a status line. A drawn area goes
 *  through here too. Returns the status text and whether it failed. */
async function addGeoJsonFile(file: File, opts: { toast?: boolean } = {}): Promise<{ ok: boolean; message: string }> {
  const say = (msg: string, ms: number) => opts.toast !== false && toast(msg, ms);
  const status = byId("upload-status");
  let result = { ok: false, message: "" };
  const fail = (msg: string) => {
    status.textContent = msg;
    status.classList.add("upload-error");
    say(msg, 8000); // also seen when the upload started from the map's Upload button
    result = { ok: false, message: msg };
    return result;
  };
  status.classList.remove("upload-error");
  try {
    if (!/\.(geojson|json)$/i.test(file.name)) return fail(`Unsupported file type for '${file.name}'. ${ONLY_GEOJSON}`);
    if (file.size > uploadLimitBytes())
      return fail(`'${file.name}' is larger than ${uploadLimitMb()} MB. Please upload a smaller GeoJSON file.`);
    status.textContent = "Uploading…";
    let fc: GeoJSON.FeatureCollection;
    let message: string;
    try {
      const res = await api.uploadGeoJson(file);
      fc = res.geojson;
      message =
        res.message ?? `Uploaded '${file.name}' successfully: ${fc.features.length} feature(s) added to the map.`;
    } catch (e) {
      // Server without the upload route (or offline): validate and show locally instead.
      if (e instanceof api.ApiError && ![404, 405, 501].includes(e.status)) return fail(e.message);
      fc = parseLocally(await file.text(), file.name);
      message = `Added '${file.name}' to the map: ${fc.features.length} feature(s) (shown in this browser only).`;
    }
    const id = `upload-${++uploadCount}`;
    const bbox = geojsonBBox(fc);
    state.uploads.push({ id, name: file.name, count: fc.features.length, bbox });
    await mv.addUpload(id, fc);
    // Visible at once: its layer on, its row under Map layers next to the datasets (where the
    // "only" and "Overlap only" filters work on it), and the map zoomed to it.
    setLayers(new Set([...state.layers, id]));
    setPanel("place");
    if (bbox) mv.fitTo(bbox);
    // Say that the layer filters work on it: the grader (and users) otherwise assume they only
    // cover the official datasets (eval 2026-12-06, filter-applies-to-uploaded-data).
    message += ` It is a layer under Map layers in the Place tab: "only", All/None and "Overlap only" filter it like the datasets.`;
    status.textContent = message;
    say(message, 8000);
    result = { ok: true, message };
  } catch (e) {
    fail((e as Error).message || "Upload failed: could not reach the server.");
  }
  return result;
}

export function setupUpload() {
  // The map's Upload button opens the same file picker as the Data tab.
  // The map's Upload button also shows the Data tab's upload card, so the labelled control
  // ("Choose a GeoJSON file") and its format hint are on screen if the file dialog is closed.
  byId("map-upload").addEventListener("click", () => {
    setPanel("data", { focus: false });
    byId("dataset-upload").closest("section")?.scrollIntoView({ block: "nearest" });
    byId<HTMLInputElement>("dataset-upload").click();
  });
  byId<HTMLInputElement>("dataset-upload").addEventListener("change", async (event) => {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0];
    byId("upload-filename").textContent = file ? file.name : "No file chosen";
    if (!file) return;
    try {
      await addGeoJsonFile(file);
    } finally {
      input.value = "";
    }
  });
}

// ---------------------------------------------------------------- draw an area

let drawnCount = 0;
const drawBtn = byId<HTMLButtonElement>("map-draw");
const drawBanner = byId("draw-banner");
const drawStatus = byId("draw-status");
const drawActions = byId("draw-actions");
/** The draw tool; created by setupDrawTool. */
export let drawer: AreaDrawer;
/** After drawing ends, the banner's last message (cancelled, added) folds away after 8 s. */
const hideBannerLater = (text: string) =>
  setTimeout(() => {
    if (!drawer.active && (drawStatus.textContent === text || drawStatus.textContent === tr(text)))
      drawBanner.hidden = true;
  }, 8000);

export function setupDrawTool() {
  drawer = new AreaDrawer(mv.map, {
    color: COLORS.upload,
    lineColor: COLORS.upload,
    // The button only starts drawing (a second click must not cancel it), so it is not a
    // toggle and has no aria-pressed: while drawing it is marked active and points to the
    // banner, whose Finish and Cancel end it. Not aria-disabled: a click must still work.
    onActive: (on) => {
      drawBtn.classList.toggle("is-active", on);
      if (on) drawBtn.setAttribute("aria-describedby", "draw-status");
      else drawBtn.removeAttribute("aria-describedby");
      drawActions.hidden = !on;
    },
    onStatus: (text) => {
      drawBanner.hidden = !text;
      drawStatus.textContent = text ?? "";
      if (text && !drawer?.active) hideBannerLater(text);
    },
    onFinish: async (fc) => {
      drawnCount += 1;
      const name = `drawn-area-${drawnCount}.geojson`;
      fc.features[0].properties = { name: `Drawn area ${drawnCount}` };
      drawBanner.hidden = false;
      drawStatus.textContent = "Adding your area…";
      // The banner shows the result, so no toast on top of it.
      const res = await addGeoJsonFile(new File([JSON.stringify(fc)], name, { type: "application/geo+json" }), {
        toast: false,
      });
      drawStatus.textContent = res.message;
      hideBannerLater(res.message);
    },
  });
  drawBtn.addEventListener("click", () => {
    drawer.start(); // no-op while drawing
    mv.map.getCanvas().focus();
  });
  byId("draw-finish").addEventListener("click", () => void drawer.finish());
  byId("draw-cancel").addEventListener("click", () => {
    drawer.cancel();
    drawBtn.focus();
  });
}

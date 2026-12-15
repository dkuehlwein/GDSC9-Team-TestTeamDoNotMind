// Shared helpers for capturing the deployed v2 app (Playwright from tests/frontend).
// The map is never run inside the video render: we capture stills and frame sequences here.
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
export const REPO = path.resolve(here, "../../../../..");
// PLAYWRIGHT_FROM: a tests/frontend folder with node_modules (a worktree has none of its own).
const pwHome = process.env.PLAYWRIGHT_FROM || path.join(REPO, "tests/frontend");
const require = createRequire(path.join(pwHome, "package.json"));
export const { chromium } = require("playwright");

export const BASE = process.env.BASE_URL || "https://d31hwvaa0dwkwk.cloudfront.net";
export const ASSETS = path.resolve(here, "../assets");

/** Hide all app chrome and let the map fill the viewport (map-only plates). */
export const MAP_ONLY_CSS = `
  body * { visibility: hidden !important; }
  #map, #map .maplibregl-canvas-container, #map canvas { visibility: visible !important; }
  #map { position: fixed !important; inset: 0 !important; width: 100vw !important;
         height: 100vh !important; z-index: 99999 !important; }
  .maplibregl-control-container { display: none !important; }
`;

/** Quiet the UI for clean stills: no caret, no toasts, no hover tooltips. */
export const STILL_CSS = `
  * { caret-color: transparent !important; }
  #toast { display: none !important; }
`;

export async function launch({ dpr = 1, width = 1920, height = 1080, theme = "light" } = {}) {
  const browser = await chromium.launch();
  const context = await browser.newContext({
    viewport: { width, height },
    deviceScaleFactor: dpr,
    colorScheme: theme,
    reducedMotion: "no-preference",
  });
  // A fresh visitor: no saved shortlist, studio state or language.
  await context.addInitScript(() => {
    try {
      localStorage.clear();
    } catch {}
  });
  const page = await context.newPage();
  let inflight = 0;
  page.on("request", () => inflight++);
  const done = () => (inflight = Math.max(0, inflight - 1));
  page.on("requestfinished", done);
  page.on("requestfailed", done);
  page.inflight = () => inflight;
  return { browser, context, page };
}

/** Wait until no request has been in flight for `quietMs` (tiles, API), then a little more for
 *  MapLibre's 300 ms tile and label fade. */
export async function settle(page, { quietMs = 450, maxMs = 15000, fadeMs = 350 } = {}) {
  const t0 = Date.now();
  let quietSince = Date.now();
  while (Date.now() - t0 < maxMs) {
    await page.waitForTimeout(50);
    if (page.inflight() > 0) quietSince = Date.now();
    else if (Date.now() - quietSince >= quietMs) break;
  }
  await page.waitForTimeout(fadeMs);
}

export async function open(page, url, { css = "" } = {}) {
  await page.goto(BASE + url, { waitUntil: "networkidle", timeout: 60000 });
  await page.addStyleTag({ content: STILL_CSS + css });
  await page.evaluate(() => window.dispatchEvent(new Event("resize")));
  await settle(page, { quietMs: 800 });
}

/** Move the map camera the way Back/Forward does: new ?at= in the URL, then popstate. */
export async function jump(page, lng, lat, zoom) {
  await page.evaluate(
    ([lng, lat, zoom]) => {
      const u = new URL(location.href);
      u.searchParams.set("at", `${lng.toFixed(4)},${lat.toFixed(4)},${zoom.toFixed(4)}`);
      history.pushState(null, "", u.pathname + u.search.replace(/%2C/gi, ","));
      window.dispatchEvent(new PopStateEvent("popstate"));
    },
    [lng, lat, zoom],
  );
}

export const mapRect = (page) =>
  page.evaluate(() => {
    const r = document.querySelector("#map canvas").getBoundingClientRect();
    return { x: r.x, y: r.y, w: r.width, h: r.height };
  });

export const urlAt = (page) =>
  page.evaluate(() => {
    const a = new URL(location.href).searchParams.get("at");
    return a ? a.split(",").map(Number) : null;
  });

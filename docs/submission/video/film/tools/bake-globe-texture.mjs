// Bake the app's own map as a flat world texture for the Three.js globe (opening and close).
// The live app draws a MapLibre globe; for a texture we need the whole world flat, so the
// app's script is served with its globe projection swapped for Web Mercator, the world is
// captured at 4096 x 4096 px with all panels hidden, and tools/mercator_to_equirect.py turns it
// into a 4096 x 2048 equirectangular texture.
//
//   PLAYWRIGHT_FROM=<clone>/tests/frontend node tools/bake-globe-texture.mjs
import fs from "node:fs";
import path from "node:path";
import { launch, open, settle, MAP_ONLY_CSS, ASSETS, BASE } from "./lib.mjs";

const OUT = path.join(ASSETS, "globe");
fs.mkdirSync(OUT, { recursive: true });

const { browser, context, page } = await launch({ width: 2048, height: 2048, dpr: 2 });
await context.route(`${BASE}/assets/*.js`, async (route) => {
  const res = await route.fetch();
  const body = (await res.text()).replaceAll('projection:{type:"globe"}', 'projection:{type:"mercator"}');
  await route.fulfill({ response: res, body });
});

// Zoom 2 makes the world 2048 CSS px wide: exactly the viewport, centred on 0,0.
for (const [name, layers] of [
  ["world-base", ""],
  ["world-gaps", "gaps,wdpa-mpa,wdpa-oecm"],
]) {
  await open(page, `/map?layers=${layers}&at=0,0,2`, { css: MAP_ONLY_CSS });
  await page.waitForTimeout(1500);
  await settle(page, { quietMs: 1500, maxMs: 60000, fadeMs: 600 });
  await page.screenshot({ path: path.join(OUT, `${name}-mercator.png`) });
  console.log("wrote", name);
}
await browser.close();

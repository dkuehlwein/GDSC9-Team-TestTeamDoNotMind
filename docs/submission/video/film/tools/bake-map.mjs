// Bake camera moves and stills of the deployed v2 map into assets/ (map only, no app chrome).
// The film never runs the live map: MapLibre loads tiles asynchronously and uses WebGL, so
// every frame is captured here once, after its tiles and fades have settled.
//
//   PLAYWRIGHT_FROM=<clone>/tests/frontend node tools/bake-map.mjs [job ...]
//
// Jobs: globe, plates, dive, close. Frame sequences become all-intra MP4s (every frame a
// keyframe, so the renderer can seek to any frame exactly).
import fs from "node:fs";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { launch, open, settle, jump, MAP_ONLY_CSS, ASSETS } from "./lib.mjs";
import { CAM } from "./camera.mjs";

const FPS = 30;
const OUT = path.join(ASSETS, "map");
fs.mkdirSync(OUT, { recursive: true });

const ease = (t) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2); // cubic in-out
const wrap = (lng) => ((((lng + 180) % 360) + 360) % 360) - 180;
const lerp = (a, b, t) => a + (b - a) * t;

async function sequence(page, name, frames, camAt) {
  const dir = path.join(OUT, `${name}-frames`);
  fs.rmSync(dir, { recursive: true, force: true });
  fs.mkdirSync(dir, { recursive: true });
  for (let i = 0; i < frames; i++) {
    const [lng, lat, z] = camAt(frames === 1 ? 0 : i / (frames - 1));
    await jump(page, wrap(lng), lat, z);
    await page.waitForTimeout(120);
    await settle(page, { quietMs: 250, fadeMs: 330 });
    await page.screenshot({ path: path.join(dir, `${String(i).padStart(4, "0")}.png`) });
    if (i % 20 === 0) console.log(name, i, "/", frames);
  }
  const mp4 = path.join(OUT, `${name}.mp4`);
  execFileSync("ffmpeg", [
    "-y", "-loglevel", "error", "-framerate", String(FPS),
    "-i", path.join(dir, "%04d.png"),
    "-c:v", "libx264", "-preset", "slow", "-crf", "14", "-g", "1", "-pix_fmt", "yuv420p",
    // Tag the matrix ffmpeg used (BT.601), or Chrome decodes HD as BT.709 and the colours
    // shift against the PNG stills at every seam.
    "-colorspace", "smpte170m", "-color_primaries", "smpte170m", "-color_trc", "smpte170m",
    "-movflags", "+faststart", mp4,
  ]);
  // Keep the first and last frames as stills for seams; drop the rest of the PNGs.
  fs.copyFileSync(path.join(dir, "0000.png"), path.join(OUT, `${name}-first.png`));
  fs.copyFileSync(path.join(dir, `${String(frames - 1).padStart(4, "0")}.png`), path.join(OUT, `${name}-last.png`));
  fs.rmSync(dir, { recursive: true, force: true });
  console.log("wrote", mp4);
}

async function still(page, name, layers, [lng, lat, z]) {
  await open(page, `/map?layers=${layers}&at=${lng},${lat},${z}`, { css: MAP_ONLY_CSS });
  await page.waitForTimeout(600);
  await settle(page, { quietMs: 600 });
  await page.screenshot({ path: path.join(OUT, `${name}.png`) });
  console.log("wrote", name);
}

const jobs = process.argv.slice(2).length ? process.argv.slice(2) : ["globe", "plates", "dive", "close"];
const { browser, page } = await launch();

for (const job of jobs) {
  if (job === "globe") {
    // The app's own start view (over the Atlantic) turns west to the Pacific and Fiji.
    const [l0, a0] = CAM.atlantic, [l1, a1] = CAM.pacific;
    await open(page, `/map?layers=&at=${l0},${a0},${CAM.globeZoom}`, { css: MAP_ONLY_CSS });
    await sequence(page, "globe", Math.round(7.5 * FPS), (t) => {
      const e = ease(t);
      return [lerp(l0, l1, e), lerp(a0, a1, e), CAM.globeZoom];
    });
  }
  if (job === "plates") {
    const g = [...CAM.pacific, CAM.globeZoom];
    await still(page, "globe-base", "", g);
    await still(page, "globe-designated", "wdpa-mpa,wdpa-oecm", g);
    await still(page, "globe-gaps", "gaps,wdpa-mpa,wdpa-oecm", g);
    const f = [...CAM.pacific, CAM.fijiZoom];
    await still(page, "fiji-gaps", "gaps,wdpa-mpa,wdpa-oecm", f);
    await still(page, "fiji-wildlife", "ebsa,kba,imma,wdpa-mpa,wdpa-oecm", f);
    await still(page, "fiji-fishing", "gfw,wdpa-mpa,wdpa-oecm", f);
    await still(page, "fiji-seamounts", "seamounts,coral-reefs,wdpa-mpa,wdpa-oecm", f);
    await still(page, "fiji-governance", "shade-wgi", f);
  }
  if (job === "dive") {
    const [lng, lat] = CAM.pacific;
    await open(page, `/map?layers=gaps,wdpa-mpa,wdpa-oecm&at=${lng},${lat},${CAM.globeZoom}`, { css: MAP_ONLY_CSS });
    await sequence(page, "dive", Math.round(4 * FPS), (t) => [lng, lat, lerp(CAM.globeZoom, CAM.fijiZoom, ease(t))]);
  }
  if (job === "close") {
    // Pull back out: from Fiji up to the globe with every gap on it.
    const [lng, lat] = CAM.pacific;
    await open(page, `/map?layers=gaps,wdpa-mpa,wdpa-oecm&at=${lng},${lat},${CAM.fijiZoom}`, { css: MAP_ONLY_CSS });
    await sequence(page, "pullback", Math.round(3 * FPS), (t) => [lng, lat, lerp(CAM.fijiZoom, CAM.closeZoom, ease(t))]);
  }
}
await browser.close();

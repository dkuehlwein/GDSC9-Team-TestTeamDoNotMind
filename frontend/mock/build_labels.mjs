// Writes public/geo/country-labels.geojson: one label point per country
// (Natural Earth 1:50m via world-atlas, public domain). Shipped with the app, so it
// works on mock and real data alike. Re-run with `npm run labels` when sources change.
//
// Each point sits well inside the country's largest polygon (a coarse
// "pole of inaccessibility" search), and carries `area` (approx km²) and `rank`
// so the map can show big countries first and small ones only when zoomed in.
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { feature } from "topojson-client";

const require = createRequire(import.meta.url);
const here = new URL(".", import.meta.url);
const topo = require("world-atlas/countries-50m.json");
const unIso = JSON.parse(readFileSync(new URL("un_iso.json", here), "utf8"));

const R = 6371;
const rad = Math.PI / 180;

/** Approx spherical area of a ring in km² (fine for ranking). */
function ringArea(ring) {
  let a = 0;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [x1, y1] = ring[j];
    const [x2, y2] = ring[i];
    a += (x2 - x1) * rad * (2 + Math.sin(y1 * rad) + Math.sin(y2 * rad));
  }
  return Math.abs((a * R * R) / 2);
}

function polyArea(poly) {
  return Math.max(0, ringArea(poly[0]) - poly.slice(1).reduce((s, r) => s + ringArea(r), 0));
}

function inRing([x, y], ring) {
  let inside = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [xi, yi] = ring[i];
    const [xj, yj] = ring[j];
    if (yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}

function segDist2([px, py], [ax, ay], [bx, by]) {
  let dx = bx - ax;
  let dy = by - ay;
  if (dx || dy) {
    const t = Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)));
    ax += dx * t;
    ay += dy * t;
  }
  dx = px - ax;
  dy = py - ay;
  return dx * dx + dy * dy;
}

/** Signed distance (degrees, lon scaled by cos lat) from p to the polygon edge; <0 outside. */
function edgeDist(p, poly, k) {
  const q = [p[0] * k, p[1]];
  let best = Infinity;
  for (const ring of poly)
    for (let i = 0, j = ring.length - 1; i < ring.length; j = i++)
      best = Math.min(best, segDist2(q, [ring[i][0] * k, ring[i][1]], [ring[j][0] * k, ring[j][1]]));
  const inside = inRing(p, poly[0]) && !poly.slice(1).some((r) => inRing(p, r));
  return (inside ? 1 : -1) * Math.sqrt(best);
}

/** Coarse-to-fine grid search for the most "inside" point of a polygon. */
function labelPoint(poly) {
  const xs = poly[0].map((c) => c[0]);
  const ys = poly[0].map((c) => c[1]);
  let [w, e, s, n] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
  const k = Math.cos(((s + n) / 2) * rad);
  let best = [(w + e) / 2, (s + n) / 2];
  let bestD = edgeDist(best, poly, k);
  for (let round = 0; round < 4; round++) {
    const steps = 16;
    for (let i = 0; i <= steps; i++)
      for (let j = 0; j <= steps; j++) {
        const p = [w + ((e - w) * i) / steps, s + ((n - s) * j) / steps];
        const d = edgeDist(p, poly, k);
        if (d > bestD) [best, bestD] = [p, d];
      }
    const hw = (e - w) / 4;
    const hh = (n - s) / 4;
    [w, e, s, n] = [best[0] - hw, best[0] + hw, best[1] - hh, best[1] + hh];
  }
  return best.map((v) => +v.toFixed(3));
}

const fc = feature(topo, topo.objects.countries);
const out = [];
for (const f of fc.features) {
  const g = f.geometry;
  if (!g) continue;
  const polys = g.type === "Polygon" ? [g.coordinates] : g.coordinates;
  const areas = polys.map(polyArea);
  const total = areas.reduce((a, b) => a + b, 0);
  const main = polys[areas.indexOf(Math.max(...areas))];
  const name = f.properties.name;
  if (!name) continue;
  // rank 1 = biggest countries (show from world view), 4 = tiny (show when zoomed in).
  const rank = total > 1_500_000 ? 1 : total > 250_000 ? 2 : total > 30_000 ? 3 : 4;
  out.push({
    type: "Feature",
    properties: { name, iso3: unIso[String(Number(f.id))] ?? null, area: Math.round(total), rank },
    geometry: { type: "Point", coordinates: labelPoint(main) },
  });
}
out.sort((a, b) => b.properties.area - a.properties.area);
const dir = new URL("../public/geo/", here);
mkdirSync(dir, { recursive: true });
writeFileSync(new URL("country-labels.geojson", dir), JSON.stringify({ type: "FeatureCollection", features: out }));
console.log(
  `country-labels.geojson: ${out.length} labels (rank 1: ${out.filter((f) => f.properties.rank === 1).length})`,
);

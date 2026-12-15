// Dev-only: writes mock/geo/land.geojson (Natural Earth 1:50m countries via world-atlas,
// public domain) with the same properties as the real `land` tiles: iso3, name.
// Run after build_fixtures.py (which writes mock/un_iso.json, UN numeric -> ISO3).
import { readFileSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { feature } from "topojson-client";

const require = createRequire(import.meta.url);
const here = new URL(".", import.meta.url);
const topo = require("world-atlas/countries-50m.json");
const unIso = JSON.parse(readFileSync(new URL("un_iso.json", here), "utf8"));

const round = (c) => (typeof c[0] === "number" ? [+c[0].toFixed(3), +c[1].toFixed(3)] : c.map(round));
const fc = feature(topo, topo.objects.countries);
const features = fc.features.map((f) => ({
  type: "Feature",
  properties: { iso3: unIso[String(Number(f.id))] ?? null, name: f.properties.name },
  geometry: { ...f.geometry, coordinates: round(f.geometry.coordinates) },
}));
writeFileSync(new URL("geo/land.geojson", here), JSON.stringify({ type: "FeatureCollection", features }));
console.log(
  `land.geojson: ${features.length} countries, ${features.filter((f) => f.properties.iso3).length} with iso3`,
);

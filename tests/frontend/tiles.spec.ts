import { expect, test } from "./fixtures";

// Real app only (scripts/check.sh sets EXPECT_PMTILES=1 for the real-app and live runs):
// the map must fetch PMTiles from the base URL in /api/tiles.json (CloudFront when deployed,
// see docs/wiki/decisions/0001-tiles-on-s3.md) and get 206 range answers.
test.skip(!process.env.EXPECT_PMTILES, "contract mock serves GeoJSON, not PMTiles");

test("map layers load as PMTiles from the configured tiles base", { tag: "@smoke" }, async ({ page, request }) => {
  const base = (await (await request.get("/api/tiles.json")).json()).base_url as string;
  const abs = new URL(base, page.url() === "about:blank" ? test.info().project.use.baseURL : page.url()).href;
  const hits: { url: string; status: number }[] = [];
  page.on("response", (r) => {
    if (r.url().includes(".pmtiles")) hits.push({ url: r.url(), status: r.status() });
  });
  await page.goto("/v1/");
  await expect.poll(() => hits.filter((h) => h.status === 206).length, { timeout: 20_000 }).toBeGreaterThan(2);
  expect(hits.every((h) => h.url.startsWith(abs))).toBe(true);
  expect(hits.filter((h) => h.status >= 400)).toEqual([]);
});

const V2_TILES = ["coral-reefs", "isa", "isa-apei", "meow-ppow", "ports", "seamounts", "shipping", "vents"];
const V2_TILE_LAYERS = [
  "isa-apei",
  "seamounts",
  "vents",
  "coral-reefs",
  "meow-ppow",
  "isa-nodules",
  "isa-sulfides",
  "isa-crusts",
  "shipping",
  "ports",
];

test("v2 map loads all 8 v2 PMTiles layers from the configured tiles base", { tag: "@smoke" }, async ({
  page,
  request,
}) => {
  const cfg = (await (await request.get("/api/tiles.json")).json()) as { base_url: string; layers?: string[] };
  const abs = new URL(cfg.base_url, test.info().project.use.baseURL).href;
  for (const name of V2_TILES) expect(cfg.layers).toContain(name);

  const hits: { url: string; status: number }[] = [];
  page.on("response", (r) => {
    if (r.url().includes(".pmtiles")) hits.push({ url: r.url(), status: r.status() });
  });

  await page.goto(`/map?layers=${V2_TILE_LAYERS.join(",")}&at=-140,12,3`);
  await expect(page.locator("body")).toHaveAttribute("data-ready", "true", { timeout: 30_000 });

  // Every v2 tile layer must resolve to "on-map" (no "soon" / no-tiles fallback).
  const avail = await page.evaluate(() => {
    const v2 = (window as unknown as { __v2?: { v2map?: { availability?: Map<string, string> } } }).__v2;
    return Object.fromEntries(v2?.v2map?.availability ?? []);
  });
  for (const id of V2_TILE_LAYERS) expect(avail[id], `layer ${id}`).toBe("on-map");

  // All 8 v2 PMTiles archives must receive HTTP 206 range responses from the configured base URL.
  await expect
    .poll(
      () =>
        V2_TILES.filter((name) =>
          hits.some((h) => h.status === 206 && h.url === `${abs}${name}.pmtiles`),
        ).length,
      { timeout: 25_000 },
    )
    .toBe(V2_TILES.length);

  expect(hits.every((h) => h.url.startsWith(abs))).toBe(true);
  expect(hits.filter((h) => h.status >= 400)).toEqual([]);
});

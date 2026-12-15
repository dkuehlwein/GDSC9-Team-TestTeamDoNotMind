import { expect, test, type Page } from "./fixtures";

// Fishing pressure map layer (ADR 0006): GFW cells coloured by pressure level, in the
// "Pressure" category, off unless asked for, never in the way of picking a place.
// The mock release still lists GFW as upcoming, so on the mock these tests flip it to
// available and serve a few cells as the dev GeoJSON fallback for the gfw tiles. On the
// real app (release 2026-11-29.1 onwards) GFW is available and its real tiles are used.
const CELLS = {
  type: "FeatureCollection",
  features: [0, 1, 2, 3].map((lv) => ({
    type: "Feature",
    properties: { lv },
    geometry: {
      type: "Polygon",
      coordinates: [
        [
          [-20 + lv * 4, 40],
          [-16 + lv * 4, 40],
          [-16 + lv * 4, 44],
          [-20 + lv * 4, 44],
          [-20 + lv * 4, 40],
        ],
      ],
    },
  })),
};

type Row = { dataset_id: string; status?: string };
// /api/datasets is a bare list on the mock and { release, datasets, layers } on the real app.
const rowsOf = (body: Row[] | { datasets: Row[] }) => (Array.isArray(body) ? body : body.datasets);

async function open(page: Page, query = "") {
  const rows = rowsOf(await (await page.request.get("/api/datasets")).json());
  if (rows.find((d) => d.dataset_id === "gfw")?.status !== "available") {
    await page.route("**/api/datasets", async (route) => {
      const res = await route.fetch();
      const body = (await res.json()) as Row[] | { datasets: Row[] };
      for (const d of rowsOf(body)) if (d.dataset_id === "gfw") d.status = "available";
      await route.fulfill({ response: res, json: body });
    });
    await page.route("**/tiles/gfw.pmtiles", (route) => route.fulfill({ status: 404, body: "" }));
    await page.route("**/mock-geo/gfw.geojson", (route) =>
      route.fulfill({ status: 200, contentType: "application/geo+json", body: JSON.stringify(CELLS) }),
    );
  }
  await page.goto(`/v1/${query}`);
  await expect(page.locator("body")).toHaveAttribute("data-ready", "true", { timeout: 30_000 });
}
const visibility = (page: Page, layer: string) =>
  page.evaluate((l) => (window as any).__gap.map.getLayoutProperty(l, "visibility"), layer);

test.describe("Fishing pressure layer", () => {
  test("is in the Pressure category, off by default, and draws four levels with a legend", async ({ page }) => {
    await open(page, "?panel=place");
    const cat = page.locator("#cat-pressure");
    await expect(cat).toBeEnabled();
    await expect(cat).not.toBeChecked();
    expect(await visibility(page, "ds-gfw-fill")).toBe("none");
    await cat.check();
    await expect.poll(() => visibility(page, "ds-gfw-fill")).toBe("visible");
    const legend = page.getByRole("list", { name: "Map legend", exact: true });
    for (const l of ["Low fishing", "Medium fishing", "High fishing", "Very high fishing"])
      await expect(legend).toContainText(l);
    // Like every dataset, its credit is in the Data tab (citation), not on the map.
    await expect(page.locator(".maplibregl-ctrl-attrib")).toHaveCount(0);
    await expect(page).toHaveURL(/layers=[^&]*gfw/);
  });

  test("a place link does not turn it on; ?cat=pressure does", async ({ page }) => {
    await open(page, "?place=eez:FRA");
    expect(await visibility(page, "ds-gfw-fill")).toBe("none");
    await open(page, "?cat=pressure");
    await expect.poll(() => visibility(page, "ds-gfw-fill")).toBe("visible");
  });

  test("its cells are not sites: no popup and not in Sites in view", async ({ page }) => {
    await open(page, "?cat=pressure&view=off");
    await expect.poll(() => visibility(page, "ds-gfw-fill")).toBe("visible");
    const hits = await page.evaluate(async () => {
      const g = (window as any).__gap;
      g.map.jumpTo({ center: [-12, 42], zoom: 4 });
      await new Promise((r) => g.map.once("idle", r));
      const p = g.map.project([-11, 42]);
      return {
        drawn: g.map.queryRenderedFeatures({ layers: ["ds-gfw-fill"] }).length,
        hits: g.mapView.dataFeaturesAt(p).length,
        inView: g.mapView.sitesInView(50).length,
      };
    });
    expect(hits.drawn).toBeGreaterThan(0);
    expect(hits.hits).toBe(0);
    expect(hits.inView).toBe(0);
  });
});

test("the screen-reader map guide describes pressure as live and lists GFW as a layer", async ({ page }) => {
  await open(page);
  const guide = page.locator("#map-guide");
  await expect(guide).toContainText("fishing pressure (Global Fishing Watch");
  await expect(guide).toContainText(/KBA, (ISRA, )?GFW\) is its own layer/);
  await expect(guide).not.toContainText(/not available|data arrives/);
});

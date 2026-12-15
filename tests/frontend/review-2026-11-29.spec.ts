// End-user review of 29 Nov 2026 (gdsc2026/ux-review-2026-11-29 in the project files): one test
// per fixed finding. Runs on the contract mock and on the real app.
import { expect, test, type Page } from "./fixtures";

async function open(page: Page, query = "") {
  await page.goto(`/v1/${query}`);
  await expect(page.locator("body")).toHaveAttribute("data-ready", "true", { timeout: 30_000 });
}
const firstCountry = async (page: Page): Promise<string> => {
  const r = await page.request.get("/api/places?q=a&kind=country&limit=1");
  return (await r.json()).places[0].place_id;
};

test.describe("Finding 3: overseas territories do not drive the camera", () => {
  test("a country with home_bbox is framed on its home waters", async ({ page }) => {
    // The backend sends home_bbox for countries with territories (Denmark -> the North Sea, not
    // Greenland). Inject one so the check runs on the mock too: the map must frame that box.
    const home = [5, 50, 10, 55];
    await page.route(/\/api\/places\/country%3A|\/api\/places\/country:/, async (route) => {
      const res = await route.fetch();
      const body = await res.json();
      await route.fulfill({ response: res, json: { ...body, home_bbox: home, territories_included: true } });
    });
    await open(page, `?place=${await firstCountry(page)}`);
    await expect
      .poll(
        async () =>
          page.evaluate((b) => {
            const m = (window as any).__gap.map;
            const c = m.getCenter();
            return !m.isMoving() && c.lng > b[0] && c.lng < b[2] && c.lat > b[1] && c.lat < b[3];
          }, home),
        { timeout: 15_000 },
      )
      .toBe(true);
  });
});

test.describe("Finding 4/5: the map keeps its room with the chat open", () => {
  test.use({ viewport: { width: 1280, height: 800 } });

  test("opening the chat folds the side panel on a laptop, closing it brings it back", async ({ page }) => {
    await open(page);
    await expect(page.locator("#filters-panel")).toBeVisible();
    await page.getByRole("button", { name: /^Ask( the map)?$/ }).click();
    await expect(page.locator("#chat-panel")).toBeVisible();
    await expect(page.locator("#filters-panel")).toBeHidden();
    const map = (await page.locator("#map").boundingBox())!;
    expect(map.width * map.height).toBeGreaterThan(0.35 * 1280 * 800);
    await page.locator("#chat-close").click();
    await expect(page.locator("#filters-panel")).toBeVisible();
  });

  test("the legend never covers the zoom and pan buttons", async ({ page }) => {
    await open(page, "?cat=protected,important&view=well-protected&chat=1");
    const legend = page.locator("#map-legend");
    await expect(legend).toBeVisible();
    const controls = (await page.locator(".map-controls").boundingBox())!;
    const box = (await legend.boundingBox())!;
    const overlapsX = box.x < controls.x + controls.width && controls.x < box.x + box.width;
    if (overlapsX) expect(box.y).toBeGreaterThanOrEqual(controls.y + controls.height);
  });

  test("the map hint does not sit on the world headline", async ({ page }) => {
    await open(page, "?chat=1");
    const hl = (await page.locator("#world-headline").boundingBox())!;
    const help = page.locator("#map-help");
    if (await help.isVisible()) {
      const b = (await help.boundingBox())!;
      expect(b.x >= hl.x + hl.width || b.x + b.width <= hl.x || b.y >= hl.y + hl.height).toBe(true);
    }
  });
});

test.describe("Finding 9: details an analyst can take away", () => {
  test("the compare table has every headline indicator, missing ones by status", async ({ page }) => {
    const r = await page.request.get("/api/places?q=a&kind=country&limit=2");
    const ids = (await r.json()).places.map((p: { place_id: string }) => p.place_id);
    await open(page, `?place=${ids.join(",")}`);
    const table = page.locator("#compare-details table");
    await expect(table).toBeVisible();
    await expect(table.locator("thead th")).toHaveText([
      "#",
      "Place",
      "% protected",
      "% highly/fully",
      "% important protected",
      "Pressure",
    ]);
    await expect(table.locator("tbody tr")).toHaveCount(2);
    for (const t of await table.locator("tbody td").allTextContents()) expect(t).not.toBe("");
  });

  test("the gaps list downloads as CSV with the disclaimer and the release", async ({ page }) => {
    await open(page, "?place=world");
    await page.locator("#gaps-details summary").click();
    const [dl] = await Promise.all([page.waitForEvent("download"), page.locator("#export-gaps-csv").click()]);
    const fs = await import("node:fs");
    const text = fs.readFileSync((await dl.path())!, "utf8");
    const lines = text.trim().split("\n");
    expect(lines[0]).toContain("Indicative only");
    expect(lines[1]).toMatch(/^# release \S+; places world; gap rule: under 0\.1% protected/);
    // PT-4.2 (2026-12-14): the same "Cite as" line as every other export
    expect(lines[1]).toContain("; cite as: Ocean Protection Gaps, data release ");
    expect(lines[2]).toBe("name,dataset,site_id,area_km2,protected_share");
    expect(lines.length).toBeGreaterThan(3);
  });
});

test.describe("Finding 6/8: legend wording", () => {
  test("the gap legend names the no-overlap rule", async ({ page }) => {
    await open(page, "?cat=important");
    await expect(page.getByRole("list", { name: "Map legend", exact: true })).toContainText(
      "Gap: no overlap (under 0.1% protected)",
    );
  });
});

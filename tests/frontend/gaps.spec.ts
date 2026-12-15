import { expect, test, type Page } from "./fixtures";

// 11-14 Map layers: "An 'opportunities & gaps' mode highlights/treats any important area that is
// not within an MPA or OECM as a gap" and "User can choose which important-area types (KBA, EBSA,
// IMMA, ISRA, ...) to include in the gap analysis, singly or combined".
// The gap mode is an analysis view: its own map layer (gap-<dataset>-fill), one view at a time.
async function open(page: Page, query = "") {
  await page.goto(`/v1/${query}`);
  await expect(page.locator("body")).toHaveAttribute("data-ready", "true", { timeout: 30_000 });
}
const visibility = (page: Page, layer: string) =>
  page.evaluate((l) => (window as any).__gap.map.getLayoutProperty(l, "visibility"), layer);
const rendered = (page: Page, layer: string) =>
  page.evaluate(async (l) => {
    const m = (window as any).__gap.map;
    await new Promise((r) => (m.loaded() ? r(null) : m.once("idle", r)));
    return m.queryRenderedFeatures({ layers: [l] }).length;
  }, layer);

test.describe("Gap view and important-area types", () => {
  test("the official gap view is on by default and is its own layer", { tag: "@smoke" }, async ({ page }) => {
    await open(page);
    await page.locator("#tab-analysis").click();
    await expect(page.getByRole("radio", { name: /Gaps: no overlap/ })).toBeChecked();
    await expect(page).toHaveURL(/view=gaps(&|$)/);
    // Gaps show even with the EBSA data layer off: the view does not depend on it.
    expect(await visibility(page, "ds-ebsa-fill")).toBe("none");
    expect(await visibility(page, "gap-ebsa-fill")).toBe("visible");
    await expect(page.getByRole("list", { name: "Map legend", exact: true })).toContainText("Gap: no overlap (under 0.1% protected)");
    // Turning the view off hides it and updates the URL.
    await page.getByRole("radio", { name: "No analysis view" }).check();
    expect(await visibility(page, "gap-ebsa-fill")).toBe("none");
    await expect(page).toHaveURL(/view=off/);
    await expect(page.locator("#gaptype-ebsa")).toBeDisabled();
  });

  test("gap view lists each released important-area type, all on by default", async ({ page }) => {
    await open(page, "?panel=analysis");
    const box = page.locator("#gap-types");
    await expect(box).toBeVisible();
    await expect(box.getByLabel("EBSA")).toBeChecked();
  });

  test("leaving a type out hides its gaps on the map (the picker always acts)", async ({ page }) => {
    await open(page, "?panel=analysis");
    expect(await rendered(page, "gap-ebsa-fill")).toBeGreaterThan(0);
    // Turn EBSA off through the same path as the UI. On the mock EBSA is the only type, so the
    // checkbox keeps it on; the map call is what we check.
    await page.evaluate(() => (window as any).__gap.mapView.setGapView(0.001, new Set(["imma"])));
    expect(await visibility(page, "gap-ebsa-fill")).toBe("none");
  });

  test("the retired 'Gaps: under X%' view is removed without leaving an empty row", async ({ page }) => {
    await open(page, "?panel=analysis");
    await expect(page.getByRole("radio", { name: /^Gaps: under/ })).toHaveCount(0);
    await expect(page.locator("#gap-share")).toHaveCount(0);
    await expect(page.locator(".view-slot")).toHaveCount(0);
  });

  test("old ?view=gaps-share links open the official gap view", async ({ page }) => {
    await open(page, "?place=world&view=gaps-share&gapshare=0.5");
    await page.locator("#tab-analysis").click(); // the view radios live on the Analysis tab
    await expect(page.getByRole("radio", { name: /Gaps: no overlap/ })).toBeChecked();
    await expect(page).toHaveURL(/view=gaps(&|$)/);
    expect(page.url()).not.toContain("gapshare");
    const body = await page.evaluate(async () =>
      (await fetch("/api/gaps?place_id=world&only_gaps=true&limit=1")).json());
    await expect(page.locator("#gaps-heading")).toHaveText(`Gaps (${body.total.toLocaleString("en-GB")})`);
  });

  test("old ?gaps=1 links still open the gap view", async ({ page }) => {
    await open(page, "?cat=important&gaps=1&panel=explore");
    await expect(page.locator("#tab-place")).toHaveAttribute("aria-selected", "true");
    expect(await visibility(page, "gap-ebsa-fill")).toBe("visible");
  });

  test("choosing only IMMA recomputes stats with IMMA and keeps it in the URL", async ({ page }) => {
    test.skip(!process.env.EXPECT_PMTILES, "the contract mock has no IMMA layer");
    await open(page, "?place=country:AUS&panel=analysis");
    const box = page.locator("#gap-types");
    await expect(box.getByLabel("IMMA")).toBeChecked();
    const req = page.waitForRequest((r) => r.url().includes("/api/indicators") && /layers=imma(&|$)/.test(r.url()));
    await box.getByLabel("EBSA").uncheck();
    await box.getByLabel("KBA").uncheck();
    // Release 2026-12-05.1: ISRA is a gap type too (absent in older releases and the mock).
    if (await box.getByLabel("ISRA").count()) await box.getByLabel("ISRA").uncheck();
    await req;
    await expect(page).toHaveURL(/gaptypes=imma/);
    expect(await visibility(page, "gap-ebsa-fill")).toBe("none");
    expect(await visibility(page, "gap-imma-fill")).toBe("visible");
    // At least one type stays selected.
    await box.getByLabel("IMMA").click();
    await expect(page.locator("#gap-types").getByLabel("IMMA")).toBeChecked();
    // A shared link restores the choice.
    await page.reload();
    await expect(page.locator("#gap-types").getByLabel("EBSA")).not.toBeChecked();
  });
});

// 11-21: KBA (marine part) is the third important-area dataset: its own layer, "only", and a gap type.
test.describe("KBA layer (2026-11-21)", () => {
  test("KBA toggles on its own, 'Show only KBA' hides the others, and it is a gap type", async ({ page }) => {
    await open(page, "?place=country:IDN&panel=analysis&cat=protected,important");
    const kba = page.getByRole("checkbox", { name: "KBA layer", exact: true });
    test.skip((await kba.count()) === 0, "the contract mock has no KBA layer");
    await expect(kba).toBeChecked();
    expect(await visibility(page, "ds-kba-fill")).toBe("visible");
    expect(await rendered(page, "ds-kba-fill")).toBeGreaterThan(0);
    await kba.uncheck();
    expect(await visibility(page, "ds-kba-fill")).toBe("none");
    await page.getByRole("button", { name: "Show only KBA" }).click();
    expect(await visibility(page, "ds-kba-fill")).toBe("visible");
    expect(await visibility(page, "ds-ebsa-fill")).toBe("none");
    await expect(page.locator("#gap-types").getByLabel("KBA")).toBeAttached();
  });
});

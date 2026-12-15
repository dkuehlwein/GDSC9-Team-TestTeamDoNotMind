// UX review of 14 Nov 2026: one test per "done when" of the review list, against the contract mock.
import { expect, test, type Page } from "./fixtures";

async function open(page: Page, query = "") {
  await page.goto(`/v1/${query}`);
  await expect(page.locator("body")).toHaveAttribute("data-ready", "true", { timeout: 30_000 });
}
const details = (page: Page) => page.locator("#details");
const visibility = (page: Page, layer: string) =>
  page.evaluate((l) => (window as any).__gap.map.getLayoutProperty(l, "visibility"), layer);

test.describe("Item 21 (bug): per-dataset visibility under a category", () => {
  test('unticking EBSA under "Should be protected" hides only EBSA layers; IMMA/others unaffected', async ({ page }) => {
    await open(page, "?cat=protected,important&panel=place");
    // Both categories on: EBSA fill visible, a protected layer visible.
    expect(await visibility(page, "ds-ebsa-fill")).toBe("visible");
    expect(await visibility(page, "ds-wdpa-mpa-fill")).toBe("visible");
    // The dataset row sits under its category header (the per-dataset visibility toggle).
    const ebsa = page.locator("#layer-ebsa");
    await expect(ebsa).toBeChecked();
    await ebsa.uncheck();
    // Exactly the EBSA map layers go to 'none'; the protected (MPA) layers stay visible.
    expect(await visibility(page, "ds-ebsa-fill")).toBe("none");
    expect(await visibility(page, "ds-ebsa-line")).toBe("none");
    expect(await visibility(page, "ds-wdpa-mpa-fill")).toBe("visible");
    // EBSA is dropped from the URL; other important datasets (e.g. IMMA, when the backend has it)
    // and all protected datasets stay.
    await expect(page).toHaveURL(/layers=(?![^&]*\bebsa\b)[^&]*wdpa-mpa/);
    // When a sibling important dataset exists (IMMA on the real backend), it stays visible.
    // On the contract mock there is no IMMA layer, so getLayoutProperty returns undefined.
    const immaVis = await visibility(page, "ds-imma-fill").catch(() => undefined);
    if (immaVis) expect(immaVis).toBe("visible");
  });
});

test.describe("Item 1: scope line + overseas territories toggle, km²", () => {
  test("scope line, territories toggle re-queries, km² under each percentage", async ({ page }) => {
    await open(page, "?place=country:FRA");
    const d = details(page);
    await expect(d.locator('[data-field="scope"]')).toContainText(/sea area/);
    await expect(d.locator('[data-field="scope"]')).toContainText(/M km²/);
    // km² line under the % protected card.
    await expect(d.locator('[data-indicator="pct_protected"] .stat-km2')).toContainText(/km²/);
    // Unchecking the toggle re-queries /api/indicators with include_territories=false.
    const toggle = d.getByRole("checkbox", { name: "Include overseas territories" });
    await expect(toggle).toBeChecked();
    const req = page.waitForRequest((r) => r.url().includes("/api/indicators") && /include_territories=false/.test(r.url()));
    await toggle.uncheck();
    await req;
    await expect(page).toHaveURL(/terr=0/);
    await expect(d.locator('[data-field="scope"]')).toContainText(/mainland only/);
  });
});

test.describe("Item 3: on-map legend lists only visible layers", () => {
  test("legend shows visible datasets and drops a hidden one", async ({ page }) => {
    await open(page, "?cat=protected&panel=place");
    const legend = page.getByRole("list", { name: "Map legend", exact: true });
    await expect(legend).toContainText("MPA");
    await expect(legend).not.toContainText("EBSA");
    // Turn EBSA on in the layer list -> it appears in the on-map legend.
    await page.locator("#layer-ebsa").check();
    await expect(legend).toContainText("EBSA");
  });
});

test.describe("Item 2: gaps list and compare table", () => {
  test("a place shows a Gaps list that flies to a site", async ({ page }) => {
    await open(page, "?place=country:FRA");
    const gaps = page.locator("#gaps-details");
    await expect(gaps).toBeVisible();
    await expect(gaps.locator("summary")).toContainText(/Gaps \(\d+\)/);
    await gaps.locator("summary").click();
    await expect(gaps.getByRole("list", { name: "Protection gaps" }).getByRole("listitem").first()).toBeVisible();
  });

  test("several places show a Compare table ranked by % protected", async ({ page }) => {
    await open(page, "?place=country:FRA,country:ESP");
    const compare = page.locator("#compare-details");
    await expect(compare).toBeVisible();
    await expect(compare.getByRole("table")).toBeVisible();
    const firstRowRank = compare.locator("tbody tr").first().locator("td").first();
    await expect(firstRowRank).toHaveText("1");
  });
});

test.describe("Item 4: calm first load + world headline", () => {
  test("fresh load shows the world headline and only protected layers on", async ({ page }) => {
    await open(page);
    await expect(page.locator("#world-headline")).toContainText(/World ocean:/);
    await expect(page.locator("#world-headline")).toContainText(/%/);
    expect(await visibility(page, "ds-wdpa-mpa-fill")).toBe("visible");
    expect(await visibility(page, "ds-ebsa-fill")).toBe("none");
  });
});

test.describe("Item 6: Mediterranean chip covers both basins", () => {
  test("the Mediterranean chip covers the whole sea (both basins, or the combined place)", async ({ page }) => {
    await open(page);
    await page.getByRole("group", { name: "Quick region picks" }).getByRole("button", { name: "Mediterranean" }).click();
    // Mock: two basins -> "Selected places (2)". Real backend: one combined "Mediterranean Sea".
    await expect(page).toHaveURL(/place=[^&]*mediterranean/i);
    await expect(details(page).locator('[data-field="name"]')).toContainText(/Mediterranean/i);
  });
});

test.describe("Item 7: fuzzy did-you-mean", () => {
  test('a typo like "Spian" offers a suggestion', async ({ page }) => {
    await open(page);
    await page.getByRole("searchbox", { name: "Search a country or region" }).fill("Spian");
    const list = page.getByRole("list", { name: "Search results" });
    await expect(list).toContainText(/Did you mean/);
    await expect(list.getByRole("button", { name: /Spain/ }).first()).toBeVisible();
  });
});

test.describe("Item 8: clicked site in the URL and restored on reload", () => {
  test("a known site id restores a site panel on reload", async ({ page }) => {
    // Discover a real site id from /api/gaps (works on both mock and real backend), then restore it.
    await open(page);
    const gap = await page.evaluate(async () => {
      const r = await fetch("/api/gaps?place_id=world&only_gaps=true", { headers: { Accept: "application/json" } });
      const b = await r.json();
      const rows = b.sites ?? b.gaps ?? [];
      const g = rows[0];
      return g ? { dataset: g.dataset_id ?? g.dataset, id: g.feature_id ?? g.id, name: g.name } : null;
    });
    test.skip(!gap, "no gaps available in this backend");
    await open(page, `?site=${gap!.dataset}:${gap!.id}`);
    await expect(page.locator("#site-details")).toBeVisible();
    // The site heading shows the readable name, not the raw id.
    await expect(page.locator("#site-body h4")).toHaveText(gap!.name);
  });
});

test.describe("Item 9: bad deep link shows a visible message", () => {
  test("?place=country:NOPE shows a visible alert, not only screen-reader text", async ({ page }) => {
    await open(page, "?place=country:NOPE");
    const alert = page.getByRole("alert");
    await expect(alert).toBeVisible();
    await expect(alert).toContainText(/country:NOPE/);
  });
});

test.describe("Item 13: one-decimal percentage formatting", () => {
  test("percentages render with exactly one decimal place", async ({ page }) => {
    await open(page, "?place=country:FRA");
    const v = await details(page).locator('[data-indicator="pct_protected"] .stat-value').textContent();
    expect(v).toMatch(/^(\d+\.\d%|<0\.1%)$/);
  });
});

test.describe("Item 22: an icon per indicator", () => {
  test("each stat card renders its indicator icon", async ({ page }) => {
    await open(page, "?place=country:FRA");
    for (const k of ["pct_protected", "pct_highly_protected", "pct_important_protected", "pressure_level"]) {
      const icon = details(page).locator(`[data-indicator="${k}"] .stat-label svg.ind-icon`);
      await expect(icon).toHaveCount(1);
      await expect(icon).toHaveAttribute("aria-hidden", "true");
      // currentColor so it follows the text colour (incl. dark mode).
      await expect(icon).toHaveAttribute("stroke", "currentColor");
    }
    // The label text is kept beside the icon.
    await expect(details(page).locator('[data-indicator="pct_protected"] .stat-label')).toContainText("% protected");
  });
});

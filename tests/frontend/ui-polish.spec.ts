// UI polish: resizable side panels, country names on the map, collapsible legend.
import { expect, test, type Page } from "./fixtures";

async function open(page: Page, query = "") {
  await page.goto(`/v1/${query}`);
  await expect(page.locator("body")).toHaveAttribute("data-ready", "true", { timeout: 30_000 });
}

const waitIdle = (page: Page) =>
  page.evaluate(() => new Promise<void>((r) => {
    const m = (window as any).__gap.map;
    if (!m.isMoving() && m.loaded()) return r();
    m.once("idle", () => r());
  }));

test.describe("Resizable side panels", () => {
  test("drag the filters panel edge to widen it; width is kept after reload", async ({ page }) => {
    await open(page);
    const panel = page.locator("#filters-panel");
    const before = (await panel.boundingBox())!.width;
    const handle = page.getByRole("separator", { name: "Resize filters panel" });
    await expect(handle).toBeVisible();
    const hb = (await handle.boundingBox())!;
    await page.mouse.move(hb.x + hb.width / 2, hb.y + hb.height / 2);
    await page.mouse.down();
    await page.mouse.move(hb.x + hb.width / 2 + 120, hb.y + hb.height / 2, { steps: 6 });
    await page.mouse.up();
    const after = (await panel.boundingBox())!.width;
    expect(after).toBeGreaterThan(before + 100);

    await open(page);
    expect((await panel.boundingBox())!.width).toBeCloseTo(after, -1);
  });

  test("keyboard: arrow keys resize, and the handle hides with its panel", async ({ page }) => {
    await open(page);
    const panel = page.locator("#filters-panel");
    const before = (await panel.boundingBox())!.width;
    const handle = page.getByRole("separator", { name: "Resize filters panel" });
    await handle.focus();
    await page.keyboard.press("Shift+ArrowRight");
    expect((await panel.boundingBox())!.width).toBeGreaterThan(before + 40);
    await page.keyboard.press("Shift+ArrowLeft");
    await page.keyboard.press("Shift+ArrowLeft");
    expect((await panel.boundingBox())!.width).toBeLessThan(before);

    await page.getByRole("button", { name: "Hide panel" }).first().click();
    await expect(handle).toBeHidden();
  });

  test("details panel resizes vertically, resets on double-click, and opens one section at a time", async ({ page }) => {
    await open(page, "?place=country:FRA,country:ESP");
    const details = page.locator("#details");
    const handle = page.getByRole("separator", { name: "Resize details panel" });
    await expect(handle).toBeVisible();

    // Compare opens full-width (no empty right-half void) and exclusive with Gaps / Definitions.
    const compare = page.locator("#compare-details");
    await expect(compare).toHaveAttribute("open", "");
    const tableBox = (await compare.locator("table").boundingBox())!;
    const detailsBox = (await details.boundingBox())!;
    expect(tableBox.width).toBeGreaterThan(detailsBox.width * 0.85);

    const gaps = page.locator("#gaps-details");
    await expect(gaps).toBeVisible();
    await gaps.locator("summary").click();
    await expect(gaps).toHaveAttribute("open", "");
    await expect(compare).not.toHaveAttribute("open", "");

    // Drag up to grow the details drawer, keep height across reload, double-click to reset.
    const before = (await details.boundingBox())!.height;
    const hb = (await handle.boundingBox())!;
    await page.mouse.move(hb.x + hb.width / 2, hb.y + hb.height / 2);
    await page.mouse.down();
    await page.mouse.move(hb.x + hb.width / 2, hb.y + hb.height / 2 - 120, { steps: 6 });
    await page.mouse.up();
    const after = (await details.boundingBox())!.height;
    expect(after).toBeGreaterThan(before + 90);

    await open(page, "?place=country:FRA,country:ESP");
    expect((await details.boundingBox())!.height).toBeCloseTo(after, -1);

    await handle.dblclick();
    await expect(details).not.toHaveClass(/is-sized/);
  });
});

test.describe("Country names on the map", () => {
  test("big country names render at world view and can be turned off", async ({ page }) => {
    await open(page);
    await waitIdle(page);
    const names = () =>
      page.evaluate(() => {
        const m = (window as any).__gap.map;
        const layers = [1, 2, 3, 4].map((r) => `country-labels-${r}`).filter((l) => m.getLayer(l));
        return m.queryRenderedFeatures({ layers }).map((f: any) => f.properties.name as string);
      });
    // On the globe (item 5) only the front-facing hemisphere renders labels at world view.
    await expect.poll(names).toEqual(expect.arrayContaining(["Brazil", "Algeria"]));

    await page.locator("#base-map summary").click(); // the base map section starts folded
    await page.getByRole("checkbox", { name: "Show country names" }).uncheck();
    await waitIdle(page);
    await expect.poll(async () => (await names()).length).toBe(0);
  });
});

test.describe("Country names: selected country", () => {
  test("picked country's map label is hidden so its name shows once", async ({ page }) => {
    await open(page);
    await page.getByRole("searchbox", { name: "Search a country or region" }).fill("Brazil");
    await page.getByRole("list", { name: "Search results" }).getByRole("button", { name: /^Brazil/ }).first().click();
    await waitIdle(page);
    const names = () =>
      page.evaluate(() => {
        const m = (window as any).__gap.map;
        const layers = [1, 2, 3, 4].map((r) => `country-labels-${r}`).filter((l) => m.getLayer(l));
        return m.queryRenderedFeatures({ layers }).map((f: any) => f.properties.name as string);
      });
    await expect.poll(names).toEqual(expect.arrayContaining(["Bolivia"]));
    // Poll the negative too: on the globe the fly-to animation + highlight filter settle a beat later.
    await expect.poll(names).not.toContain("Brazil");
    await expect(page.locator(".map-label", { hasText: "Brazil" })).toBeVisible();
  });
});

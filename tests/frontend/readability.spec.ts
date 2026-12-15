// What a page reader (screen reader, text extractor, browser agent) and a narrow screen see.
import { expect, test, type Page } from "./fixtures";

async function open(page: Page, query = "") {
  await page.goto(`/v1/${query}`);
  await expect(page.locator("body")).toHaveAttribute("data-ready", "true", { timeout: 30_000 });
}

const camera = (page: Page) => page.evaluate(() => {
  const m = (window as any).__gap.map;
  return { zoom: m.getZoom() as number, lng: m.getCenter().lng as number, lat: m.getCenter().lat as number };
});

const idle = (page: Page) => page.evaluate(() => new Promise<void>((r) => {
  const m = (window as any).__gap.map;
  if (!m.isMoving()) return r();
  m.once("moveend", () => r());
}));

test("the page guide is in the text and accessibility tree, not shown on screen", async ({ page }) => {
  await open(page);
  const guide = page.locator("#map-guide");
  await expect(guide).toHaveClass(/sr-only/);
  expect((await guide.boundingBox())!.width).toBeLessThanOrEqual(1);
  const text = await page.evaluate(() => document.body.innerText);
  for (const s of ["How to use this map", "Export: CSV and JSON", "Map layers, on the Place tab", "Ask the map: the chat"]) expect(text).toContain(s);
  await expect(page.getByRole("heading", { name: "How to use this map" })).toBeAttached();
});

test("layer checkboxes carry their dataset as value and name", async ({ page }) => {
  await open(page);
  // Exactly the dataset's name (eval 12-06e: a hidden " layer" suffix broke exact locators).
  await expect(page.getByRole("checkbox", { name: "MPA", exact: true })).toHaveAttribute("value", "wdpa-mpa");
  await page.getByRole("tab", { name: "Analysis" }).click();
  await expect(page.getByRole("checkbox", { name: "EBSA in gap view" })).toHaveAttribute("value", "ebsa");
  const values = await page.locator("#panel-place input[type=checkbox]:not(#labels-toggle):not(#multi-select), #panel-analysis input[type=checkbox]").evaluateAll((els) => els.map((e) => (e as HTMLInputElement).value));
  expect(values.length).toBeGreaterThan(3);
  expect(values).not.toContain("on");
});

test("world view: the globe fills the map, and World returns to it", async ({ page }) => {
  await open(page);
  await idle(page);
  const first = await camera(page);
  const side = await page.locator("#map").evaluate((el) => Math.min(el.clientWidth, el.clientHeight));
  // Measured on screen: the top limb is the point 90° north of the centre, over the pole.
  const diameter = await page.evaluate(() => {
    const m = (window as any).__gap.map;
    const c = m.getCenter();
    const top = m.project([c.lng + 180, 90 - c.lat]);
    return 2 * (m.project([c.lng, c.lat]).y - top.y);
  });
  expect(diameter / side).toBeGreaterThan(0.85);
  expect(diameter / side).toBeLessThan(1);
  await page.getByRole("button", { name: "Zoom in" }).click();
  await page.getByRole("button", { name: "Pan east" }).click();
  await idle(page);
  await page.getByRole("button", { name: "Reset to world view" }).click();
  await idle(page);
  const back = await camera(page);
  if (process.env.SHOT_DIR) await page.screenshot({ path: `${process.env.SHOT_DIR}/world-1440.png` });
  expect(back.zoom).toBeCloseTo(first.zoom, 1);
  expect(back.lng).toBeCloseTo(first.lng, 0);
});

for (const width of [743, 390]) {
  test(`standing notice is shown in full at ${width} px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 844 });
    await open(page);
    const note = page.getByRole("note", { name: "Important notice" });
    await expect(note).toBeVisible();
    await expect(note).toContainText("does not mean an area isn't important");
    await expect(note).toContainText("not a recommendation to protect an area");
    if (process.env.SHOT_DIR) await page.screenshot({ path: `${process.env.SHOT_DIR}/notice-${width}.png` });
  });
}

// Feedback of 20 Nov 2026: the world headline must follow the gap types on every path,
// not only on a bare-URL load. Runs on the contract mock and on the real app.
import { expect, test, type Page } from "./fixtures";

async function open(page: Page, query = "") {
  await page.goto(`/v1/${query}`);
  await expect(page.locator("body")).toHaveAttribute("data-ready", "true", { timeout: 30_000 });
}
const apiTotal = (page: Page, query: string) =>
  page.evaluate(async (q) => (await (await fetch(`/api/gaps?place_id=world&only_gaps=true&limit=1${q}`)).json()).total as number, query);
const gapsText = (n: number) => `${n.toLocaleString("en-GB")} gaps`;

/** Untick every gap type but the first; returns that type's id. */
async function keepOnlyFirstType(page: Page): Promise<string> {
  await page.locator("#tab-analysis").click();
  const boxes = page.locator("#gap-types input[name=gaptype]");
  await expect(boxes.first()).toBeVisible();
  const ids = await boxes.evaluateAll((els) => els.map((e) => (e as HTMLInputElement).value));
  test.skip(ids.length < 2, "needs two important-area types");
  for (const id of ids.slice(1)) await page.locator(`#gaptype-${id}`).uncheck();
  return ids[0];
}

test.describe("World headline follows the gap types", () => {
  test("opens from a URL with parameters (shared link / chat view)", async ({ page }) => {
    await open(page, "?layers=wdpa-mpa&panel=analysis&view=gaps");
    await expect(page.locator("#world-headline")).toBeVisible();
    await expect(page.locator("#world-headline")).toContainText(gapsText(await apiTotal(page, "")));
  });

  test("updates on a type toggle after a URL-state load", { tag: "@smoke" }, async ({ page }) => {
    await open(page, "?layers=wdpa-mpa&panel=analysis");
    const first = await keepOnlyFirstType(page);
    await expect(page.locator("#world-headline")).toContainText(gapsText(await apiTotal(page, `&dataset=${first}`)));
  });

  test("updates on a type toggle while a place is picked", async ({ page }) => {
    await open(page, "?place=world"); // "world" is a pickable place on the mock and the real app
    const first = await keepOnlyFirstType(page);
    await expect(page.locator("#world-headline")).toContainText(gapsText(await apiTotal(page, `&dataset=${first}`)));
  });
});

test.describe("One gap-type toggle, one request each", () => {
  for (const [label, query] of [["no place", ""], ["a place picked", "?place=world"]] as const) {
    test(`no API request is sent twice (${label})`, async ({ page }) => {
      await open(page, query);
      await page.locator("#tab-analysis").click();
      const boxes = page.locator("#gap-types input[name=gaptype]");
      await expect(boxes.first()).toBeVisible();
      test.skip((await boxes.count()) < 2, "needs two important-area types");
      await page.waitForLoadState("networkidle");
      const urls: string[] = [];
      page.on("request", (r) => { if (new URL(r.url()).pathname.startsWith("/api/")) urls.push(r.url()); });
      await boxes.nth(1).uncheck();
      await page.waitForLoadState("networkidle");
      await page.waitForTimeout(500);
      const dupes = urls.filter((u, i) => urls.indexOf(u) !== i);
      expect(dupes, "requests sent more than once").toEqual([]);
    });
  }
});

test.describe("Phone", () => {
  test("@mobile no on-map credits clutter; world headline is one line, clear of the zoom buttons", async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 812 });
    await open(page);
    await expect(page.locator(".maplibregl-ctrl-attrib")).toHaveCount(0);
    const hl = page.locator("#world-headline");
    await expect(hl).toContainText(/World ocean: .*, \d[\d,]* gaps/);
    if (process.env.PHONE_SHOT) await page.screenshot({ path: process.env.PHONE_SHOT }); // optional visual check
    const lineHeight = await hl.locator(".hl-text").evaluate((e) => parseFloat(getComputedStyle(e).lineHeight) || 20);
    expect((await hl.locator(".hl-text").boundingBox())!.height).toBeLessThan(lineHeight * 1.5);
    const zoom = (await page.locator("#zoom-in").boundingBox())!;
    expect((await hl.boundingBox())!.x).toBeGreaterThanOrEqual(zoom.x + zoom.width);
  });
});

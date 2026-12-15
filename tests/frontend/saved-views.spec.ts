// Saved views on /map (PT-1.1, PT-1.2): presenting two or more saved views steps through them
// and each step restores the camera the view was saved with.
// 2026-12-14: "the saved views thing isn't working when I have more than one view --
// I click next and nothing happens." Views saved from the UI usually share a place (often the
// whole ocean) and differ only by camera; an in-app update() never reads `at`, so the map stayed.
import { expect, test, type Page } from "./fixtures";

type At = [number, number, number];
const saved = (id: string, title: string, at: At) => ({
  id,
  title,
  note: "",
  place: null,
  layers: ["mpa"],
  lens: null,
  opacity: {},
  mode: "stack",
  at,
  site: null,
});
const VIEWS = [
  saved("sv-a", "Pacific overview", [-160, 0, 2]),
  saved("sv-b", "Mediterranean close-up", [18, 38, 5]),
  saved("sv-c", "Caribbean", [-75, 17, 4]),
];

const camera = (page: Page) =>
  page.evaluate(() => {
    const m = (window as unknown as { __v2: { map: import("maplibre-gl").Map } }).__v2.map;
    const c = m.getCenter();
    return { lng: c.lng, lat: c.lat, zoom: m.getZoom() };
  });

async function expectCamera(page: Page, [lng, lat, zoom]: At) {
  await expect
    .poll(async () => {
      const c = await camera(page);
      return Math.abs(c.lng - lng) < 0.5 && Math.abs(c.lat - lat) < 0.5 && Math.abs(c.zoom - zoom) < 0.1;
    })
    .toBe(true);
}

test("Next steps through two or more saved views and moves the map each time", async ({ page }) => {
  await page.addInitScript((items) => {
    localStorage.setItem("gdsc-saved-views", JSON.stringify(items));
  }, VIEWS);
  await page.goto("/map");
  await expect(page.locator("body")).toHaveAttribute("data-ready", "true", { timeout: 30_000 });

  await page.locator("#present-saved-btn").click();
  await expect(page.locator("#present-hud")).toBeVisible();
  await expect(page.locator("#present-title")).toHaveText("Pacific overview");
  await expect(page.locator("#present-step")).toHaveText("1 / 3");
  await expectCamera(page, VIEWS[0].at);

  await page.locator("#present-next").click();
  await expect(page.locator("#present-title")).toHaveText("Mediterranean close-up");
  await expect(page.locator("#present-step")).toHaveText("2 / 3");
  await expectCamera(page, VIEWS[1].at);

  await page.locator("#present-next").click();
  await expect(page.locator("#present-title")).toHaveText("Caribbean");
  await expect(page.locator("#present-next")).toBeDisabled();
  await expectCamera(page, VIEWS[2].at);

  await page.locator("#present-prev").click();
  await expect(page.locator("#present-step")).toHaveText("2 / 3");
  await expectCamera(page, VIEWS[1].at);
});

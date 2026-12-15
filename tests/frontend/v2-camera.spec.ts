// Where the v2 map points (docs/wiki/v2-app.md, "Where the map points"). The one rule:
//   the newest camera request wins (a slow lookup never moves the map after something newer,
//   and a drag cancels it); in-app moves frame box > site > place > whole ocean and never read
//   `at`; `at` is read only on a full page load and on Back/Forward, where it wins.
// 2026-12-13: "Open on Map" on Home sometimes went to the place and sometimes stayed on
// the globe. These tests slow the place and site lookups down on purpose, because the rest of
// the mock suite answers instantly and so never sees these races.
import { expect, test, type Page } from "./fixtures";

const SLOW_MS = 1500;
/** Delay GET /api/places/{id} and /api/sites/{dataset}/{id} (not the search, /api/places?q=). */
async function slowLookups(page: Page, ms = SLOW_MS, only?: RegExp) {
  await page.route(
    /\/api\/(places\/[^?/]+|sites\/[^?/]+\/[^?/]+)$/,
    async (route) => {
      // Match the decoded URL: the browser sends country%3AFJI (seen on the live site, 2026-12-13).
      if (!only || only.test(decodeURIComponent(route.request().url())))
        await new Promise((r) => setTimeout(r, ms));
      await route.continue();
    },
  );
}

async function open(page: Page, path: string) {
  await page.goto(path);
  await expect(page.locator("body")).toHaveAttribute("data-ready", "true", {
    timeout: 30_000,
  });
}

const param = (page: Page, key: string) =>
  new URL(page.url()).searchParams.get(key);

const camera = (page: Page) =>
  page.evaluate(() => {
    const m = (
      window as unknown as { __v2: { map: import("maplibre-gl").Map } }
    ).__v2.map;
    const c = m.getCenter();
    return { lng: c.lng, lat: c.lat, zoom: m.getZoom() };
  });

/** Poll until the map is centred inside the box (lng may wrap across 180°). */
async function expectCentredIn(
  page: Page,
  [w, s, e, n]: number[],
  timeout = 10_000,
) {
  await expect
    .poll(
      async () => {
        const c = await camera(page);
        const lng = ((c.lng + 540) % 360) - 180;
        const inLng =
          w <= e
            ? lng >= w - 0.5 && lng <= e + 0.5
            : lng >= w - 0.5 || lng <= e + 0.5;
        return inLng && c.lat >= s - 0.5 && c.lat <= n + 0.5;
      },
      { timeout },
    )
    .toBe(true);
}

async function dragMap(page: Page) {
  const box = (await page.locator("#map").boundingBox())!;
  const x = box.x + box.width / 2;
  const y = box.y + box.height / 2;
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x + 300, y + 100, { steps: 8 });
  await page.mouse.up();
}

async function pickPlace(page: Page, q: string) {
  await page.locator("#place-input").fill(q);
  await expect(page.locator("#place-results .place-opt").first()).toBeVisible();
  await page
    .locator("#place-results .place-opt")
    .first()
    .dispatchEvent("mousedown");
}

const SYC = [43.176, -12.757, 59.629, -0.361];
const TORRES = [142.058, -9.757, 142.85, -9.263]; // eez:21798
const FIJI = [172.765, -25.081, -176.267, -9.783];

test.describe("Where the v2 map points", () => {
  test(
    "Home 'Open on Map' frames the place after an earlier map visit moved the camera, with slow lookups",
    { tag: "@smoke" },
    async ({ page }) => {
      // The bug: the camera from the earlier visit (`at`) was cleared by the click, and that
      // change itself switched framing off, so the map stayed where it was (often the globe).
      await open(page, "/map?place=country:SYC");
      await expectCentredIn(page, SYC);
      await dragMap(page);
      await expect.poll(() => param(page, "at")).not.toBeNull();
      await slowLookups(page);
      await page
        .getByRole("navigation", { name: /main/i })
        .getByRole("link", { name: "Home" })
        .click();
      const card = page.locator('[data-teaser="torres-strait"]');
      await card.scrollIntoViewIfNeeded();
      await card.getByRole("link", { name: /Open on Map/i }).click();
      await expect.poll(() => param(page, "place")).toBe("eez:21798");
      await expectCentredIn(page, TORRES);
      expect((await camera(page)).zoom).toBeGreaterThan(5);
    },
  );

  test("a deep link with a slow place lookup frames the place and never records the start view", async ({
    page,
  }) => {
    await slowLookups(page, 2500);
    await page.goto("/map?place=country:FJI");
    // While the lookup is pending the map shows its start view (lng 10, lat 20); writing that as
    // `at` made a reload, or the boot itself, keep the Sahara instead of Fiji.
    await page.waitForTimeout(1500);
    expect(param(page, "at")).toBeNull();
    await expect(page.locator("body")).toHaveAttribute("data-ready", "true", {
      timeout: 30_000,
    });
    await expectCentredIn(page, FIJI);
  });

  test("`at` in the URL wins on a full load, and Back restores each entry's camera", async ({
    page,
  }) => {
    await open(page, "/map?place=country:SYC&at=-30.000,10.000,3.00");
    const c = await camera(page);
    expect(Math.abs(c.lng + 30)).toBeLessThan(0.1);
    expect(Math.abs(c.lat - 10)).toBeLessThan(0.1);

    await pickPlace(page, "Torres");
    await expectCentredIn(page, TORRES);
    await page.goBack();
    await expect.poll(() => param(page, "place")).toBe("country:SYC");
    await expectCentredIn(page, [-30.1, 9.9, -29.9, 10.1]);
    await page.goForward();
    await expect.poll(() => param(page, "place")).toBe("eez:21798");
    await expectCentredIn(page, TORRES);
  });

  test("a newer request beats a slow older one, and a drag cancels a pending one", async ({
    page,
  }) => {
    await open(page, "/map");
    // Only Seychelles is slow: picking it and then Torres must end on Torres, not jump back.
    await slowLookups(page, 2500, /country:SYC/);
    await pickPlace(page, "Seychelles");
    await pickPlace(page, "Torres");
    await expectCentredIn(page, TORRES);
    await page.waitForTimeout(3000);
    await expectCentredIn(page, TORRES, 1000);

    // A slow Fiji, then the user drags the map before it arrives: the user's camera stays.
    await page.unrouteAll({ behavior: "wait" });
    await slowLookups(page, 2500, /country:FJI/);
    await pickPlace(page, "Fiji");
    await dragMap(page);
    // Let MapLibre's drag inertia settle first: with a real GPU (macOS Metal) the map keeps
    // gliding ~0.8° after mouseup, which is the user's own move, not the late Fiji lookup.
    await page.waitForTimeout(1000);
    const before = await camera(page);
    await page.waitForTimeout(3500);
    const after = await camera(page);
    expect(Math.abs(after.lng - before.lng)).toBeLessThan(0.5);
    expect(Math.abs(after.lat - before.lat)).toBeLessThan(0.5);
  });

  test("a /plan 'On map' box beats the slower place lookup it triggers", async ({
    page,
  }) => {
    // Plan, chat and the game ask for the place and then for a box; before, the place lookup
    // (if slower than 50 ms) arrived last and overrode the box.
    await open(page, "/map");
    await slowLookups(page);
    // Same events /plan sends: a place change, then a v2zoom box inside it.
    await page.evaluate(() => {
      document.dispatchEvent(
        new CustomEvent("v2open", {
          detail: { place: "country:SYC", lens: null, bbox: [55, -5, 56, -4] },
        }),
      );
    });
    await expectCentredIn(page, [55, -5, 56, -4]);
    await page.waitForTimeout(SLOW_MS + 1000);
    await expectCentredIn(page, [55, -5, 56, -4], 1000);
  });
});

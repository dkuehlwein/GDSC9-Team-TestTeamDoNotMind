// Detail panel screenshots (2026-12-14: "the detail view is a mess ... make sure this
// doesn't happen again"). One picture per panel state, v1 and v2, light and dark, on the mock.
// A change to the panel's look fails here until the new pictures are approved:
//   cd tests/frontend && npx playwright test detail-panel --update-snapshots
// then look at the new PNGs in detail-panel.spec.ts-snapshots/ before committing them.
// The target shape is docs/wiki/visual-identity.md "Detail panel".
import { expect, test, type Page } from "./fixtures";

test.skip(!!process.env.BASE_URL, "screenshots are pinned to the mock data");
test.use({ viewport: { width: 1440, height: 900 } });

async function open(page: Page, url: string, scheme: "light" | "dark") {
  await page.emulateMedia({ colorScheme: scheme, reducedMotion: "reduce" });
  await page.goto(url);
  await expect(page.locator("body")).toHaveAttribute("data-ready", "true", {
    timeout: 30_000,
  });
  // No networkidle: the map keeps fetching tiles. The panel's own text settling is the signal.
  // Wait for the panel's text to stop changing (lazy sections fill in after first paint).
  let last = "";
  await expect
    .poll(
      async () => {
        const now = (await page.locator("#details").innerText()).replace(
          /…/g,
          "",
        );
        const stable = now === last && now.length > 0;
        last = now;
        return stable;
      },
      { intervals: [500, 500, 500, 1000], timeout: 15_000 },
    )
    .toBe(true);
}

/** Let the panel grow to its full content height, so the picture shows every section. */
async function shoot(page: Page, name: string) {
  await page.evaluate(() => {
    for (const q of ["#details", "#details .details-scroll"]) {
      const el = document.querySelector<HTMLElement>(q);
      if (el)
        Object.assign(el.style, {
          maxHeight: "none",
          height: "auto",
          overflow: "visible",
        });
    }
  });
  await expect(page.locator("#details")).toHaveScreenshot(`${name}.png`, {
    animations: "disabled",
    caret: "hide",
    maxDiffPixelRatio: 0.01,
  });
}

/** The largest gap site in France on the mock, as a ?site= key. */
async function gapSite(page: Page): Promise<string> {
  const res = await page.request.get("/api/gaps?place_id=country:FRA&limit=1");
  expect(res.ok()).toBeTruthy();
  return (await res.json()).sites[0].feature_id as string;
}

for (const scheme of ["light", "dark"] as const) {
  test.describe(`detail panel, ${scheme}`, () => {
    test(`v1 country @visual`, async ({ page }) => {
      await open(page, "/v1/?place=country:FRA", scheme);
      await shoot(page, `v1-country-${scheme}`);
    });

    test(`v1 site @visual`, async ({ page }) => {
      const site = await gapSite(page);
      await open(
        page,
        `/v1/?place=country:FRA&site=${encodeURIComponent(site)}`,
        scheme,
      );
      await expect(page.locator("#site-details")).toBeVisible();
      await shoot(page, `v1-site-${scheme}`);
    });

    for (const tab of ["summary", "context", "sites"]) {
      test(`v2 country ${tab} @visual`, async ({ page }) => {
        await open(page, `/map?place=country:FRA&tab=${tab}`, scheme);
        await shoot(page, `v2-country-${tab}-${scheme}`);
      });
    }

    test(`v2 site @visual`, async ({ page }) => {
      const site = await gapSite(page);
      await open(
        page,
        `/map?site=${encodeURIComponent(site)}&tab=summary`,
        scheme,
      );
      await expect(page.locator("#site-dossier")).toBeVisible();
      await shoot(page, `v2-site-${scheme}`);
    });
  });
}

// Fixes from the live check of the deploy (2026-12-06): a chat zoom to a site in another
// country must not leave the old country's stats in the details panel, and hidden help text must
// not come before the visible control in getByText("Upload") / getByText("Legend").
import { expect, test, type Page } from "./fixtures";

async function open(page: Page, query = "") {
  await page.goto(`/v1/${query}`);
  await expect(page.locator("body")).toHaveAttribute("data-ready", "true", { timeout: 30_000 });
}
const getJson = (page: Page, url: string) => page.evaluate(async (u) => (await fetch(u)).json(), url);

async function zoomToSiteByChat(page: Page, sitePlaces: { id: string; name: string }[]) {
  await open(page);
  const any = await getJson(page, "/api/sites?q=marine&dataset=wdpa-mpa&limit=1");
  const hit = any.sites[0] as { dataset: string; id: string; name: string };
  await page.route(`**/api/sites/${hit.dataset}/**`, async (route) => {
    const res = await route.fetch();
    route.fulfill({ response: res, json: { ...(await res.json()), places: sitePlaces } });
  });
  await page.route("**/api/chat", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ answer: "Done.", actions: [{ type: "move_map", site: hit }], tools: [] }),
    }),
  );
  await open(page, "?place=country:BRA&chat=1");
  await expect(page.locator('#details [data-field="name"]').first()).toHaveText("Brazil");
  const input = page.getByRole("textbox", { name: "Ask the map" });
  await input.fill(`Zoom to ${hit.name}`);
  await input.press("Enter");
  await expect(page.locator("#site-body h4").first()).toHaveText(hit.name);
}

test.describe("chat zoom to a site", () => {
  test("a site outside the selection drops the old country's stats", async ({ page }) => {
    await zoomToSiteByChat(page, []);
    await expect.poll(() => new URL(page.url()).searchParams.get("place")).toBeNull();
    await expect(page.locator('#details [data-field="name"]', { hasText: "Brazil" })).toHaveCount(0);
    await expect(page.locator("#site-details")).toBeVisible();
  });

  test("a site inside the selected country keeps the selection", async ({ page }) => {
    await zoomToSiteByChat(page, [{ id: "country:BRA", name: "Brazil" }]);
    expect(new URL(page.url()).searchParams.get("place")).toBe("country:BRA");
    await expect(page.locator('#details [data-field="name"]').first()).toHaveText("Brazil");
  });
});

test.describe("hidden text does not shadow controls", () => {
  // "Upload" is clicked by text in eval-criteria.spec.ts (filter-applies-to-uploaded-data).
  for (const word of ["Legend"]) {
    test(`getByText("${word}").first() is visible`, { tag: "@smoke" }, async ({ page }) => {
      await open(page);
      await expect(page.getByText(word).first()).toBeVisible();
    });
  }
});

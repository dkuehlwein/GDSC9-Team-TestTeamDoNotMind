// Feedback of 14 Nov 2026 (afternoon): gap analysis bugs and UI issues. One test per item.
// Runs on the contract mock and on the real app; tests that need IMMA skip on the mock.
import { expect, test, type Page } from "./fixtures";

async function open(page: Page, query = "") {
  await page.goto(`/v1/${query}`);
  await expect(page.locator("body")).toHaveAttribute("data-ready", "true", { timeout: 30_000 });
}
const real = !!process.env.EXPECT_PMTILES;
const apiJson = (page: Page, path: string) =>
  page.evaluate(async (p) => (await fetch(p, { headers: { Accept: "application/json" } })).json(), path);

test.describe("Gap analysis", () => {
  test("world headline shows the API total, not the length of one page", { tag: "@smoke" }, async ({ page }) => {
    await open(page);
    const body = await apiJson(page, "/api/gaps?place_id=world&only_gaps=true&limit=1");
    await expect(page.locator("#world-headline")).toContainText(`${body.total.toLocaleString("en-GB")} gaps`);
  });

  test("the gaps list asks for the ticked datasets and lists IMMA gaps", async ({ page }) => {
    test.skip(!real, "the contract mock has no IMMA layer");
    const reqP = page.waitForRequest((r) => r.url().includes("/api/gaps") && r.url().includes("south-atlantic"));
    await open(page, "?place=iho:south-atlantic-ocean&gaptypes=imma&cat=important");
    const req = await reqP;
    expect(new URL(req.url()).searchParams.get("dataset")).toBe("imma");
    const rows = page.locator("#gaps-details .gap-meta");
    await expect(rows.first()).toBeAttached();
    expect(await rows.allTextContents()).toEqual(expect.arrayContaining([expect.stringMatching(/^IMMA/)]));
    for (const t of await rows.allTextContents()) expect(t).toMatch(/^IMMA/);
  });

  test("gaps heading counts all gaps (API total)", async ({ page }) => {
    await open(page, "?place=world");
    const body = await apiJson(page, "/api/gaps?place_id=world&only_gaps=true&limit=1");
    await expect(page.locator("#gaps-heading")).toHaveText(`Gaps (${body.total.toLocaleString("en-GB")})`);
  });

  test("a sliver of protection still counts as a gap", async ({ page }) => {
    await open(page);
    const rule = await page.evaluate(async () => {
      // Gaps sort by share, so slivers come after every 0% site: read all pages.
      const shares: number[] = [];
      let rule = "", offset: number | null = 0;
      while (offset !== null) {
        const b = await (await fetch(`/api/gaps?place_id=world&only_gaps=true&limit=500&offset=${offset}`)).json();
        rule = b.gap_rule;
        shares.push(...(b.sites ?? []).map((s: { protected_share?: number }) => s.protected_share ?? 0));
        offset = b.next_offset ?? null;
      }
      return { rule, shares };
    });
    expect(rule.rule).toBe("protected_share < 0.001");
    for (const s of rule.shares) expect(s).toBeLessThan(0.001);
    if (real) expect(rule.shares.some((s: number) => s > 0)).toBe(true); // slivers are now listed
  });

  test("gap view + a type left out of the gap analysis: no map error, its gaps hidden", async ({ page }) => {
    const errors: string[] = [];
    page.on("console", (m) => { if (m.type() === "error") errors.push(m.text()); });
    page.on("pageerror", (e) => errors.push(e.message));
    await open(page, "?cat=important&view=gaps");
    // Listen before the change: a separate wait could miss an idle that already fired.
    await page.evaluate(() => new Promise((r) => {
      const g = (window as any).__gap;
      g.map.once("idle", r);
      g.mapView.setGapView(0.3, new Set(["imma"]));
      g.map.triggerRepaint();
    }));
    expect(errors.filter((e) => /filter/i.test(e))).toEqual([]);
    const n = await page.evaluate(() => (window as any).__gap.map.queryRenderedFeatures({ layers: ["gap-ebsa-fill"] }).length);
    expect(n).toBe(0);
  });
});

test.describe("UI", () => {
  test("sites in view drops EBSA as soon as EBSA is hidden", async ({ page }) => {
    // view=off: with a gap view on, EBSA gaps stay on the map (and in the list) by design.
    await open(page, "?layers=ebsa&place=world&view=off");
    const siv = page.locator("#sites-in-view");
    await expect(siv.locator('.siv-row[data-dataset="ebsa"]').first()).toBeAttached({ timeout: 15_000 });
    await page.locator("#layer-ebsa").uncheck(); // Map layers: on the Place tab
    await expect(page.locator('#sites-in-view-block .siv-row[data-dataset="ebsa"]')).toHaveCount(0);
  });

  test("a site opened from a link and then clicked on the map shows one card", async ({ page }) => {
    await open(page, "?cat=important");
    const gap = await page.evaluate(async () => {
      const b = await (await fetch("/api/gaps?place_id=world&only_gaps=true&limit=1")).json();
      const g = (b.sites ?? [])[0];
      return g ? { dataset: g.dataset_id, id: String(g.feature_id), name: g.name } : null;
    });
    test.skip(!gap, "no gaps in this backend");
    await open(page, `?cat=important&site=${gap!.dataset}:${gap!.id}`);
    await expect(page.locator("#site-details .site-card")).toHaveCount(1);
    // Click the middle of the map (the site was fitted into view) and expect still one section.
    const box = (await page.locator("#map").boundingBox())!;
    await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2);
    await page.waitForTimeout(300);
    await expect(page.locator("#feature-details")).toHaveCount(0);
    await expect(page.locator("#site-details")).toHaveCount(1);
  });

  test("the site card uses the strip width (no wrapped name next to blank space)", async ({ page }) => {
    const gap = await (async () => {
      await open(page);
      return page.evaluate(async () => {
        const b = await (await fetch("/api/gaps?place_id=world&only_gaps=true&limit=1")).json();
        const g = (b.sites ?? [])[0];
        return g ? { dataset: g.dataset_id, id: String(g.feature_id) } : null;
      });
    })();
    test.skip(!gap, "no gaps in this backend");
    await open(page, `?site=${gap!.dataset}:${gap!.id}`);
    const card = (await page.locator("#site-details .site-card").boundingBox())!;
    const strip = (await page.locator("#details").boundingBox())!;
    expect(card.width).toBeGreaterThan(strip.width * 0.8);
    // And the map keeps most of the height.
    const map = (await page.locator("#map").boundingBox())!;
    expect(map.height).toBeGreaterThan(900 * 0.55);
  });

  test("search: Enter closes the list; long names never scroll sideways", async ({ page }) => {
    await open(page);
    const input = page.locator("#search");
    await input.fill("Island");
    await expect(page.locator("#search-results")).toHaveClass(/is-open/);
    const overflow = await page.locator("#search-results").evaluate((el) => el.scrollWidth - el.clientWidth);
    expect(overflow).toBeLessThanOrEqual(0);
    for (const add of await page.locator("#search-results .btn-small").all()) {
      const b = (await add.boundingBox())!;
      const list = (await page.locator("#search-results").boundingBox())!;
      expect(b.x + b.width).toBeLessThanOrEqual(list.x + list.width + 1);
    }
    await input.fill("France");
    await input.press("Enter");
    await expect(page.locator('[data-field="name"]')).toHaveText(/France/);
    await page.waitForTimeout(400); // longer than the search debounce
    await expect(page.locator("#search-results")).not.toHaveClass(/is-open/);
  });

  test("territories toggle and wording only for countries with territories", async ({ page }) => {
    await open(page, "?place=country:DEU");
    const scope = page.locator('#details [data-field="scope"]');
    await expect(scope).toContainText(/sea area/);
    await expect(scope).not.toContainText(/overseas|mainland/);
    await expect(page.getByRole("checkbox", { name: "Include overseas territories" })).toHaveCount(0);
    // Small areas keep their km² rather than "0.1 M km²".
    await expect(scope).not.toContainText(/\b0\.\d M km²/);

    await open(page, "?place=country:FRA");
    await expect(scope).toContainText("incl. overseas territories");
    const withText = await scope.locator(".scope-summary").textContent();
    await page.getByRole("checkbox", { name: "Include overseas territories" }).uncheck();
    await expect(scope).toContainText("mainland only");
    const without = await scope.locator(".scope-summary").textContent();
    const n = (t: string | null) => Number((t ?? "").match(/Includes (\d+)/)?.[1]);
    expect(n(without)).toBeLessThan(n(withText));
  });

  test("important-area colours: the dataset swatch is not the gap orange; gaps are the view's colour", async ({ page }) => {
    await open(page, "?cat=important");
    const sw = await page.locator('.layer-row[data-dataset="ebsa"] .layer-line .swatch').evaluate((el) => getComputedStyle(el).backgroundColor);
    expect(sw).not.toBe("rgb(226, 86, 43)");
    const gapSw = await page.locator('[data-view="gaps"] .swatch').evaluate((el) => getComputedStyle(el).backgroundColor);
    expect(gapSw).toBe("rgb(226, 86, 43)");
    const legend = page.getByRole("list", { name: "Map legend", exact: true });
    await expect(legend).toContainText("EBSA");
    await expect(legend).toContainText("Gap: no overlap (under 0.1% protected)");
    if (real) await expect(legend).toContainText("IMMA");
  });
});

test.describe("Mobile", () => {
  test("legend starts folded and never covers the zoom buttons @mobile", async ({ page }) => {
    await open(page, "?cat=protected,important");
    const legend = page.locator("#map-legend");
    await expect(legend).not.toHaveAttribute("open", "");
    await legend.locator("summary").click();
    const l = (await legend.boundingBox())!;
    const z = (await page.locator(".map-controls .zoom").boundingBox())!;
    expect(l.y).toBeGreaterThanOrEqual(z.y + z.height);
  });
});

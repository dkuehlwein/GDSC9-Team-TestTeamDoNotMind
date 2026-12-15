// Partner theme 3, comparing and prioritizing countries (docs/wiki/partner-themes.md PT-3):
// the "Against the 30% goal" card in /map country details, the one-click "Compare with
// neighbours" (/plan?view=compare&place=...), the /plan "Only in a country" filter and the
// classic /v1/ link to it, at the end of the "Well protected … types overlap" row (no new line).
// Runs against the contract mock (frontend/mock/v2.ts) and the real app (same neighbours).
import { expect, test, type Page } from "./fixtures";

async function open(page: Page, path: string) {
  await page.goto(path);
  await expect(page.locator("body")).toHaveAttribute("data-ready", "true", {
    timeout: 30_000,
  });
}

test.describe("countries (partner theme 3)", () => {
  test("country details: distance to 30%, what holds it back, links to /plan", async ({
    page,
  }) => {
    await open(page, "/map?place=country:FRA");
    const card = page.locator("#country-drivers");
    await expect(
      card.getByRole("heading", { name: "Against the 30% goal" }),
    ).toBeVisible({ timeout: 20_000 });
    await expect(card.locator('[data-target^="All protection"]')).toContainText(
      /points to go|goal met/,
    );
    // Screening checks under our own thresholds (scientific remediation 2026-12-15, WP4): the
    // heading says whose thresholds they are, the pills are neutral and the "not an official
    // assessment" note sits next to the heading (it was "What holds France back" with red/green).
    await expect(
      card.getByRole("heading", { name: "Screening checks (our thresholds)" }),
    ).toBeVisible();
    await expect(card.locator('[data-field="drivers-note"]')).toContainText(
      /not an official assessment/,
    );
    await expect(card.locator(".driver .pill-gap, .driver .pill-available")).toHaveCount(0);
    await expect(card).not.toContainText(/Holds back|Above threshold|Below threshold/);
    await expect(card.locator('[data-factor="weak_rule_of_law"] strong')).toHaveText("Rule of law");
    // Six checks, each with its rule; no score anywhere.
    await expect(card.locator(".driver")).toHaveCount(6);
    await expect(card.locator(".driver").first()).toContainText("Rule:");
    await expect(card).not.toContainText(/score:/i);
    await expect(card.locator("#focus-plan-btn")).toHaveAttribute(
      "href",
      "/plan?view=sites&place=country%3AFRA",
    );
    // Says what it opens, so it does not read like "What holds France back" again.
    await expect(card.locator("#focus-plan-btn")).toHaveText(
      "Rank protection gaps in France",
    );
    // Both buttons fit on one row at 1920 px.
    const [a, b] = await Promise.all([
      card.locator("#compare-neighbours-btn").boundingBox(),
      card.locator("#focus-plan-btn").boundingBox(),
    ]);
    expect(Math.abs(a!.y - b!.y)).toBeLessThan(2);

    await card.locator("#compare-neighbours-btn").click();
    await expect.poll(() => new URL(page.url()).pathname).toBe("/plan");
    expect(new URL(page.url()).searchParams.get("view")).toBe("compare");
    const table = page.locator("#compare-table");
    await expect(table).toBeVisible({ timeout: 20_000 });
    for (const n of ["France", "United Kingdom", "Spain", "Italy"])
      await expect(table.getByRole("rowheader", { name: n })).toBeVisible();
    await expect(page.locator("#compare-note")).toContainText(
      "whose waters touch",
    );
    await expect(
      table.getByRole("button", { name: /Still to protect for 30%/ }),
    ).toBeVisible();
  });

  test("/plan?place= limits the leaderboard and the chip clears it", async ({
    page,
  }) => {
    await open(page, "/plan?place=country:FRA");
    const chip = page.locator(
      '#plan-place-filter .chip-filter[data-place="country:FRA"]',
    );
    await expect(chip).toContainText("France");
    await expect(page.locator("#plan-neighbours-btn")).toBeVisible();
    await chip.getByRole("button", { name: /Rank everywhere again/ }).click();
    await expect
      .poll(() => new URL(page.url()).searchParams.get("place"))
      .toBeNull();
    await expect(page.locator("#pf-place")).toBeVisible();
  });

  test("/plan: the place filter shares one row with the other filters; the neighbour jump lands on the table", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await open(page, "/plan");
    const place = page.locator("#pf-place");
    const search = page.locator("#pf-q");
    await expect(place).toBeVisible();
    await expect(search).toBeVisible();
    const [a, b] = [await place.boundingBox(), await search.boundingBox()];
    expect(Math.abs(a!.y - b!.y)).toBeLessThan(4); // same line (2026-12-14)

    await open(page, "/plan?place=country:FRA");
    await page.locator("#plan-neighbours-btn").click();
    await expect(page.locator("#compare-table")).toBeVisible({
      timeout: 20_000,
    });
    // The jump waits for the table and the leaderboard, so the section ends near the top.
    await expect
      .poll(
        async () => (await page.locator("#plan-compare-wrap").boundingBox())!.y,
        { timeout: 5_000 },
      )
      .toBeLessThan(200);
  });

  test("Compare with neighbours from the map keeps the top bar on screen", async ({
    page,
  }) => {
    // The jump used scrollIntoView, which also scrolled the overflow: hidden document and hid the
    // top bar (2026-12-14). Check it with and without a saved shortlist (sticky gauge).
    await page.setViewportSize({ width: 1440, height: 900 });
    for (const saved of [false, true]) {
      await page.goto("/map?place=country:FRA");
      await page.evaluate((s) => {
        if (s)
          localStorage.setItem(
            "gdsc-shortlist",
            JSON.stringify({ short: ["ebsa:WC_13"], scope: null }),
          );
        else localStorage.removeItem("gdsc-shortlist");
      }, saved);
      await open(page, "/map?place=country:FRA");
      await page.locator("#compare-neighbours-btn").click();
      await expect(page.locator("#compare-table")).toBeVisible({
        timeout: 20_000,
      });
      await page.waitForTimeout(1_000); // let the smooth scroll finish
      expect(
        await page.evaluate(() => document.documentElement.scrollTop),
      ).toBe(0);
      expect((await page.locator(".topbar").boundingBox())!.y).toBe(0);
      const y = (await page.locator("#plan-compare-wrap").boundingBox())!.y;
      expect(y).toBeLessThan(saved ? 400 : 200);
    }
  });

  test("classic /v1/: one country shows Compare with neighbours at the end of the results row, no new line", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/v1/?place=country:FRA");
    await expect(page.locator("body")).toHaveAttribute("data-ready", "true", {
      timeout: 30_000,
    });
    const link = page.locator("#v2-neighbours-link");
    await expect(link).toHaveAttribute(
      "href",
      "/plan?view=compare&place=country%3AFRA",
    );
    await expect(link).toHaveAttribute("target", "_blank");
    // Last in the row and on the same line as the Well protected text.
    const slot = page.locator("#site-levels-slot");
    await expect(slot.locator(":scope > *").last()).toHaveId(
      "v2-neighbours-line",
    );
    const well = await page.locator("#well-protected-line").boundingBox();
    const box = await link.boundingBox();
    expect(
      Math.abs(well!.y + well!.height / 2 - (box!.y + box!.height / 2)),
    ).toBeLessThan(4);

    // Several places: no link (v1's own "Compare (n)" table is the comparison then).
    await page.goto("/v1/?place=country:FRA,country:ESP");
    await expect(page.locator("body")).toHaveAttribute("data-ready", "true", {
      timeout: 30_000,
    });
    await expect(page.locator("#well-protected-line")).toBeVisible();
    await expect(link).toHaveCount(0);
  });

  // 2026-12-14: "when I enter a country, nothing happens". Enter in the field was ignored,
  // and a name the index only knows as a near match (French "Espagne", a typo) listed nothing.
  test("/plan compare: typing a country and pressing Enter adds it", async ({
    page,
  }) => {
    await open(page, "/plan");
    await page.locator("#plan-compare-wrap summary").click();
    const rows = page.locator("#compare-table tbody th");
    await expect(rows.first()).toBeVisible();
    const input = page.locator("#cmp-add");
    await input.fill("Chile");
    await input.press("Enter");
    await expect(rows.filter({ hasText: /^Chile$/ })).toHaveCount(1);
    await expect(page.locator("#cmp-add")).toHaveValue("");

    await page.locator("#cmp-add").fill("Espagne");
    await expect(page.locator(".cmp-add .place-opt").first()).toHaveText(
      "Spain",
    );
    await page.locator("#cmp-add").press("Enter");
    await expect(rows.filter({ hasText: /^Spain$/ })).toHaveCount(1);
  });

  // 2026-12-14 (again): "If I add Germany, nothing happens". It was added, but as the
  // 10th row, below the screen at 1920x1080. A new place now goes to the top, is marked and named.
  test("/plan compare: an added country shows at the top, on screen", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1920, height: 1080 });
    await open(page, "/plan");
    await page.locator("#plan-compare-wrap summary").click();
    const rows = page.locator("#compare-table tbody tr");
    await expect(rows.first()).toBeVisible();
    const before = await rows.count();
    await page.locator("#cmp-add").fill("Germany");
    await page.locator(".cmp-add .place-opt", { hasText: /^Germany$/ }).click();
    await expect(rows).toHaveCount(before + 1);
    const first = rows.first();
    await expect(first.locator("th")).toHaveText("Germany");
    await expect(first).toHaveClass(/is-new/);
    await expect(first).toBeInViewport();
    await expect(page.locator("#compare-note")).toHaveText(
      "Added Germany at the top of the table.",
    );
    await expect(page.locator("#cmp-add")).toBeFocused();

    // Adding it again does not duplicate the row and says why.
    await page.locator("#cmp-add").fill("Germany");
    await page.locator("#cmp-add").press("Enter");
    await expect(page.locator("#compare-note")).toHaveText(
      "Germany is already in the table.",
    );
    await expect(rows).toHaveCount(before + 1);
  });

  test("/plan Only in: Enter on a typed country picks it", async ({ page }) => {
    await open(page, "/plan");
    const input = page.locator("#pf-place");
    await input.fill("Senegal");
    await input.press("Enter");
    await expect
      .poll(() => new URL(page.url()).searchParams.get("place"))
      .toBe("country:SEN");
    await expect(page.locator("#plan-neighbours-btn")).toBeVisible();
  });

  // Package 6 (v2-workflow-review §11): strict protection and wildlife areas covered beside the
  // designated share, sortable, missing values last and never 0, and the table still fits.
  test("/plan compare: strict and wildlife-area columns sort, keep missing last and fit 1920 and 1280", async ({
    page,
  }) => {
    for (const [width, height] of [
      [1920, 1080],
      [1280, 800],
    ]) {
      await page.setViewportSize({ width, height });
      await open(page, "/plan");
      await page.locator("#plan-compare-wrap summary").click();
      const table = page.locator("#compare-table");
      await expect(table.locator("tbody tr").first()).toBeVisible({
        timeout: 20_000,
      });
      const overflow = await page
        .locator("#prio-compare .table-wrap")
        .evaluate((el) => el.scrollWidth - el.clientWidth);
      expect(
        overflow,
        `sideways scroll at ${width}x${height}`,
      ).toBeLessThanOrEqual(0);
    }
    const table = page.locator("#compare-table");
    const strictTh = table.locator(
      'th:has([data-sort-col="pct_highly_protected"])',
    );
    await expect(strictTh).toContainText("Strictly protected (MPAtlas)");
    await expect(strictTh).toContainText("Fully or highly protected");
    await expect(
      table.locator('th:has([data-sort-col="pct_important_protected"])'),
    ).toContainText("Wildlife areas covered");
    await expect(
      table.getByRole("button", { name: /Still to protect for 30%/ }),
    ).toBeVisible();

    const heads = await table.locator("thead th").allTextContents();
    for (const col of ["pct_highly_protected", "pct_important_protected"]) {
      const idx =
        (await table
          .locator("thead th")
          .evaluateAll(
            (ths, c) =>
              ths.findIndex((th) => th.querySelector(`[data-sort-col="${c}"]`)),
            col,
          )) + 1;
      expect(idx, `${col} in ${heads.join(" | ")}`).toBeGreaterThan(1);
      const btn = table.locator(`[data-sort-col="${col}"]`);
      const cells = table.locator(`tbody tr > :nth-child(${idx})`);
      for (const dir of ["descending", "ascending"] as const) {
        await btn.click();
        await expect(
          table.locator(`th:has([data-sort-col="${col}"])`),
        ).toHaveAttribute("aria-sort", dir);
        const vals = await cells.allTextContents();
        const nums = vals
          .filter((t) => t.includes("%") && !/^\D*$/.test(t))
          .map((t) => parseFloat(t.replace(/^</, "")));
        expect(nums).toEqual(
          [...nums].sort((a, b) => (dir === "descending" ? b - a : a - b)),
        );
        // A missing value is a status pill, never 0, and sorts after every number.
        const firstMissing = vals.findIndex((t) => !/\d/.test(t));
        if (firstMissing !== -1)
          expect(vals.slice(firstMissing).every((t) => !/\d/.test(t))).toBe(
            true,
          );
      }
    }

    // Both are measures in the scatter too.
    for (const sel of ["#ax-x", "#ax-y"])
      for (const v of ["pct_highly_protected", "pct_important_protected"])
        await expect(page.locator(`${sel} option[value="${v}"]`)).toHaveCount(
          1,
        );
    await page.locator("#ax-x").selectOption("pct_highly_protected");
    await expect(page.locator("svg.scatter")).toHaveAttribute(
      "aria-label",
      /against Strictly protected \(MPAtlas\)/,
    );
  });

  // Package 4 (WWF office hours 2026-11-26 [Official]): descriptive screening, not advice.
  test("/plan reads as a screen of global data, not a recommendation", async ({
    page,
  }) => {
    await open(page, "/plan");
    await expect(
      page.getByRole("heading", {
        level: 1,
        name: "Which areas deserve a closer look?",
      }),
    ).toBeVisible();
    await expect(page.locator("#plan-screen-note")).toHaveText(
      "A first screen of global data to choose what to investigate, not advice to protect a site.",
    );
    const board = page.locator("#priorities-table");
    await expect(board.locator("tbody tr").first()).toBeVisible();
    await expect(board.locator("thead th").first()).toHaveText(
      "Screening rank",
    );
    await expect(page.locator("#page-plan")).not.toContainText(
      /Where should new ocean protection go|Top pick|Priority Leaderboard/,
    );
    const badge = board.locator(".badge-top-pick").first();
    if (await badge.count()) {
      await expect(badge).toHaveText("High under every strategy");
      await expect(badge).toHaveAttribute("title", /Stays near the top/);
    }
  });
});

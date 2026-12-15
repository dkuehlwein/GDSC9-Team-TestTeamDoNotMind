// Package 5 (docs/wiki/v2-workflow-review.md §11), partner theme 2: protection over the years in
// the /map Summary of a country, territory or EEZ, under "Against the 30% goal". The same chart
// component as Home (progress-chart.ts), with the pace in km² a year instead of "N times
// faster", 30% named as the global benchmark, strict hidden where not assessed, the release-year
// jump marked, and today's figure drawn apart from the reconstructed years.
// Runs against the contract mock (frontend/mock/v2.ts: country:PRT is Portugal-like).
import { expect, test, type Page } from "./fixtures";

async function open(page: Page, path: string) {
  await page.goto(path);
  await expect(page.locator("body")).toHaveAttribute("data-ready", "true", {
    timeout: 30_000,
  });
}

test.describe("country progress (package 5)", () => {
  test("Portugal: chart, km² pace, no multiplier, release-year jump, benchmark", async ({
    page,
  }) => {
    await open(page, "/map?place=country:PRT");
    const card = page.locator("#country-drivers");
    const prog = card.locator("#place-progress");
    await expect(prog.locator("svg.progress-svg")).toBeVisible({
      timeout: 20_000,
    });
    // Under "Against the 30% goal": the distance rows first, then the chart, then the checks.
    await expect(card.locator(".target-list")).toBeVisible();
    const order = await card.evaluate((el) =>
      [".target-list", "#place-progress", ".driver-box"].map((s) => {
        const n = el.querySelector(s)!;
        return Array.from(el.querySelectorAll("*")).indexOf(n);
      }),
    );
    expect(order[0]).toBeLessThan(order[1]);
    expect(order[1]).toBeLessThan(order[2]);

    await expect(prog.locator(".pc-goal")).toHaveCount(1);
    await expect(prog.locator(".pc-needed")).toHaveCount(1);
    await expect(prog).toContainText(/30% global benchmark by 2030/);
    // Today's figure is a bar per series, apart from the reconstructed areas.
    await expect(prog.locator(".pc-bar")).toHaveCount(2);
    await expect(prog.locator(".pc-recon")).toHaveCount(2);
    // The strict series jumps in the release year: marked, and out of the recent pace.
    await expect(prog.locator(".pc-since")).toHaveCount(1);
    await expect(prog.locator(".progress-keys")).toContainText(
      /After \d{4}: not in the recent pace/,
    );
    const summary = prog.locator("#place-progress-summary");
    await expect(summary).toContainText(
      /\d+\.\d% designated · \d+\.\d points \([\d,.]+K?M? km²\) to 30%\./,
    );
    await expect(summary).toContainText(
      /Recent growth \(\d{4}–\d{4}\) about [\d,.]+ km² a year; 30% by 2030 would need about [\d,.]+ km² a year\./,
    );
    await expect(summary).toContainText(
      /After \d{4}: \+[\d.]+ points confirmed fully or highly protected \([\d,.]+ km²\), not in the recent pace\./,
    );
    await expect(prog).not.toContainText(/times faster|×/);
    await expect(prog.locator('[data-field="benchmark"]')).toContainText(
      "30% by 2030 is the global benchmark",
    );
    // Caveats in the "About these numbers" disclosure, with the benchmark one from the API.
    await prog.locator(".progress-notes summary").click();
    await expect(prog.locator(".progress-notes")).toContainText(
      "not as a binding target for this place's own waters",
    );
    await expect(prog.locator(".progress-table tbody tr").last()).toContainText(
      /Today \(\d{4}\)/,
    );
  });

  test("strict not assessed: no strict area, said in the legend and the table", async ({
    page,
  }) => {
    await page.route("**/api/v2/progress?*", async (route) => {
      const res = await route.fetch();
      const body = await res.json();
      for (const s of body.series)
        if (s.group === "highly")
          Object.assign(s, {
            status: "not_assessed",
            today: null,
            points: [],
            no_year_share: null,
            pace: null,
          });
      await route.fulfill({ response: res, json: body });
    });
    await open(page, "/map?place=country:PRT");
    const prog = page.locator("#place-progress");
    await expect(prog.locator("svg.progress-svg")).toBeVisible({
      timeout: 20_000,
    });
    await expect(prog.locator(".pc-area.pc-strong")).toHaveCount(0);
    await expect(prog.locator(".pc-bar")).toHaveCount(1);
    await expect(prog.locator('[data-series="highly"]')).toContainText(
      "Not assessed",
    );
    await expect(prog.locator("#place-progress-summary")).toContainText(
      "Confirmed fully or highly protected: not assessed here.",
    );
    await expect(
      prog.locator(".progress-table tbody tr").first(),
    ).toContainText("Not assessed");
  });

  test("loads on its own: the Summary figures do not wait for the chart", async ({
    page,
  }) => {
    let release: () => void = () => {};
    const held = new Promise<void>((r) => (release = r));
    await page.route("**/api/v2/progress?*", async (route) => {
      await held;
      await route.continue();
    });
    await open(page, "/map?place=country:PRT");
    await expect(page.locator("#country-drivers .target-list")).toBeVisible({
      timeout: 20_000,
    });
    await expect(page.locator(".stat").first()).toBeVisible();
    await expect(page.locator("#place-progress")).toHaveCount(0);
    release();
    await expect(page.locator("#place-progress svg")).toBeVisible();
  });

  test("prints with the Summary", async ({ page }) => {
    await open(page, "/map?place=country:PRT");
    await expect(page.locator("#place-progress svg")).toBeVisible({
      timeout: 20_000,
    });
    await page.emulateMedia({ media: "print" });
    await expect(
      page.locator("#place-progress svg.progress-svg"),
    ).toBeVisible();
    await expect(page.locator("#place-progress-summary")).toBeVisible();
    await expect(page.locator("#country-drivers .row-actions")).toBeHidden();
    await expect(page.locator("#details-body .brief-cite")).toContainText("/methods");
    await expect(page.locator("#details-body .brief-cite")).toContainText(/\d{4}-\d{2}-\d{2}/);
    const box = (await page.locator("#place-progress svg").boundingBox())!;
    expect(box.width).toBeGreaterThan(300);
  });

  test("in French", async ({ page }) => {
    await open(page, "/map?place=country:PRT&lang=fr");
    const prog = page.locator("#place-progress");
    await expect(prog.locator("svg.progress-svg")).toBeVisible({
      timeout: 20_000,
    });
    await expect(prog).toContainText("La protection au fil des ans");
    const summary = prog.locator("#place-progress-summary");
    await expect(summary).toContainText(/désigné · \d+,\d points/);
    await expect(summary).toContainText(
      /km² par an\s*;\s*30\s*% d’ici 2030 demanderait environ/,
    );
    await expect(prog.locator('[data-field="benchmark"]')).toContainText(
      "référence mondiale",
    );
    await expect(prog).not.toContainText(
      /Recent growth|designated|not in the recent pace|Today's figure/,
    );
  });
});

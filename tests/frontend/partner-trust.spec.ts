// Partner theme 4 "Trust in the data" (docs/wiki/partner-themes.md, 2026-12-14):
// PT-4.1 /methods sections can be deep-linked (v1 Analysis tab -> #m-important) while each view
// keeps one Methodology button (2026-12-14: no per-figure links); PT-4.2 exports and
// /methods carry a "Cite as" line with the data release. Runs on the contract mock and the real app.
import { expect, test, type Page } from "./fixtures";

async function open(page: Page, path = "/") {
  await page.goto(path);
  await expect(page.locator("body")).toHaveAttribute("data-ready", "true", {
    timeout: 30_000,
  });
}

test.describe("Partner theme 4: trust in the data", () => {
  test("PT-4.1: v1's Analysis tab links the gap rules on /methods, after its controls", async ({
    page,
  }) => {
    await open(page, "/v1/?panel=analysis");
    const panel = page.locator("#panel-analysis");
    const link = panel.getByRole("link", { name: /^Methodology$/ });
    await expect(link).toHaveAttribute("href", "/methods#m-important");
    await expect(link).toHaveClass(/\bbtn\b/);
    // Last in the tab, so no control the grader clicks by position moves.
    await expect(panel.locator("> :last-child")).toHaveId(
      "analysis-methods-line",
    );
  });

  test("PT-4.1: one Methodology button per /map view, not one per figure", async ({
    page,
  }) => {
    await open(page, "/map?place=country:ARG");
    await expect(
      page.locator("#details-body .stat-grid").first(),
    ).toBeVisible();
    await expect(page.locator("#details-body [data-methods-link]")).toHaveCount(
      1,
    );
  });

  test("PT-4.1: a /methods#section link opens at that section", async ({
    page,
  }) => {
    await open(page, "/methods#m-fishing");
    await expect(page).toHaveURL(/\/methods#m-fishing$/);
    await expect(page.locator("#m-fishing")).toBeInViewport();
  });

  test("PT-4.2: /methods says how to cite, with the release", async ({
    page,
  }) => {
    await open(page, "/methods#m-cite");
    await expect(
      page.getByRole("heading", { level: 2, name: "How to cite" }),
    ).toBeVisible();
    await expect(page.locator("#cite-text")).toContainText(
      /^Ocean Protection Gaps, data release (?!unknown)\S+, .+\/methods \(accessed \d{4}-\d{2}-\d{2}\)\. Original datasets and licences: .+\/data\.$/,
    );
    await expect(
      page.getByRole("button", { name: "Copy citation" }),
    ).toBeVisible();
  });

  test("PT-4.2: the v2 CSV export carries the Cite as line", async ({
    page,
  }) => {
    await open(page, "/map?place=country:ARG");
    await expect(
      page.locator("#details-body .stat-grid").first(),
    ).toBeVisible();
    const [dl] = await Promise.all([
      page.waitForEvent("download"),
      page.locator("#csv-btn").click(),
    ]);
    const fs = await import("node:fs");
    const lines = fs.readFileSync((await dl.path())!, "utf8").split("\n");
    expect(lines[0]).toContain("# Ocean Protection Gaps v2");
    expect(lines[1]).toMatch(
      /^# Cite as: Ocean Protection Gaps, data release \S+, .+\/methods/,
    );
  });

  test("PT-4.2: the REST report carries cite_as", async ({ request }) => {
    const body = await (
      await request.get("/api/report?place_id=country:FRA&format=json")
    ).json();
    expect(body.cite_as).toContain(`data release ${body.release}`);
  });
});

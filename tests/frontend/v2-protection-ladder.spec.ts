// Scientific remediation 2026-12-15, work packages 3 and 4 (docs/wiki/v2-app.md "Protection
// ladder"): one denominator everywhere in v2. The /map Summary and the Methodology show the protection
// ladder from pct_highly_protected `breakdown` (the steps add up to 100% of the sea area); Portugal
// names the strict area MPAtlas records outside the WDPA as a source difference; Germany never shows
// a bare 0% where area is unresolved; the CSV carries numerator, denominator, coverage and the cells;
// Home counts come from the API. Expected numbers are read from the API in the test, never typed,
// so the same checks hold on the mock (frontend/mock/server.ts fixtures) and on a real release.
import { expect, test, type Page } from "./fixtures";

async function open(page: Page, path: string) {
  await page.goto(path);
  await expect(page.locator("body")).toHaveAttribute("data-ready", "true", {
    timeout: 30_000,
  });
}

type Ind = {
  indicator: string;
  value: number | null;
  status: string;
  numerator_km2: number | null;
  denominator_km2: number | null;
  data_coverage: number | null;
  unresolved_km2?: number | null;
  breakdown?: Record<string, number> | null;
};

async function strictOf(page: Page, id: string): Promise<{ high: Ind; des: Ind }> {
  return page.evaluate(async (pid) => {
    const r = await (await fetch(`/api/indicators?place_id=${encodeURIComponent(pid)}`)).json();
    const by = (n: string) => r.indicators.find((i: { indicator: string }) => i.indicator === n);
    return { high: by("pct_highly_protected"), des: by("pct_protected") };
  }, id);
}

const pct1 = (v: number) => `${(v * 100).toFixed(1)}%`;

async function ladderShares(page: Page, sel: string): Promise<number[]> {
  return page
    .locator(`${sel} .ladder-row`)
    .evaluateAll((els) => els.map((e) => Number((e as HTMLElement).dataset.share)));
}

test.describe("protection ladder and one denominator (remediation WP3/WP4)", () => {
  test("Portugal: the ladder adds up to 100% and names the source difference", async ({ page }) => {
    await open(page, "/map?place=country:PRT");
    const { high } = await strictOf(page, "country:PRT");
    const ladder = page.locator("#protection-ladder");
    await expect(ladder).toBeVisible({ timeout: 20_000 });
    await expect(ladder.locator(".ladder-row")).toHaveCount(7);
    for (const label of [
      "Fully or highly protected (MPAtlas)",
      "Designated, lower protection",
      "Designated, level unknown",
      "Designated, not in MPAtlas",
      "Other MPAtlas areas outside WDPA",
      "Level unresolved (zones share one shape)",
      "No protection recorded in either source",
    ])
      await expect(ladder).toContainText(label);
    const shares = await ladderShares(page, "#protection-ladder");
    expect(shares.reduce((a, b) => a + b, 0)).toBeCloseTo(1, 6);
    // The first step is the strict figure itself (one denominator: the sea area).
    expect(typeof high.value).toBe("number");
    await expect(ladder.locator('.ladder-row[data-step="strict"] .ladder-value')).toHaveText(pct1(high.value!));
    await expect(page.locator('#details-body [data-indicator="pct_highly_protected"] .stat-value')).toHaveText(
      pct1(high.value!),
    );
    // MPAtlas strict area outside the WDPA is said plainly, as a source difference.
    expect(high.breakdown?.other_s ?? 0).toBeGreaterThan(0);
    await expect(ladder.locator('[data-note="source"]')).toContainText(
      /MPAtlas records .+ km² of full or high protection that the WDPA does not contain yet/,
    );
    await expect(ladder).not.toContainText(/unprotected|checked waters/i);
    // The chart beside the drivers never says strict is "of which" designated.
    const prog = page.locator("#place-progress");
    await expect(prog.locator("svg.progress-svg")).toBeVisible({ timeout: 20_000 });
    expect(await prog.locator("svg.progress-svg").getAttribute("aria-label")).not.toMatch(/of which/);
  });

  test("Germany: never a bare 0% where area is unresolved", async ({ page }) => {
    await open(page, "/map?place=country:DEU");
    const { high } = await strictOf(page, "country:DEU");
    expect(high.unresolved_km2 ?? 0).toBeGreaterThan(0);
    const card = page.locator('#details-body [data-indicator="pct_highly_protected"]');
    await expect(card).toBeVisible({ timeout: 20_000 });
    if (high.value === 0)
      await expect(card.locator(".stat-sub")).toHaveText(/^0\.0% confirmed · [\d,.]+M? km² unresolved$/);
    else await expect(card.locator(".stat-sub")).toContainText(/km² unresolved/);
    const ladder = page.locator("#protection-ladder");
    await expect(ladder.locator('.ladder-row[data-step="unresolved"]')).not.toHaveClass(/is-empty/);
    await expect(ladder.locator('[data-note="unresolved"]')).toContainText(/could not be placed/);
    const shares = await ladderShares(page, "#protection-ladder");
    expect(shares.reduce((a, b) => a + b, 0)).toBeCloseTo(1, 6);
    // The distance row says the unresolved area beside the strict figure.
    const strictRow = page.locator('#country-drivers [data-target^="Strict protection"]');
    await expect(strictRow).toBeVisible({ timeout: 20_000 });
    await expect(strictRow.locator('[data-field="unresolved"]')).toContainText(/km² unresolved/);
    // Screening checks: neutral pills, our thresholds.
    const drivers = page.locator("#country-drivers .driver-box");
    await expect(drivers.getByRole("heading", { name: "Screening checks (our thresholds)" })).toBeVisible();
    await expect(drivers.locator(".pill-check, .pill-not-assessed").first()).toBeVisible();
    await expect(drivers).not.toContainText(/Holds back/);
  });

  test("CSV: numerator, denominator, coverage and the 10 cells sit next to the strict share", async ({ page }) => {
    await open(page, "/map?place=country:PRT");
    await expect(page.locator("#protection-ladder")).toBeVisible({ timeout: 20_000 });
    const [dl] = await Promise.all([page.waitForEvent("download"), page.locator("#csv-btn").click()]);
    const text = await (await dl.createReadStream())
      .toArray()
      .then((chunks) => Buffer.concat(chunks).toString("utf8"));
    const ids = text
      .split("\n")
      .filter((l) => l && !l.startsWith("#"))
      .map((l) => l.split(",")[4]);
    for (const k of ["numerator_km2", "denominator_km2", "data_coverage", "unresolved_km2"])
      expect(ids).toContain(`pct_highly_protected.${k}`);
    for (const c of ["wdpa_s", "wdpa_r", "wdpa_l", "wdpa_u", "wdpa_n", "other_s", "other_r", "other_l", "other_u", "other_n"])
      expect(ids).toContain(`pct_highly_protected.breakdown.${c}`);
    expect(ids).toContain("pct_protected.denominator_km2");
  });

  test("Home: live counts, high seas share from the API, a ladder that adds up", async ({ page }) => {
    await open(page, "/");
    const live = await page.evaluate(async () => {
      const g = await (await fetch("/api/gaps?place_id=world&limit=1")).json();
      const ind = async (id: string) =>
        (await (await fetch(`/api/indicators?place_id=${id}`)).json()).indicators.find(
          (i: { indicator: string }) => i.indicator === "pct_protected",
        );
      const [w, hs] = await Promise.all([ind("world"), ind("highseas:all")]);
      return { gaps: g.gap_count as number, share: hs.denominator_km2 / w.denominator_km2 };
    });
    await expect(page.locator("#hero-gaps")).toHaveText(live.gaps.toLocaleString("en-GB"));
    const hero = page.locator(".home-hero .hero-text");
    await expect(hero).not.toContainText(/1,600|around 10%/);
    // The high seas' share of the ocean from the two sea areas; no number when the API has none.
    const hsTile = page.locator("#reality .rtile").nth(2);
    if (live.share > 0) await expect(hsTile).toContainText(`International waters, ${pct1(live.share)} of the ocean`);
    else await expect(hsTile.locator(".rtile-sub")).toHaveText("International waters");
    await expect(page.locator("#reality")).not.toContainText(/two thirds/);
    await expect(page.locator("#reality-progress .progress-keys")).toContainText("Protected on paper");
    await page.locator('#reality a[href="/methods#m-global"]').click();
    await expect(page.locator("#m-global")).toBeInViewport();
    await page.locator("#m-global .progress-notes summary").click();
    await expect(page.locator("#m-global table")).toBeVisible();
    const ladder = page.locator("#reality-ladder");
    await expect(ladder).toBeVisible();
    const shares = await ladderShares(page, "#reality-ladder");
    expect(shares.reduce((a, b) => a + b, 0)).toBeCloseTo(1, 6);

  });
});

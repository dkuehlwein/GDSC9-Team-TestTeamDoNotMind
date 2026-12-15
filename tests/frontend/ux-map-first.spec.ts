// Desktop map-first layout (UX review 2026-12-14, docs/wiki/ux-review-2026-12-14/README.md §1, §2,
// §6; the team's P1A): the map's default view and URL round trips, the details strip, the folded
// Layer Studio, the grouped legend, and a top bar that never overlaps on desktop sizes.
import { expect, test, type Page } from "./fixtures";

async function open(page: Page, path = "/") {
  await page.goto(path);
  await expect(page.locator("body")).toHaveAttribute("data-ready", "true", {
    timeout: 30_000,
  });
}

const layersParam = (page: Page) =>
  new URL(page.url()).searchParams.get("layers");
const DEFAULT = "gaps,wdpa-mpa,wdpa-oecm";

/** Share of the map canvas not covered by panels, buttons or the legend, relative to the
 *  whole viewport (grid sample; the same measure as the review's lib.mjs). */
async function mapShare(page: Page): Promise<number> {
  return page.evaluate(() => {
    const map = document.getElementById("map")!;
    const r = map.getBoundingClientRect();
    let hit = 0;
    let n = 0;
    for (let x = r.left + 5; x < r.right; x += 20)
      for (let y = r.top + 5; y < r.bottom; y += 20) {
        n++;
        const el = document.elementFromPoint(x, y);
        if (el?.tagName === "CANVAS") hit++;
      }
    return (r.width * r.height * (hit / n)) / (innerWidth * innerHeight);
  });
}

/** Pairs of top-bar controls whose boxes overlap, and how far the page runs past the window. */
async function headerFit(page: Page) {
  return page.evaluate(() => {
    const items = [
      ...document.querySelectorAll<HTMLElement>(
        "header.topbar a, header.topbar button",
      ),
    ].filter((e) => {
      const r = e.getBoundingClientRect();
      return (
        r.width > 0 &&
        r.height > 0 &&
        getComputedStyle(e).visibility !== "hidden"
      );
    });
    const hits: string[] = [];
    for (let i = 0; i < items.length; i++)
      for (let j = i + 1; j < items.length; j++) {
        if (items[i].contains(items[j]) || items[j].contains(items[i]))
          continue;
        const a = items[i].getBoundingClientRect();
        const b = items[j].getBoundingClientRect();
        if (
          Math.min(a.right, b.right) - Math.max(a.left, b.left) > 1 &&
          Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 1
        )
          hits.push(
            `${items[i].textContent?.trim()} × ${items[j].textContent?.trim()}`,
          );
      }
    const right = document
      .querySelector(".topbar-right")!
      .getBoundingClientRect().right;
    return {
      hits,
      past: Math.max(
        document.documentElement.scrollWidth - innerWidth,
        right - innerWidth,
      ),
    };
  });
}

test.describe("Map-first desktop layout", () => {
  test("a bare /map opens the simplified gaps view; explicit layer choices win", async ({
    page,
  }) => {
    await open(page, "/map");
    await expect.poll(() => layersParam(page)).toBe(DEFAULT);
    await expect(page.locator("#stack-count")).toHaveText("3");
    await expect(page.locator("#legend")).toContainText("Protection gaps");
    await expect(page.locator("#legend")).toContainText(
      "Designated conservation areas",
    );
    await expect(page.locator("#legend")).not.toContainText(
      /already protected/i,
    );

    // A deliberately empty map stays empty through a reload (the shared link is `layers=`).
    await open(page, "/map?layers=");
    await expect(page.locator("#stack-count")).toHaveText("0");
    await page.reload();
    await expect(page.locator("body")).toHaveAttribute("data-ready", "true");
    expect(layersParam(page)).toBe("");
    await expect(page.locator("#stack-count")).toHaveText("0");

    // A quick view and a place link keep their meaning.
    await open(page, "/map?lens=mining");
    await expect.poll(() => layersParam(page)).toContain("seamounts");
    expect(layersParam(page)).not.toContain("gaps");
    await open(page, "/map?place=country:FRA&layers=kba");
    await expect.poll(() => layersParam(page)).toBe("kba");
  });

  test("emptying the map survives sharing and Back/Forward; Home's Explore Map opens the default", async ({
    page,
    browser,
  }) => {
    await open(page, "/");
    await page
      .getByRole("navigation", { name: /main/i })
      .getByRole("link", { name: "Explore Map" })
      .click();
    await expect.poll(() => layersParam(page)).toBe(DEFAULT);

    await page.locator("#hide-all").click();
    await expect.poll(() => layersParam(page)).toBe("");
    const shared = page.url();

    // Another page and back: the empty stack is the user's, not replaced by the default.
    await page
      .getByRole("navigation", { name: /main/i })
      .getByRole("link", { name: "Plan 30×30" })
      .click();
    await expect.poll(() => new URL(page.url()).pathname).toBe("/plan");
    await page.goBack();
    await expect.poll(() => new URL(page.url()).pathname).toBe("/map");
    await expect(page.locator("#stack-count")).toHaveText("0");
    await page
      .getByRole("navigation", { name: /main/i })
      .getByRole("link", { name: "Explore Map" })
      .click();
    await expect(page.locator("#stack-count")).toHaveText("0");

    // The shared link opens empty for someone else too.
    const other = await browser.newPage();
    await open(other, shared.replace(/^https?:\/\/[^/]+/, ""));
    await expect(other.locator("#stack-count")).toHaveText("0");
    await other.close();
  });

  test("details: one strip on the whole ocean, the full panel for a place; opening it is remembered", async ({
    page,
  }) => {
    await open(page, "/map");
    const details = page.locator("#details");
    await expect(details).toHaveClass(/is-strip/);
    await expect(page.locator("#details .tabs")).toBeHidden();
    await expect(page.locator("#details-strip-hint")).toBeVisible();

    await page.locator("#details-expand").click();
    await expect(details).not.toHaveClass(/is-strip/);
    await expect(page.locator("#details .tabs")).toBeVisible();
    await page.reload();
    await expect(page.locator("body")).toHaveAttribute("data-ready", "true");
    await expect(details).not.toHaveClass(/is-strip/);
    // Fold it back: the strip again, also after a reload.
    await page.locator("#details-toggle").click();
    await expect(details).toHaveClass(/is-strip/);

    await open(page, "/map?place=country:FRA");
    await expect(details).not.toHaveClass(/is-strip/);
    await expect(page.locator("#details .tabs")).toBeVisible();
  });

  test("at 1366×768 the map dominates: ≥ 55 % of the screen on first load, ≥ 40 % with a country", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1366, height: 768 });
    await open(page, "/map");
    // Layer Studio starts folded below 1440 px; its button says how many layers are on.
    await expect(page.locator("body")).toHaveClass(/studio-closed/);
    await expect(page.locator("#studio-open")).toContainText("Layers (3)");
    await expect.poll(() => mapShare(page)).toBeGreaterThanOrEqual(0.55);

    await open(page, "/map?place=country:FRA");
    await expect(page.locator("#details .tabs")).toBeVisible();
    await expect.poll(() => mapShare(page)).toBeGreaterThanOrEqual(0.4);
  });

  test("Layer Studio: the user's open/closed choice is kept", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1366, height: 768 });
    await open(page, "/map");
    await page.locator("#studio-open").click();
    await expect(page.locator("body")).not.toHaveClass(/studio-closed/);
    await page.reload();
    await expect(page.locator("body")).toHaveAttribute("data-ready", "true");
    await expect(page.locator("body")).not.toHaveClass(/studio-closed/);
    await page.locator("#studio-close").click();
    await page.setViewportSize({ width: 1920, height: 1080 });
    await page.reload();
    await expect(page.locator("body")).toHaveAttribute("data-ready", "true");
    await expect(page.locator("body")).toHaveClass(/studio-closed/);
  });

  test("legend groups: once one group has a heading, a lone wildlife type sits under its own", async ({
    page,
  }) => {
    // Rule (visual-identity.md "Map legend"): once one group has a heading, every grouped
    // row sits under its own; three or more wildlife types fold into one <details> line. A lone
    // EBSA row must not read as a designated area (screenshot check 2026-12-14). The lone case is
    // pinned by its URL so it holds on the mock and on real data alike.
    const legend = page.locator("#legend");
    await open(page, "/map?layers=gaps,wdpa-mpa,wdpa-oecm,ebsa");
    await expect(legend.locator(".legend-group-h")).toHaveText([
      "Designated conservation areas",
      "Important wildlife areas",
    ]);
    await expect(legend.locator(".legend-fold")).toHaveCount(0);
    // Only MPAs + OECMs: no wildlife heading at all.
    await open(page, "/map?layers=wdpa-mpa,wdpa-oecm");
    await expect(legend.locator(".legend-group-h")).toHaveText(["Designated conservation areas"]);
    // The gaps lens turns on all four wildlife types. The mock serves EBSA only (the other three
    // are listed as arriving with the next data update), so there it is the lone case again;
    // real data has all four on the map, and they fold.
    await open(page, "/map?lens=gaps");
    await expect(legend.locator("li").first()).toContainText("Protection gaps");
    await expect(legend).toContainText("Ecologically significant areas (EBSA)");
    const wildlife = ["EBSA", "IMMA", "KBA", "ISRA"];
    const waiting = (await legend.locator(".legend-wait").count())
      ? await legend.locator(".legend-wait").innerText()
      : "";
    const onMap = wildlife.filter((t) => !waiting.includes(`(${t})`)).length;
    expect(onMap).toBeGreaterThanOrEqual(1);
    if (onMap >= 3) {
      await expect(legend.locator(".legend-group-h")).toHaveText(["Designated conservation areas"]);
      const fold = legend.locator("details.legend-fold");
      await expect(fold).toHaveCount(1);
      await expect(fold.locator("summary")).toHaveText(`Important wildlife areas (${onMap})`);
      await expect(fold.locator("summary .legend-fold-sw .swatch")).toHaveCount(onMap);
      await expect(fold.locator("li")).toHaveCount(onMap);
    } else {
      await expect(legend.locator(".legend-group-h")).toHaveText([
        "Designated conservation areas",
        "Important wildlife areas",
      ]);
      await expect(legend.locator(".legend-fold")).toHaveCount(0);
    }
  });

  for (const lang of ["en", "fr"] as const)
    for (const [w, h] of [
      [1280, 800],
      [1366, 768],
      [1440, 900],
      [1920, 1080],
    ] as const)
      for (const size of [100, 125])
        test(`top bar fits: ${lang.toUpperCase()} ${w}×${h} at ${size} % text`, async ({
          page,
        }) => {
          await page.setViewportSize({ width: w, height: h });
          await page.addInitScript((s) => {
            if (s !== 100) localStorage.setItem("gap-text-size", String(s));
          }, size);
          await open(page, `/map${lang === "fr" ? "?lang=fr" : ""}`);
          await expect
            .poll(async () => (await headerFit(page)).hits)
            .toEqual([]);
          expect((await headerFit(page)).past).toBeLessThanOrEqual(0);
          await expect(page.locator("#classic-link")).toBeVisible();
        });
});

// Product-vision web app across real routes (/, /map, /plan, /research, /data),
// against both the contract mock (frontend/mock/v2.ts) and the real FastAPI app (e2e_local.py).
// The cookie mock_v2=nay switches the mock to a release without the laptop-built v2 tables.
import { readFileSync } from "node:fs";
import { expect, isLiveTarget, test, type Page } from "./fixtures";

async function open(page: Page, path = "/") {
  await page.goto(path);
  await expect(page.locator("body")).toHaveAttribute("data-ready", "true", {
    timeout: 30_000,
  });
}

const param = (page: Page, key: string) =>
  new URL(page.url()).searchParams.get(key);

const pathname = (page: Page) => new URL(page.url()).pathname;

/** Turn a catalogue layer on or off, opening its (collapsed) section first. */
async function setLayer(page: Page, id: string, on = true) {
  const cb = page.locator(`#cb-${id}`);
  if (!(await cb.isVisible()))
    await page.locator(".pillar", { has: cb }).locator(".pillar-head").click();
  if (on) await cb.check();
  else await cb.uncheck();
}

test.describe("Ocean Protection Gaps app", () => {
  test(
    "Home at / answers Act 1 in 3 sections; top nav routes cleanly with Play and no header chat",
    { tag: "@smoke" },
    async ({ page }) => {
      await open(page, "/");
      await expect(page).toHaveTitle(/30×30|Ocean Protection Gaps/);

      // Top bar: no Ask the map in global header; nav order the team set 2026-12-14 (UX review);
      // Classic v1 at /v1/ among the utility buttons
      const header = page.locator("header.topbar");
      await expect(header.locator("#chat-toggle")).toHaveCount(0);
      const nav = page.getByRole("navigation", { name: /main/i });
      const navLabels = await nav.locator(".nav-link").allTextContents();
      // A plain Home link leads the nav, besides the logo (2026-12-13)
      expect(navLabels[0]).toBe("Home");
      await expect(nav.getByRole("link", { name: "Home" })).toHaveAttribute(
        "href",
        "/",
      );
      expect(navLabels).toEqual([
        "Home",
        "Explore Map",
        "Plan 30×30",
        "Research",
        "Play",
        "Data & Methods",
      ]);
      await expect(nav.getByRole("link", { name: "Play" })).toHaveAttribute(
        "href",
        "/play",
      );
      await expect(page.locator("#classic-link")).toHaveAttribute(
        "href",
        "/v1/",
      );
      await expect(page.getByText("Please note", { exact: false })).toHaveCount(
        0,
      );

      // Home 3 sections: Hero + Reality band + Shortlist hidden when empty + 4 guide cards + 4 brief teasers
      const home = page.locator("#page-home");
      await expect(home).toBeVisible();
      await expect(home.locator(".home-hero h1")).toContainText(/30%/);
      await expect(home.locator(".hero-text")).toContainText(
        "protected on paper",
      );
      await expect(
        home.locator("#reality .progress-notes, #reality-ladder"),
      ).toHaveCount(0);
      // Protection over the years (partner theme 2): a step chart with the 30% goal, the recent
      // pace and the pace needed replaces the 0-50% bar; numbers come from /api/v2/progress.
      const prog = home.locator("#reality-progress");
      await expect(prog.locator("svg.progress-svg")).toBeVisible();
      await expect(prog.locator(".pc-goal")).toHaveCount(1);
      await expect(prog.locator(".pc-pace")).toHaveCount(1);
      await expect(prog.locator(".pc-needed")).toHaveCount(1);
      await expect(prog).toContainText(/30% goal by 2030/);
      await expect(home.locator("#progress-summary")).toContainText(
        /grew from \d+\.\d% of the ocean in 2000 to \d+\.\d% today/,
      );
      await expect(home.locator("#progress-summary")).toContainText(
        /30% needs \+\d+(\.\d+)? points a year/,
      );
      await expect(home.locator("#reality .gauge")).toHaveCount(0);
      await expect(home.locator("#reality")).toContainText(
        /Ocean protection today/,
      );
      await expect(home.locator("#reality")).toContainText(
        /protected on paper/,
      );
      // The hero's "On paper, X% … designated" is the API value, the same text as the band's
      // first tile (one decimal, like the v1 headline), never a typed "around 10%".
      await expect(home.locator("#hero-designated")).toHaveText(/^\d+\.\d%$/);
      await expect(home.locator("#hero-designated")).toHaveText(
        (await home.locator("#reality .rtile-value").first().textContent()) ??
          "",
      );
      // Strictly protected: one denominator (the whole ocean) since release 2026-12-15.1; the tile
      // says what it is a share of, and how much protection has a known level when not all does.
      // (Replaces the persona-review 2026-12-12 "checked waters" pair: that denominator was a
      // country proxy, scientific remediation 2026-12-15.)
      const strict = home.locator("#reality .rtile").nth(1);
      await expect(strict).toContainText(
        /of the whole ocean is confirmed fully or highly protected/,
      );
      await expect(strict).not.toContainText(/zones|km²|Provisional/);
      await expect(strict).not.toContainText(/checked waters/);
      await expect(home.locator(".home-shortlist-bar")).toHaveCount(0);
      await expect(home.locator("#home-guide-grid > .card")).toHaveCount(6);
      await expect(home.locator("#home-guide-grid")).toContainText(
        /Play: Ocean Case Files/,
      );
      await expect(home.locator("#home-guide-grid")).toContainText(
        /Methodology/,
      );
      await expect(home.locator("#home-guide-grid")).toContainText(
        /recorded marine animals/i,
      );
      await expect(home.locator("[data-teaser]")).toHaveCount(4);

      // Visuals: hero image and 4 story illustrations load cleanly; legend sits beside the chart
      const heroImg = home.locator("img.home-hero-img");
      await expect(heroImg).toBeVisible();
      await expect
        .poll(() =>
          heroImg.evaluate(
            (el: HTMLImageElement) => el.complete && el.naturalWidth > 0,
          ),
        )
        .toBe(true);
      for (let i = 0; i < 4; i++) {
        const storyImg = home.locator("[data-teaser] img.story-img").nth(i);
        await storyImg.scrollIntoViewIfNeeded();
        await expect
          .poll(() =>
            storyImg.evaluate(
              (el: HTMLImageElement) => el.complete && el.naturalWidth > 0,
            ),
          )
          .toBe(true);
      }
      const trackBox = (await home
        .locator("#reality .progress-plot")
        .boundingBox())!;
      // The legend sits beside the chart (right of it) on wide screens, never on top of it.
      const legendBox = (await home
        .locator("#reality .progress-keys")
        .boundingBox())!;
      expect(legendBox.x).toBeGreaterThanOrEqual(
        trackBox.x + trackBox.width - 2,
      );
      // ... and the chart is drawn near its own size, so its labels match the page's text.
      expect(trackBox.width).toBeLessThanOrEqual(762);

      // Zero internal schema jargon anywhere on Home
      await expect(home).not.toContainText(
        /composite_score|not_available_yet|Core challenge data|v2 additions/i,
      );

      // Footer is minimal (does not repeat nav links)
      const footer = page.locator("#site-footer");
      await expect(footer).toBeVisible();
      await expect(footer.locator("a")).toHaveCount(0);

      // Navigate across real routes cleanly
      for (const [label, expectedPath, secId] of [
        ["Explore Map", "/map", "#page-map"],
        ["Plan 30×30", "/plan", "#page-plan"],
        ["Research", "/research", "#page-research"],
        ["Data & Methods", "/data", "#page-data"],
        ["Home", "/", "#page-home"],
      ] as const) {
        await nav.getByRole("link", { name: label }).click();
        await expect.poll(() => pathname(page)).toBe(expectedPath);
        await expect(page.locator(secId)).toBeVisible();
      }

      await page.goBack();
      await expect.poll(() => pathname(page)).toBe("/data");
    },
  );

  test("Home reveals conditional shortlist resume bar when sites are shortlisted", async ({
    page,
  }) => {
    await open(page, "/plan?short=ebsa:WC_13");
    await expect(page.locator("#shortlist .sl-chip")).toHaveCount(1);
    await page
      .getByRole("link", { name: /Ocean Protection Gaps: Home/i })
      .click();
    await expect.poll(() => pathname(page)).toBe("/");
    const bar = page.locator("#page-home .home-shortlist-bar");
    await expect(bar).toBeVisible();
    await expect(bar).toContainText(/1 site in your 30×30 shortlist/);
  });

  test("Plan shortlist counts toward the place filter when a site lies in it, and lists the sites' real places", async ({
    page,
  }) => {
    // A coastal Portuguese ISRA: Portugal is its place (not "High seas (ABNJ)", reviewer 2026-12-14)
    await open(page, "/plan?place=country:PRT&short=isra:ISRA2POR1456");
    const sel = page.locator("#sl-scope");
    await expect(sel).toHaveValue("country:PRT");
    const opts = await sel
      .locator("option")
      .evaluateAll((os) => os.map((o) => (o as HTMLOptionElement).value));
    expect(opts).toEqual(["world", "country:PRT"]);
    await expect(page.locator("#shortlist .sl-headline")).toContainText(
      "Portugal",
    );
    expect(param(page, "scope")).toBeNull(); // the default keeps ?scope= empty

    // still overridable: the whole ocean is an explicit ?scope=world while the place filter stays
    await sel.selectOption("world");
    await expect.poll(() => param(page, "scope")).toBe("world");
    await expect(page.locator("#shortlist .sl-headline")).toContainText(
      /World ocean|whole ocean/i,
    );
    await sel.selectOption("country:PRT");
    await expect.poll(() => param(page, "scope")).toBeNull();

    // a site that does not touch the place filter: the gauge stays on the whole ocean
    await open(page, "/plan?place=country:PRT&short=ebsa:WC_13");
    await expect(page.locator("#sl-scope")).toHaveValue("world");
    const hs = await page
      .locator("#sl-scope option")
      .evaluateAll((os) => os.map((o) => (o as HTMLOptionElement).value));
    expect(hs).toContain("highseas:all");
    expect(hs).not.toContain("country:PRT");
  });

  test("Torres Strait story links to Map with Field Brief banner open and routes back to Research brief", async ({
    page,
  }) => {
    await open(page, "/map");
    await page.locator("#details-toggle").click();
    await expect(page.locator("#details")).toBeHidden();
    await page
      .getByRole("link", { name: /Ocean Protection Gaps: Home/i })
      .click();
    await expect.poll(() => pathname(page)).toBe("/");

    const card = page.locator('[data-teaser="torres-strait"]');
    await card.scrollIntoViewIfNeeded();
    await card.getByRole("link", { name: /Open on Map/i }).click();

    await expect.poll(() => pathname(page)).toBe("/map");
    await expect.poll(() => param(page, "place")).toBe("eez:21798");
    await expect(page.locator("#details")).toBeVisible();
    const banner = page.locator("#details-body .evidence-banner");
    await expect(banner).toBeVisible();
    await expect(banner).toContainText(/Torres Strait/i);
    await banner.getByRole("link", { name: /Read Field Brief/i }).click();

    await expect.poll(() => pathname(page)).toBe("/research");
    await expect(page.locator("#brief-detail")).toContainText(/Torres Strait/i);
  });

  test('Field Brief "Open on map" frames the brief\'s site, also after visiting other pages (persona review 2026-12-12)', async ({
    page,
  }) => {
    // the team: clicking a case study and then "Open on map" did not go to the right place. The map
    // framed the whole surrounding place (all of the North Sea for the Dogger Bank), and
    // coming from /research it framed for the map's old size before the details panel filled in.
    await open(page, "/research?brief=dogger-bank");
    const brief = page.locator("#brief-detail article");
    await expect(brief).toContainText("Dogger Bank");
    // The site when the API knows it (real app), else the place (the mock has no such site).
    const target = await page.evaluate(async () => {
      const s = await fetch("/api/sites/imma/08NEATLO232424IMMA");
      if (s.ok) return (await s.json()).bbox as number[];
      const p = await (await fetch("/api/places/iho:north-sea")).json();
      return (p.home_bbox ?? p.bbox) as number[];
    });
    await brief.getByRole("button", { name: "Open on map →" }).click();
    await expect.poll(() => pathname(page)).toBe("/map");
    expect(param(page, "site")).toBe("imma:08NEATLO232424IMMA");
    // Checked in screen pixels: on the globe, getBounds() spans the visible corners of the sphere,
    // so a box that fills a wide, short map still "shows" 100+ degrees of longitude there.
    const camera = async () =>
      page.evaluate((box) => {
        const m = (
          window as unknown as { __v2: { map: import("maplibre-gl").Map } }
        ).__v2.map;
        const el = m.getContainer();
        const [w, s, e, n] = [
          box[0],
          Math.max(box[1], -85),
          box[2],
          Math.min(box[3], 85),
        ];
        const pts = [
          [w, s],
          [w, n],
          [e, s],
          [e, n],
          [(w + e) / 2, s],
          [(w + e) / 2, n],
        ].map(([x, y]) => m.project([x, y]));
        const xs = pts.map((p) => p.x);
        const ys = pts.map((p) => p.y);
        const c = m.getCenter();
        return {
          width: el.clientWidth,
          height: el.clientHeight,
          left: Math.min(...xs),
          right: Math.max(...xs),
          top: Math.min(...ys),
          bottom: Math.max(...ys),
          zoom: m.getZoom(),
          centred: c.lng > w && c.lng < e && c.lat > s && c.lat < n,
        };
      }, target);
    await expect
      .poll(
        async () => {
          const c = await camera();
          // Centred on the target, the whole target on screen (not cut off by framing for a stale
          // map size), and filling the view in at least one direction (not the much larger place
          // around it), unless the camera is at fitTo's maxZoom.
          const inView =
            c.left >= -2 &&
            c.top >= -2 &&
            c.right <= c.width + 2 &&
            c.bottom <= c.height + 2;
          const fills =
            c.right - c.left >= 0.6 * c.width ||
            c.bottom - c.top >= 0.6 * c.height ||
            c.zoom >= 6.9;
          return c.centred && inView && fills;
        },
        { timeout: 10_000 },
      )
      .toBe(true);
  });

  test("Strictly protected names its denominator on /map, and footers show the release once (persona review 2026-12-12)", async ({
    page,
  }) => {
    // One denominator (scientific remediation 2026-12-15): /map's main figure is the same share of
    // the whole ocean as the home tile, and the card says what it is a share of or how much of the
    // protection has a known MPAtlas level. Never "checked waters".
    await open(page, "/map?place=world");
    const card = page.locator(
      '#details-body [data-indicator="pct_highly_protected"]',
    );
    await expect(card).toContainText(
      /Share of all of the ocean|Level known for \d+\.\d% of its protection/,
    );
    await expect(card).not.toContainText(/checked waters|has checked all of/);
    const ind = await page.evaluate(async () => {
      const r = await (await fetch("/api/indicators?place_id=world")).json();
      return r.indicators.find(
        (i: { indicator: string }) => i.indicator === "pct_highly_protected",
      );
    });
    if (typeof ind?.value === "number")
      await expect(card).toContainText(`${(ind.value * 100).toFixed(1)}%`);

    // /plan footer: single clean "Data release …", never internal "extra datasets" or "v2 v2-…".
    await open(page, "/plan");
    const footer = page.locator("#footer-release");
    await expect(footer).toContainText("Data release");
    await expect(footer).not.toContainText(/extra datasets|v2 (mock-)?v2-/i);
  });

  test("Legend: a long label wraps beside its swatch, never under it (2026-12-13)", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1000, height: 900 });
    await open(
      page,
      "/map?layers=gaps,wdpa-mpa,mpatlas,vents,isa-nodules,world-regions",
    );
    const rows = page.locator("#legend .legend-list li:not(.legend-ramp)");
    await expect(rows.first()).toBeVisible();
    const layout = await rows.evaluateAll((lis) =>
      lis.map((li) => {
        const sw = li.querySelector(".swatch")!.getBoundingClientRect();
        const label = li
          .querySelector("span:not(.swatch)")!
          .getBoundingClientRect();
        return {
          text: li.textContent,
          beside: label.left >= sw.right,
          top: sw.top - label.top,
          lines: label.height,
        };
      }),
    );
    // "Protection gaps (important areas under 0.1% protected)" needs two lines at this width.
    expect(layout.some((r) => r.lines > 24)).toBe(true);
    for (const r of layout) {
      expect(r.beside, r.text ?? "").toBe(true);
      expect(r.top, r.text ?? "").toBeLessThan(8); // on the first text line
    }
  });

  test("Map layer toggle, opacity and drawing order stay in the URL on /map", async ({
    page,
  }) => {
    // An explicitly empty map (`layers=`): a bare /map opens the default gaps view.
    await open(page, "/map?layers=");
    await expect(page).toHaveTitle(/Explore Map/);
    // No All/Core/New origin filter in Layer Studio and no "New" badge pills
    await expect(page.locator("[data-dfilter]")).toHaveCount(0);
    await expect(page.locator("#studio")).not.toContainText(/v2 additions/i);

    await setLayer(page, "seamounts");
    await expect.poll(() => param(page, "layers")).toContain("seamounts");
    const row = page.locator('#stack-list [data-layer="seamounts"]');
    await expect(row).toBeVisible();
    await expect(row.locator('input[type="range"]')).toBeHidden();
    await row.getByRole("button", { name: /Opacity of/ }).click();
    await row.locator('input[type="range"]').fill("40");
    await expect.poll(() => param(page, "opacity")).toContain("seamounts:40");
    await setLayer(page, "wdpa-mpa");
    await expect.poll(() => param(page, "layers")).toBe("wdpa-mpa,seamounts");
    // Order buttons appear on hover or keyboard focus.
    const sm = page.locator('#stack-list [data-layer="seamounts"]');
    await sm.hover();
    await sm.getByRole("button", { name: /Move .* up/ }).click();
    await expect.poll(() => param(page, "layers")).toBe("seamounts,wdpa-mpa");
    await setLayer(page, "seamounts", false);
    await expect.poll(() => param(page, "layers")).toBe("wdpa-mpa");

    // Consolidated toolbar has primary Ask the map + Upload GeoJSON right on /map
    await expect(
      page.locator(".map-tools #chat-toggle.map-btn-primary"),
    ).toBeVisible();
    await expect(page.locator(".map-tools #map-upload-btn")).toBeVisible();

    // Opening Ask the map docks beside the map without overlapping Draw area
    await page.locator("#chat-toggle").click();
    await expect(page.locator("#chat-drawer")).toBeVisible();
    await expect
      .poll(async () => {
        const drawBox = (await page.locator("#draw-btn").boundingBox())!;
        const chatBox = (await page.locator("#chat-drawer").boundingBox())!;
        return drawBox.x + drawBox.width <= chatBox.x + 2;
      })
      .toBe(true);

    // Resizable Layer Studio & Ask the map panels via keyboard/drag handles
    const studioBefore = (await page.locator("#studio").boundingBox())!.width;
    const studioResizer = page.locator("#resizer-studio");
    await expect(studioResizer).toBeVisible();
    await studioResizer.focus();
    await page.keyboard.press("Shift+ArrowRight");
    const studioAfter = (await page.locator("#studio").boundingBox())!.width;
    expect(studioAfter).toBeGreaterThan(studioBefore);

    const chatBefore = (await page.locator("#chat-drawer").boundingBox())!
      .width;
    const chatResizer = page.locator("#resizer-chat");
    await expect(chatResizer).toBeVisible();
    await chatResizer.focus();
    await page.keyboard.press("Shift+ArrowLeft");
    const chatAfter = (await page.locator("#chat-drawer").boundingBox())!.width;
    expect(chatAfter).toBeGreaterThan(chatBefore);

    await page.locator("#chat-close").click();
    await expect(page.locator("#chat-drawer")).toBeHidden();
  });

  test(
    "Quick views apply layers cleanly; country shades stay mutually exclusive",
    { tag: "@smoke" },
    async ({ page }) => {
      await open(page, "/map");
      await page.locator('[data-lens="mining"]').click();
      await expect.poll(() => param(page, "lens")).toBe("mining");
      for (const id of ["seamounts", "vents", "isa-nodules"])
        await expect(page.locator(`#cb-${id}`)).toBeChecked();
      await setLayer(page, "shade-wgi");
      await setLayer(page, "shade-iuu");
      await expect(page.locator("#cb-shade-wgi")).not.toBeChecked();
      await expect(page.locator("#legend")).toContainText(/IUU|illegal/i);
    },
  );

  test("Place details show 3 plain-English pillars, High Seas international waters, and Field Evidence", async ({
    page,
  }) => {
    await open(page, "/map?place=eez:8325&tab=context");
    const cards = page.locator("[data-card]");
    await expect(cards).toHaveCount(3);
    await expect(page.locator("#details-body")).toContainText("Wildlife value");
    await expect(page.locator("#details-body")).toContainText("Human use");
    await expect(page.locator("#details-body")).toContainText("Governance");
    await expect(
      page.locator('[data-card="governance"] [data-metric="wgi.rl"]'),
    ).toBeVisible();
    await expect(page.locator("#details-body")).not.toContainText(/composite/i);

    await open(page, "/map?place=highseas:north-pacific-ocean&tab=context");
    const gov = page.locator('[data-card="governance"]');
    await expect(gov).toContainText(/International waters/i);
    await expect(gov).toContainText(/UN High Seas Treaty/i);
    await expect(page.locator("#details-body")).not.toContainText(/composite/i);
    await page.locator("#tab-sites").click();
    await expect.poll(() => param(page, "tab")).toBe("sites");
    await expect(page.locator("#details-body")).toContainText(/seamounts/i);
  });

  test("Plan 30×30 unifies priority ranking across scopes, presets, sliders, governance rules, and compare disclosure", async ({
    page,
  }) => {
    await open(page, "/plan");
    await expect(page).toHaveTitle(/Plan 30×30/);

    // Unified leaderboard starts on Wildlife sites
    const board = page.locator("#priorities-table");
    await expect(board.locator("tbody tr").first()).toBeVisible();

    // Presets update pillar weights cleanly and show rank delta vs Balanced
    await page.locator('[data-preset="urgent_threats"]').click();
    await expect(page.locator("#sl-v-human")).toHaveText(/^2(\.0)?×$/);
    await expect(board.locator("tbody tr").first()).toBeVisible();
    await expect(board).toContainText(/[↑↓]/);

    await page.reload();
    await expect(
      page.locator('[data-preset="urgent_threats"]'),
    ).toHaveAttribute("aria-pressed", "true");
    await page.locator("#plan-custom > summary").click();
    await expect(page.locator("#sl-w-human")).toHaveValue("2");
    // Expandable dataset weights
    const dsDetails = page.locator("#plan-ds-details");
    await dsDetails.locator("summary").click();
    await expect(
      dsDetails.locator("input[type='checkbox']").first(),
    ).toBeVisible();

    // High seas filter shows International waters clearly
    await page.locator("#pf-hs").check();
    await expect(board).toContainText(/International waters/i);
    await page.locator("#pf-hs").uncheck();

    // Switch to Ocean ecosystems: Governance slider disabled (context only), shows 269 ecosystems
    await page.locator('[data-scope="ecosystems"]').click();
    await expect.poll(() => param(page, "view")).toBe("ecosystems");
    await expect(page.locator("#sl-w-governance")).toBeDisabled();
    await expect(page.locator("#page-plan")).toContainText(/269/);
    await expect(board.locator("tbody tr").first()).toBeVisible();

    // Switch to Deep-sea features & filter Inside mining claims
    await page.locator('[data-scope="deep_sea"]').click();
    await expect.poll(() => param(page, "view")).toBe("deep_sea");
    await page.locator("#pf-mine").check();
    await expect(board.locator("tbody tr").first()).toBeVisible();

    // Secondary Compare countries disclosure still opens side-by-side comparison without overflow
    const compare = page.locator("details", {
      hasText: /Compare countries & EEZs side-by-side/,
    });
    await compare.locator("summary").click();
    await expect(
      compare.locator("#compare-table tbody tr").first(),
    ).toBeVisible();
    await expect(compare.locator("svg.scatter")).toBeVisible();
    const overflow = await compare
      .locator(".table-wrap")
      .evaluate((el) => el.scrollWidth - el.clientWidth);
    expect(overflow).toBeLessThanOrEqual(0);

    // Compare table sorting toggles desc -> asc and keeps missing values at the bottom
    const pctHeader = compare.locator(
      '#compare-table th:has([data-sort-col="pct_protected"])',
    );
    const pctSortBtn = compare.locator(
      '#compare-table [data-sort-col="pct_protected"]',
    );
    await pctSortBtn.click();
    await expect(pctHeader).toHaveAttribute("aria-sort", "descending");
    const descVals = await compare
      .locator("#compare-table tbody tr td:nth-child(2)")
      .allTextContents();
    const parsePct = (t: string) => (t.includes("%") ? parseFloat(t) : null);
    const descNums = descVals
      .map(parsePct)
      .filter((v): v is number => v !== null);
    expect(descNums).toEqual([...descNums].sort((a, b) => b - a));

    await pctSortBtn.click();
    await expect(pctHeader).toHaveAttribute("aria-sort", "ascending");
    const ascVals = await compare
      .locator("#compare-table tbody tr td:nth-child(2)")
      .allTextContents();
    const ascNums = ascVals
      .map(parsePct)
      .filter((v): v is number => v !== null);
    expect(ascNums).toEqual([...ascNums].sort((a, b) => a - b));
    const firstMissingIdx = ascVals.findIndex((t) => !t.includes("%"));
    if (firstMissingIdx !== -1) {
      expect(
        ascVals.slice(firstMissingIdx).every((t) => !t.includes("%")),
      ).toBe(true);
    }

    await expect(page.locator("#page-plan")).not.toContainText(
      /Marxan|composite_score|not_available_yet/i,
    );
  });

  test("Plan restores custom weights and filters from the shared URL", async ({
    page,
  }) => {
    await open(page, "/plan");
    await page.locator("#plan-custom > summary").click();
    await page.locator('[data-hmode="conflict"]').click();
    await page.locator("#sl-w-human").press("ArrowRight");
    await page.locator("#pf-ds").selectOption("isra");
    await page.locator("#pf-unp").uncheck();
    await page.reload();
    await page.locator("#plan-custom > summary").click();
    await expect(page.locator("#sl-w-human")).toHaveValue("1.25");
    await expect(page.locator('[data-hmode="conflict"]')).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await expect(page.locator("#pf-ds")).toHaveValue("isra");
    await expect(page.locator("#pf-unp")).not.toBeChecked();
  });

  test("Compare distinguishes failed requests from missing assessments and retries", async ({
    page,
  }) => {
    const route = "**/api/compare**";
    await page.route(route, (r) =>
      r.request().url().includes("pct_highly_protected")
        ? r.abort()
        : r.continue(),
    );
    await page.route("**/api/indicators?**", (r) => r.abort());
    await open(page, "/plan?view=compare&place=country:FRA");
    const table = page.locator("#compare-table");
    await expect(table).toContainText("Could not load");
    await page.unroute(route);
    await page.unroute("**/api/indicators?**");
    await page
      .locator("#prio-compare")
      .getByRole("button", { name: "Retry", exact: true })
      .click();
    await expect(table).toBeVisible();
    await expect(table).not.toContainText("Could not load");
  });

  test("Plan 30×30 shortlist gauge, URL & localStorage sync", async ({
    page,
  }) => {
    await open(page, "/plan");

    const sl = page.locator("#shortlist");
    await expect(sl).toContainText(/\+ Shortlist/);
    await expect(sl.locator(".gauge")).toHaveCount(0);

    // Add first two sites
    const add = page.locator("#priorities-table button.sl-toggle");
    await expect(add.first()).toBeVisible();
    await add.nth(0).click();
    await add.nth(1).click();
    await expect.poll(() => param(page, "short")?.split(",").length).toBe(2);
    await expect(sl.locator(".sl-headline")).toContainText(
      /These 2 sites take/,
    );
    await expect(sl.locator(".sl-headline")).toContainText(/→/);
    await expect(sl.locator(".gauge .g-gain")).toHaveCount(1);
    await expect(add.nth(0)).toHaveAttribute("aria-pressed", "true");

    // Reloading /plan without ?short= still preserves shortlist via localStorage
    const savedShort = param(page, "short")!;
    await open(page, "/plan");
    await expect(sl.locator(".sl-chip")).toHaveCount(2);

    // Shared ?short= link restores cleanly, remove updates URL & storage, Clear empties both
    await open(page, `/plan?short=${savedShort}`);
    await expect(sl.locator(".sl-chip")).toHaveCount(2);
    await sl.locator(".sl-remove").first().click();
    await expect.poll(() => param(page, "short")?.split(",").length).toBe(1);
    await expect(sl.locator(".sl-headline")).toContainText(/This site takes/);
    await sl.getByRole("button", { name: "Clear" }).click();
    await expect.poll(() => param(page, "short")).toBeNull();
    await expect(sl.locator(".gauge")).toHaveCount(0);
  });

  test("Plan 30×30 shortlist list grows taller as more sites are selected", async ({
    page,
  }) => {
    await open(page, "/plan");
    const add = page.locator("#priorities-table button.sl-toggle");
    await expect(add.first()).toBeVisible();
    for (let i = 0; i < 6; i++) {
      await add.nth(i).click();
    }
    const sl = page.locator("#shortlist");
    await expect(sl.locator(".sl-chip")).toHaveCount(6);
    const chipsBox = (await sl.locator(".sl-chips").boundingBox())!;
    expect(chipsBox.height).toBeGreaterThan(50);

    const expandBtn = sl.locator("#sl-expand-btn");
    await expect(expandBtn).toBeVisible();
    await expect(expandBtn).toHaveAttribute("aria-expanded", "false");
    await expandBtn.click();
    await expect(expandBtn).toHaveAttribute("aria-expanded", "true");
    await expect(expandBtn).toHaveText("Compact list");
  });

  test("Plan 30×30 On map opens Selected Site Dossier on /map with site name and surrounding-region bridge", async ({
    page,
  }) => {
    await open(page, "/plan");
    const firstRow = page.locator("#priorities-table tbody tr").first();
    await expect(firstRow).toBeVisible();
    const siteName =
      (await firstRow.locator(".plan-site-link").textContent())?.trim() ?? "";
    expect(siteName.length).toBeGreaterThan(2);

    await firstRow.getByRole("button", { name: "On map" }).click();
    await expect.poll(() => pathname(page)).toBe("/map");
    await expect.poll(() => param(page, "site")).toBeTruthy();

    await expect(page.locator("#details")).toBeVisible();
    await expect(page.locator("#place-name")).toHaveText(siteName);
    const dossier = page.locator("#site-dossier");
    await expect(dossier).toBeVisible();
    await expect(dossier).toContainText(siteName);
    await expect(dossier).toContainText(/Site protection/i);

    const viewPlaceBtn = page.locator("#site-view-place-btn");
    if (await viewPlaceBtn.isVisible()) {
      await viewPlaceBtn.click();
      await expect.poll(() => param(page, "site")).toBeNull();
      await expect(page.locator("#site-dossier")).toHaveCount(0);
    }
  });

  test("A selected MPA: every panel uses the site's scope and name, region figures say so (2026-12-13)", async ({
    page,
    request,
  }) => {
    // Saguenay bug: Summary showed the surrounding EEZ's animals, the Wildlife tab "0 kinds" under
    // the raw id "wdpa-mpa:555637887". Rule (docs/wiki/architecture.md): site figures are the
    // site's own or "Not measured"; place figures sit in the folded "<name> as a whole" section,
    // which names it the surrounding region (visual-identity.md "Detail panel" 9).
    const res = await request.get(
      "/api/sites?q=marine&dataset=wdpa-mpa&limit=1",
    );
    expect(res.ok()).toBeTruthy();
    const hit = (await res.json()).sites[0] as { id: string; name: string };
    const key = `wdpa-mpa:${hit.id.split(":").pop()}`;

    await open(page, `/map?site=${encodeURIComponent(key)}&tab=summary`);
    await expect(page.locator("#place-name")).toHaveText(hit.name);
    const dossier = page.locator("#site-dossier");
    const siteCard = dossier.locator("#wildlife-summary-card");
    await expect(siteCard).toContainText("Wildlife at this site");
    await expect(siteCard.locator(".stat-value")).not.toHaveText("…");
    // One wildlife card only, the site's; the region figures are headed as the region.
    await expect(
      page.locator("#details-body #wildlife-summary-card"),
    ).toHaveCount(1);
    const region = page.locator('#details-body [data-scope="region"]').first();
    await expect(region.locator("summary")).toContainText(
      /as a whole|whole ocean/i,
    );
    await expect(region).toContainText(/surrounding region/i);
    // The site's own count (species build from 2026-12-13 on) or "Not measured", never 0.
    const cardValue =
      (await siteCard.locator(".stat-value").textContent())?.trim() ?? "";
    expect(cardValue).not.toMatch(/^0 kinds/);

    await open(page, `/map?site=${encodeURIComponent(key)}&tab=sites`);
    const first = page.locator("#details-body .wildlife-sec").first();
    await expect(first.locator("h3")).toHaveText(`Wildlife in ${hit.name}`);
    await expect(page.locator("#details-body")).not.toContainText("wdpa-mpa:");
    // Both panels read the same scope: the tab says what the Summary card said.
    if (cardValue === "Not measured") {
      await expect(first).toContainText("Not measured here");
      await expect(first).not.toContainText("None recorded");
    } else {
      const n = cardValue.replace(/ kinds$/, "");
      await expect(first.locator(".wildlife-stat-val").first()).toHaveText(n);
    }
  });

  test("Research Lab shows visual hero, orientation strip, Field Briefs default tab, and read-only evidence views", async ({
    page,
  }) => {
    // 0. Plain /research lands on Field Briefs by default with visual hero & 3-card orientation strip
    await open(page, "/research");
    await expect(page).toHaveTitle(/Research/);
    const rp = page.locator("#page-research");
    const rHeroImg = rp.locator("img.home-hero-img");
    await expect(rHeroImg).toBeVisible();
    await expect
      .poll(() =>
        rHeroImg.evaluate(
          (el: HTMLImageElement) => el.complete && el.naturalWidth > 0,
        ),
      )
      .toBe(true);
    await expect(rp.locator("#research-orientation .step-card")).toHaveCount(3);
    await expect(rp.locator("#rtab-briefs")).toHaveAttribute(
      "aria-selected",
      "true",
    );
    await expect(rp.locator("#copy-join-line")).toBeVisible();
    const joinLink = rp.locator('a[href="/evidence/join.txt"]');
    await expect(joinLink).toBeVisible();
    await expect(joinLink).not.toHaveText("join.txt");

    // 1. Direct ?view=brief:seychelles opens the Field Briefs tab with Seychelles expanded
    await open(page, "/research?view=brief:seychelles");
    await expect(rp.locator("#lab-pulse .pulse-tile")).toHaveCount(5);

    // Featured Field Briefs: no raw GET /api/v2/briefs pill; checked MCP calls tucked inside collapsible <details>
    await expect(rp).not.toContainText("GET /api/v2/briefs");
    const cards = page.locator("#brief-grid [data-brief]");
    await expect(cards).toHaveCount(4);
    await expect(page.locator('[data-brief="seychelles"]')).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    const brief = page.locator("#brief-detail article");
    await expect(brief).toContainText("Research lead · human review required");
    // Briefs are research leads, so the section never calls them "verified" (persona review 2026-12-12).
    await expect(page.locator("#briefs")).not.toContainText(/verified/i);
    await expect(page.locator("#briefs > .panel-head")).toContainText(
      "no person has reviewed them yet",
    );
    await expect(brief.locator(".brief-quote").first()).toContainText("“");
    await expect(brief.locator(".brief-quote a").first()).toHaveAttribute(
      "href",
      /^https:\/\//,
    );
    await expect(brief).not.toContainText("{num:");

    // Open collapsible methodology details to verify checked MCP calls exist when expanded
    await brief
      .locator("summary", { hasText: /How these numbers were checked/ })
      .click();
    await expect(brief.locator(".brief-call").first()).toContainText("(");

    // Switch to All Evidence tab and inspect seeded finding details
    await page.locator("#rtab-evidence").click();
    const feed = page.locator("#evidence-feed");
    await expect(feed.locator(".finding-card").first()).toBeVisible();
    await feed
      .locator(".finding-card")
      .first()
      .getByRole("button", { name: /Read sources & checks/ })
      .click();
    await expect(
      feed.locator(".finding-card").first().locator(".finding-detail"),
    ).toBeVisible();

    // Switch back to Field Briefs, switch brief to Torres Strait, and click Open on map
    await page.locator("#rtab-briefs").click();
    await page.locator('[data-brief="torres-strait"]').click();
    await expect.poll(() => param(page, "brief")).toBe("torres-strait");
    await expect(brief).toContainText("Torres Strait");
    await brief.getByRole("button", { name: "Open on map →" }).click();
    await expect.poll(() => pathname(page)).toBe("/map");
    expect(param(page, "place")).toBe("eez:21798");

    // 2. Open Questions Desk: click tab, seeded questions visible (asking one is the next test)
    await open(page, "/research");
    await page.locator("#rtab-desk").click();
    await expect(page.locator("#q-list .q-card").first()).toBeVisible();
    const initialQCount = await page.locator("#q-list .q-card").count();
    expect(initialQCount).toBeGreaterThanOrEqual(15);
    // Seeded content says who wrote it, apart from community contributions (P0 2026-12-14).
    await expect(
      page.locator('#q-list .q-card[data-question^="q_seed_"]').first(),
    ).toContainText("Seeded by the project team");

    // 5. Cross-page Ask a question from /map Place Details opens #dlg-ask pre-filled
    await open(page, "/map?place=eez:8325");
    const mapBanner = page.locator("#details-body .evidence-banner");
    await expect(mapBanner).toBeVisible();
    await mapBanner.getByRole("link", { name: "Ask a question" }).click();
    await expect.poll(() => pathname(page)).toBe("/research");
    await expect(page.locator("#dlg-ask")).toBeVisible();
    await expect(page.locator("#ask-question")).toHaveValue("");
    await expect(page.locator("#dlg-ask #ask-place-picked")).toContainText(
      "eez:8325",
    );
    await page
      .locator("#dlg-ask")
      .getByRole("button", { name: "Cancel" })
      .click();
    await expect(page.locator("#dlg-ask")).toBeHidden();

    // 6. Conditional Shortlist Bridge appears when sites are shortlisted
    await open(page, "/research?short=ebsa:WC_13");
    const bridge = page.locator("#research-shortlist-bridge");
    await expect(bridge).toBeVisible();
    await expect(
      bridge.getByRole("button", {
        name: /Copy AI research prompt for my shortlist/,
      }),
    ).toBeVisible();
    await bridge.locator("#ask-shortlist-btn").click();
    await expect(page.locator("#ask-site-context")).toBeVisible();
    const site = await page.locator("#ask-site-context span").innerText();
    expect(await page.locator("#ask-question").inputValue()).toContain(site);
    await page.keyboard.press("Escape");
    await open(page, "/plan?short=ebsa:WC_13");
    await page.locator("#page-plan").getByRole("button", { name: "Ask a research question" }).click();
    await expect(page.locator("#dlg-ask")).toBeVisible();
    await expect(page.locator("#ask-question")).toHaveValue(/fishing restrictions/);
    expect(await page.locator("#ask-question").inputValue()).toContain(site);
    await page.keyboard.press("Escape");
  });

  // Writes to the shared evidence record: only against the mock or e2e_local.py's throwaway store,
  // never a deployed site (P0 2026-12-14: each deploy's live run added a question, a finding with
  // an example.org source and a review of a seeded finding to the public record).
  test("Research Lab Ask/Submit/Review flows write to an isolated evidence store", async ({
    page,
  }) => {
    test.skip(
      isLiveTarget(),
      "the live tier is read-only for the evidence record",
    );
    await open(page, "/research");
    await page.locator("#rtab-desk").click();
    await expect(page.locator("#q-list .q-card").first()).toBeVisible();

    await page.locator("#open-ask-modal").click();
    const askDlg = page.locator("#dlg-ask");
    await expect(askDlg).toBeVisible();
    await askDlg.locator("#ask-team").fill("WWF Pacific Lab");
    // One handle per run: e2e_local.py keeps one store for the whole run, and "you already
    // reviewed this finding" stops a retry with a fixed handle.
    await askDlg
      .locator("#ask-handle")
      .fill(`reef-scout-${Date.now().toString(36)}`);
    await askDlg.locator("#ask-place-input").fill("Fiji");
    await expect(
      askDlg.locator("#ask-place-results .place-opt").first(),
    ).toBeVisible();
    await askDlg
      .locator("#ask-place-results .place-opt")
      .first()
      .dispatchEvent("mousedown");
    await askDlg
      .locator("#ask-question")
      .fill(
        "Are community taboo fishing closures enforced in outer Lau reefs?",
      );
    await askDlg
      .locator("#ask-why")
      .fill("Clarifies customary protection not shown in WDPA.");
    await askDlg.locator("#ask-submit-btn").click();
    await expect(askDlg).toBeHidden();
    await expect(page.locator("#q-list")).toContainText(
      "Are community taboo fishing closures enforced in outer Lau reefs?",
    );
    const asked = page.locator("#q-list .q-card", {
      hasText:
        "Are community taboo fishing closures enforced in outer Lau reefs?",
    });
    await expect(asked).not.toContainText("Seeded by the project team");

    // 3. Submit a finding from a question card with live figure check (mismatch -> policy-only submit)
    const newQCard = page.locator("#q-list .q-card").first();
    await newQCard.getByRole("button", { name: "Submit a finding" }).click();
    const subDlg = page.locator("#dlg-submit");
    await expect(subDlg).toBeVisible();
    await subDlg.locator("#sub-fig-ind").selectOption("pct_protected");
    await subDlg.locator("#sub-fig-val").fill("99.9");
    await subDlg.locator("#sub-check-fig-btn").click();
    await expect(subDlg.locator("#sub-fig-status")).toContainText(
      /our value is/i,
    );
    await subDlg.locator("#sub-fig-ind").selectOption("");
    await subDlg
      .locator("#sub-title")
      .fill("Customary tabu closures confirmed in Lau Province");
    await subDlg
      .locator("#sub-statement")
      .fill(
        "Local fisheries decree records seasonal no-take closures across Lau outer reefs.",
      );
    await subDlg
      .locator("#sub-src-url")
      .fill("https://example.org/fiji-lau-decree.pdf");
    await subDlg
      .locator("#sub-src-title")
      .fill("Lau Provincial Fisheries Gazette");
    await subDlg
      .locator("#sub-src-quote")
      .fill(
        "Traditional fishing grounds in outer Lau are closed to commercial extraction under provincial decree.",
      );
    await subDlg.locator("#sub-submit-btn").click();
    await expect(subDlg).toBeHidden();

    // 4. Switch to Needs Confirmation tab and review a seeded lead from another team
    await page.locator("#rtab-review").click();
    const seedLead = page
      .locator('#review-list .finding-card[data-finding^="f_seed_"]')
      .first();
    await expect(seedLead).toBeVisible();
    await expect(seedLead).toContainText("Seeded by the project team");
    await expect(seedLead.locator(".verify-checklist")).toBeVisible();
    await seedLead.getByRole("button", { name: "Confirm / Dispute" }).click();
    const revDlg = page.locator("#dlg-review");
    await expect(revDlg).toBeVisible();
    await revDlg
      .locator("#rev-note")
      .fill("Checked primary gazette wording and release figures.");
    await revDlg.locator("#rev-submit-btn").click();
    await expect(revDlg).toBeHidden();
  });

  test("Research Open Questions stays unfiltered after visiting /map and agent bar does not overflow", async ({
    page,
  }) => {
    await open(page, "/map?place=country:MHL");
    const nav = page.getByRole("navigation", { name: /main/i });
    await nav.getByRole("link", { name: "Research" }).click();
    await expect.poll(() => pathname(page)).toBe("/research");
    expect(param(page, "place")).toBeNull();

    const overflow = await page
      .locator(".agent-join-bar")
      .evaluate((el) => el.scrollWidth - el.clientWidth);
    expect(overflow).toBeLessThanOrEqual(1);

    await page.locator("#rtab-desk").click();
    await expect(page.locator("#q-list .q-card").first()).toBeVisible();
    const qCount = await page.locator("#q-list .q-card").count();
    expect(qCount).toBeGreaterThanOrEqual(20);
    await expect(page.locator("#q-place")).toHaveValue("");
    await expect(page.locator("#q-place option").first()).toHaveText(
      "All places",
    );
  });

  test("Data & Methods hub lists Sources & Licences cleanly and deep-links to API, MCP & GIS (#api)", async ({
    page,
  }) => {
    await open(page, "/data");
    await expect(page).toHaveTitle(/Data & Methods/);
    // No GeoJSON upload on /data anymore (moved directly onto /map), and no visible llms.txt button clutter
    await expect(page.locator("#geo-upload")).toHaveCount(0);
    await expect(page.locator("#page-data")).not.toContainText(/llms\.txt/i);

    const table = page.locator("#sources-table");
    // Five columns that fit the page (2026-12-13): the four licence questions share one
    // "What's allowed" cell; credit and the quality check are in each row's Details.
    for (const col of ["Dataset", "Updated", "Licence", "What's allowed"])
      await expect(
        table.getByRole("columnheader", { name: col }),
      ).toBeVisible();
    const wrap = page.locator("#data-table .table-wrap");
    expect(
      await wrap.evaluate((el) => el.scrollWidth <= el.clientWidth + 1),
    ).toBe(true);
    const mpaRow = table.locator('[data-dataset="wdpa-mpa"]');
    for (const q of ["Download", "On the map", "Figures", "Commercial use"])
      await expect(mpaRow.locator(".perm-grid")).toContainText(q);
    await expect(mpaRow.locator(".ds-detail")).toBeHidden();
    await mpaRow.getByRole("button", { name: /Details for/ }).click();
    await expect(mpaRow.locator(".ds-detail")).toBeVisible();
    await expect(mpaRow.locator(".ds-detail")).toContainText("Cite as");
    await expect(mpaRow.locator(".ds-detail")).toContainText("Quality check");
    await expect(table.locator('[data-dataset="seamounts"]')).toBeVisible();
    await expect(table.locator('[data-dataset="wdpa-mpa"]')).toBeVisible();
    await expect(page.locator("#page-data")).not.toContainText(
      /kept · fixed|not_available_yet|Core challenge data/i,
    );

    // Data standards strip lives on Sources & Licences tab
    const standards = page.locator("#data-tab-sources #data-standards");
    await expect(standards).toBeVisible();
    await expect(standards).toContainText("Pinned releases");
    // Country tables are on the map as country shading; none is called "Not a map layer"
    // (persona review 2026-12-12). ISRA: allowed for this challenge only, never plain "Allowed".
    await expect(table).not.toContainText("Not a map layer");
    await expect(table.locator('[data-dataset="wgi"]')).toContainText(
      "Shown as country shading",
    );
    await expect(table.locator('[data-dataset="wdi"]')).toContainText(
      "No shapes (table only)",
    );
    const isra = table.locator('[data-dataset="isra"]');
    if (
      /not be shown on external/i.test(
        (await isra.locator(".cell-lic-full").textContent()) ?? "",
      )
    )
      await expect(isra).toContainText("For this challenge only");
    // One clean release line, never internal "extra datasets" or "v2 v2-…"
    await expect(page.locator("#page-data")).not.toContainText(
      /extra datasets|v2 v2-/i,
    );
    await expect(standards).toContainText("Honest missing data");

    // Human category filters, keyword search, and column sorting work cleanly
    await page.locator('[data-dfilter="pressure"]').click();
    await expect(table.locator('[data-dataset="wdpa-mpa"]')).toHaveCount(0);
    await page.locator('[data-dfilter="all"]').click();
    await page.locator("#data-search").fill("seamount");
    await expect(table.locator('[data-dataset="seamounts"]')).toBeVisible();
    await expect(table.locator('[data-dataset="wdpa-mpa"]')).toHaveCount(0);
    await page.locator("#data-search").fill("");
    await table.locator('button[data-dsort="name"]').click();
    await expect(table.locator('th[aria-sort="ascending"]')).toHaveCount(1);
    await table.locator('button[data-dsort="name"]').click();
    await expect(table.locator('th[aria-sort="descending"]')).toHaveCount(1);

    // Switch to API, MCP & GIS tab (and verify #api deep link works directly)
    await page.locator("#dtab-api").click();
    await expect.poll(() => new URL(page.url()).hash).toBe("#api");
    const apiTab = page.locator("#data-tab-api");
    await expect(apiTab.locator("#data-standards")).toHaveCount(0);
    await expect(apiTab.locator("#api-overview")).toContainText(
      "AI Agents (MCP)",
    );
    await expect(apiTab.locator("#api-overview")).toContainText(
      "REST API (OpenAPI)",
    );
    await expect(apiTab.locator("#api-overview")).toContainText(
      "GIS & Map Tiles",
    );
    await expect(page.locator("#pg-res")).toContainText("eez:8325");
    await expect(page.locator("#pg-req")).toContainText("tools/call");
    await expect(page.locator("#tool-grid")).toContainText("rank_priorities");
    const origin = new URL(page.url()).origin;
    await expect(apiTab).toContainText(`${origin}/mcp`);

    // Try rank_priorities live in the MCP playground
    await page.locator('[data-demo="priorities"]').click();
    await expect(page.locator("#pg-req")).toContainText("rank_priorities");
    await expect(page.locator("#pg-res")).toContainText(/rows/);

    // Direct #api navigation opens the API tab right away
    await open(page, "/data#api");
    await expect(page.locator("#data-tab-api")).toBeVisible();
  });

  test("Legacy /v2?page=... URLs redirect cleanly to real routes", async ({
    page,
  }) => {
    await open(page, "/v2?page=priorities");
    await expect.poll(() => pathname(page)).toBe("/plan");
    await open(page, "/v2?page=agents&view=brief:seychelles");
    await expect.poll(() => pathname(page)).toBe("/research");
    expect(param(page, "brief")).toBe("seychelles");
    await open(page, "/v2?page=data");
    await expect.poll(() => pathname(page)).toBe("/data");
    await open(page, "/v2/?place=country:FRA");
    await expect.poll(() => pathname(page)).toBe("/map");
    expect(param(page, "place")).toBe("country:FRA");
  });

  for (const nay of [false, true]) {
    test(`draw an area and analyse it${nay ? " (sea grid missing)" : ""}`, async ({
      page,
      context,
      baseURL,
    }) => {
      test.skip(
        nay && !!process.env.EXPECT_PMTILES,
        "mock_v2=nay cookie only applies to the contract mock",
      );
      if (nay)
        await context.addCookies([
          { name: "mock_v2", value: "nay", url: baseURL! },
        ]);
      await open(page, "/map?at=10,20,2");
      // Hide details beforehand: place search stays visible on the map, and drawing re-opens details
      await page.locator("#details-toggle").click();
      await expect(page.locator("#details")).toBeHidden();
      await expect(page.locator("#place-input")).toBeVisible();
      await page.locator("#draw-btn").click();
      const box = (await page.locator("#map").boundingBox())!;
      const cx = box.x + box.width / 2;
      const cy = box.y + box.height / 3;
      for (const [dx, dy] of [
        [-60, -30],
        [60, -30],
        [0, 50],
      ])
        await page.mouse.click(cx + dx, cy + dy);
      await page.locator("#draw-finish").click();
      await expect.poll(() => param(page, "place")).toBe("drawn");
      await expect(page.locator("#details")).toBeVisible();
      await expect(page.locator("#place-name")).toHaveText(/drawn area/i);
      await expect(page.locator("#details .tabs")).toBeHidden();
      await expect(page.locator("#drawn-head-actions")).toBeVisible();
      const exportBox = (await page
        .locator("#drawn-export-btn")
        .boundingBox())!;
      const clearBox = (await page
        .locator("#drawn-clear-head-btn")
        .boundingBox())!;
      expect(Math.abs(exportBox.y - clearBox.y)).toBeLessThanOrEqual(4);
      await expect(page.locator("#draw-clear-btn")).toBeVisible();
      await expect(page.locator("#my-areas-sec")).toBeVisible();
      await expect(page.locator("#my-areas-list .stack-row")).toHaveCount(1);
      await expect(page.locator("#my-areas-h")).toContainText("Selected areas");

      if (nay) {
        await expect(page.locator("#details-body")).toContainText(
          /sea grid needed to analyse this area is missing/i,
        );
        await expect(page.locator("#details-body")).not.toContainText(/next data|not available yet/i);
      } else {
        await expect(page.locator("#details-body")).toContainText(
          /Approximate|0\.1°/,
        );
        await expect(
          page.locator("#details-body .area-grid .ctx-card").first(),
        ).toBeVisible();

        // Selecting another place keeps the drawn area in Layer Studio "Selected areas" and lists the place above it
        await page.locator("#place-input").fill("Fiji");
        await expect(
          page.locator("#place-results .place-opt").first(),
        ).toBeVisible();
        await page
          .locator("#place-results .place-opt")
          .first()
          .dispatchEvent("mousedown");
        await expect.poll(() => param(page, "place")).not.toBe("drawn");
        await expect(page.locator("#place-clear-btn")).toBeVisible();
        await expect(page.locator("#my-areas-list .stack-row")).toHaveCount(2);
        await expect(
          page.locator("#my-areas-list .sel-place-row"),
        ).toContainText(/Fiji/);
        await expect(page.locator("#my-areas-count")).toHaveText("2");

        // The place row's × clears the place back to Whole/World ocean and keeps the drawn area
        await page.locator("#my-areas-list .sel-place-row .mini-btn").click();
        await expect.poll(() => param(page, "place")).toBeNull();
        await expect(page.locator("#my-areas-list .sel-place-row")).toHaveCount(
          0,
        );
        await expect(page.locator("#my-areas-list .stack-row")).toHaveCount(1);
        await page
          .locator("#my-areas-list [data-area-id] .my-area-pick")
          .first()
          .click();
        await expect.poll(() => param(page, "place")).toBe("drawn");
      }
      await expect(page.locator("#details-body")).toContainText(/km²/);

      // Clear drawn area restores the Whole/World ocean strip (UX review 2026-12-14: one header
      // row until a place is picked) and hides Selected areas
      await page.locator("#drawn-clear-head-btn").click();
      await expect.poll(() => param(page, "place")).toBeNull();
      await expect(page.locator("#place-name")).toHaveText(
        /Whole ocean|World ocean/i,
      );
      await expect(page.locator("#details-expand")).toBeVisible();
      await expect(page.locator("#details .tabs")).toBeHidden();
      await expect(page.locator("#draw-clear-btn")).toBeHidden();
      await expect(page.locator("#my-areas-sec")).toBeHidden();

      // "Clear selection" on the map toolbar also clears a selected place (no drawn area needed)
      await page.locator("#place-input").fill("Fiji");
      await expect(
        page.locator("#place-results .place-opt").first(),
      ).toBeVisible();
      await page
        .locator("#place-results .place-opt")
        .first()
        .dispatchEvent("mousedown");
      await expect.poll(() => param(page, "place")).not.toBeNull();
      await expect(page.locator("#my-areas-sec")).toBeVisible();
      await page.locator("#draw-clear-btn").click();
      await expect.poll(() => param(page, "place")).toBeNull();
      await expect(page.locator("#draw-clear-btn")).toBeHidden();
      await expect(page.locator("#my-areas-sec")).toBeHidden();
    });
  }

  test("the v2 stylesheet keeps every colour in its token blocks", async () => {
    let css = readFileSync(
      new URL("../../frontend/src/v2/v2.css", import.meta.url),
      "utf8",
    );
    css = css.replace(/:root(\[[^\]]*\])?\s*\{[^}]*\}/g, "");
    const literal = css.match(/#[0-9a-f]{3,8}\b|rgba?\(|hsla?\(/gi) ?? [];
    expect(literal).toEqual([]);
  });

  test(
    "the classic view at /v1/ is unaffected",
    { tag: "@smoke" },
    async ({ page }) => {
      await page.goto("/v1/");
      await expect(page).toHaveTitle(/^Ocean Protection Gaps/);
      await expect(page.locator("#map")).toBeVisible();
      await expect(
        page.locator("script[src*='/src/v2/'], script[src*='assets/v2-']"),
      ).toHaveCount(0);
      // Its header link to v2: "Explore the full tool" next to Link goes to / (2026-12-13);
      // the other one is "Compare with neighbours" in the results row (tests/frontend/countries.spec.ts)
      const full = page.getByRole("link", { name: "Explore the full tool" });
      await expect(full).toHaveAttribute("href", "/");
      await full.click();
      await expect.poll(() => new URL(page.url()).pathname).toBe("/");
      await expect(page.locator("#page-home")).toBeVisible();
    },
  );
});

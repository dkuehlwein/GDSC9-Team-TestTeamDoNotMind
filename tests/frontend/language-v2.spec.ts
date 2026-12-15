// Page language on v2 (/, /map, /plan, /research, /data, /methods, /play; partner theme PT-6,
// 2026-12-14; frontend/src/i18n.ts, locales/fr.json). The same switch as the classic page: a globe
// button, ?lang=fr kept in every link, the choice saved in the browser under the key the classic
// page uses, never guessed from browser settings. English stays the default.
import { readFileSync } from "node:fs";
import { expect, test, type Page } from "./fixtures";

async function open(page: Page, path = "/") {
  await page.goto(path);
  await expect(page.locator("body")).toHaveAttribute("data-ready", "true", {
    timeout: 30_000,
  });
}
const lang = (page: Page) => new URL(page.url()).searchParams.get("lang");
const nav = (page: Page) =>
  page.getByRole("navigation", { name: /main|principal/i });

test.describe("v2: English stays the default", () => {
  test(
    "no ?lang= and nothing saved: English, and no lang in any link",
    { tag: "@smoke" },
    async ({ page }) => {
      await open(page, "/");
      await expect(page.locator("html")).toHaveAttribute("lang", "en");
      await expect(page.locator("#lang-current")).toHaveText("EN");
      await expect(
        nav(page).getByRole("link", { name: "Explore Map" }),
      ).toBeVisible();
      const hrefs = await page
        .locator("a[href^='/']:not(.lang-opt)")
        .evaluateAll((as) => as.map((a) => a.getAttribute("href")));
      expect(hrefs.filter((h) => h?.includes("lang="))).toEqual([]);
      await open(page, "/map?place=country:FRA");
      expect(lang(page)).toBeNull();
      await expect(page.locator("#details-body")).toContainText("Key figures");
    },
  );

  test("the browser's language is not used to guess", async ({ browser }) => {
    const ctx = await browser.newContext({ locale: "fr-FR" });
    const page = await ctx.newPage();
    await open(page, "/");
    await expect(page.locator("html")).toHaveAttribute("lang", "en");
    await ctx.close();
  });
});

test.describe("v2 in French", () => {
  test(
    "?lang=fr: French page, html lang, lang kept in links and in the URL as the view changes",
    { tag: "@smoke" },
    async ({ page }) => {
      await open(page, "/?lang=fr");
      await expect(page.locator("html")).toHaveAttribute("lang", "fr");
      await expect(page.locator("#lang-current")).toHaveText("FR");
      await expect(page).toHaveTitle(/Lacunes de protection de l’océan/);
      const link = nav(page).getByRole("link", { name: "Explorer la carte" });
      await expect(link).toHaveAttribute("href", "/map?lang=fr");
      // Classic v1 sits among the utility buttons since 2026-12-14 (UX review).
      await expect(page.locator("#classic-link")).toHaveAttribute(
        "href",
        "/v1/?lang=fr",
      );
      await expect(page.locator("#classic-link")).toContainText("v1 classique");
      await link.click();
      await expect.poll(() => new URL(page.url()).pathname).toBe("/map");
      expect(lang(page)).toBe("fr");
      await expect(page.locator("#studio")).toContainText("Studio des couches");
      // a pick rewrites the URL: the language stays in it, so a shared link opens in French
      await open(page, "/map?place=country:FRA&lang=fr");
      await expect(page.locator("#details-body")).toContainText(
        "Chiffres clés",
      );
      await page.getByRole("tab", { name: "Contexte complet" }).click();
      await expect
        .poll(() => new URL(page.url()).searchParams.get("tab"))
        .toBe("context");
      expect(lang(page)).toBe("fr");
      // French number style: a decimal comma before the per cent sign
      await expect(page.locator("#details-body")).toContainText(/\d,\d\u202f%/);
    },
  );

  test("the choice is saved and shared with the classic page; English switches back", async ({
    page,
  }) => {
    await open(page, "/?lang=fr");
    await open(page, "/plan");
    await expect(page.locator("html")).toHaveAttribute("lang", "fr");
    await page.goto("/v1/");
    await expect(page.locator("body")).toHaveAttribute("data-ready", "true", {
      timeout: 30_000,
    });
    await expect(page.locator("html")).toHaveAttribute("lang", "fr");
    await open(page, "/data");
    await page.locator("#lang-open").click();
    const panel = page.locator("#lang-panel");
    await expect(panel.getByRole("link", { name: "Français" })).toHaveAttribute(
      "aria-current",
      "true",
    );
    const english = panel.getByRole("link", { name: "English" });
    await expect(english).toHaveAttribute("hreflang", "en");
    await english.click();
    await expect(page.locator("html")).toHaveAttribute("lang", "en");
    expect(lang(page)).toBeNull();
    await expect(
      nav(page).getByRole("link", { name: "Data & Methods" }),
    ).toBeVisible();
    await open(page, "/");
    await expect(page.locator("html")).toHaveAttribute("lang", "en");
  });

  test("main screens show no untranslated interface text", async ({ page }) => {
    // Words of the v2 interface that must not be left in English. Names from the data (places,
    // sites, species), Field Brief and Research Lab texts and code samples stay as written.
    const english =
      /\b(Explore Map|Plan 30×30|Data & Methods|Layer Studio|Quick views|All layers|Key figures|Full context|Wildlife & sites|Ask the map|Draw area|Upload GeoJSON|Share|Theme|Display|Priority Leaderboard|Choose what to rank|Open questions|Field Briefs|Sources & Licences|On this page|How to cite|Ocean Case Files|Choose a case|Loading|Not measured here yet|Coming in next data update|protected|unprotected)\b/;
    for (const path of [
      "/?lang=fr",
      "/map?place=country:FRA&lang=fr",
      "/map?place=country:FRA&tab=context&lang=fr",
      "/plan?lang=fr",
      "/research?lang=fr",
      "/data?lang=fr",
      "/methods?lang=fr",
      "/play?lang=fr",
    ]) {
      await open(page, path);
      await page.waitForTimeout(800);
      const left = await page.evaluate((src) => {
        const re = new RegExp(src);
        const out: string[] = [];
        const w = document.createTreeWalker(
          document.body,
          NodeFilter.SHOW_TEXT,
        );
        let n: Node | null;
        while ((n = w.nextNode())) {
          const p = n.parentElement!;
          const s = (n.nodeValue ?? "").trim();
          if (
            !s ||
            p.closest(
              "script,style,svg,pre,code,[data-no-i18n],.maplibregl-ctrl-attrib,.chat-answer,.msg-user,[hidden],.brief-card,.brief-detail,.rq-card,.ev-card,.lead-card",
            )
          )
            continue;
          if (re.test(s)) out.push(s);
        }
        return out;
      }, english.source);
      expect(left, path).toEqual([]);
    }
  });

  test("example questions ask the v2 chat in French; the answer is shown as written", async ({
    page,
  }) => {
    let asked = "";
    await page.route("**/api/chat", async (route) => {
      asked = route.request().postDataJSON().messages.at(-1).content;
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          answer: "Environ 1 % des eaux des Fidji est protégé.",
          actions: [],
          tools: [],
        }),
      });
    });
    await open(page, "/map?lang=fr");
    await page.locator("#chat-toggle").click();
    await page
      .locator("#chat-examples")
      .getByRole("button", {
        name: "Quelle part des eaux des Fidji est protégée ?",
      })
      .click();
    await expect
      .poll(() => asked)
      .toBe("Quelle part des eaux des Fidji est protégée ?");
    await expect(page.locator("#chat-log")).toContainText(
      "Environ 1 % des eaux des Fidji est protégé.",
    );
    await expect(page.locator("#chat-input")).toHaveAttribute(
      "placeholder",
      /Posez votre question en français/,
    );
  });

  test("the v2 CSV keeps its column names and ids, with French notes and labels", async ({
    page,
  }) => {
    const csv = async (path: string) => {
      await open(page, path);
      await expect(
        page.locator("#details-body .stat-grid").first(),
      ).toBeVisible();
      const [dl] = await Promise.all([
        page.waitForEvent("download"),
        page.locator("#csv-btn").click(),
      ]);
      return readFileSync((await dl.path())!, "utf8").split("\n");
    };
    const en = await csv("/map?place=country:ARG");
    const fr = await csv("/map?place=country:ARG&lang=fr");
    expect(en[1]).toMatch(
      /^# Cite as: Ocean Protection Gaps, data release \S+, .+\/methods/,
    );
    expect(fr[1]).toMatch(
      /^# Citer comme : Ocean Protection Gaps, version des données \S+, .+\/methods/,
    );
    expect(fr[2]).toMatch(/^# Indicatif seulement/);
    const header = en.findIndex((l) =>
      l.startsWith("place,place_id,section,measure,measure_id"),
    );
    expect(header).toBeGreaterThan(0);
    expect(fr[header]).toBe(en[header]);
    expect(fr.length).toBe(en.length);
    // machine columns (ids, values, statuses) are the same; the section is French
    const cells = (line: string) =>
      [...line.matchAll(/("(?:[^"]|"")*"|[^,]*)(?:,|$)/g)]
        .map((m) => m[1])
        .slice(0, -1);
    const col = (rows: string[], i: number) =>
      rows
        .slice(header + 1)
        .filter(Boolean)
        .map((r) => cells(r)[i]);
    for (const i of [1, 4, 5, 6, 7])
      expect(col(fr, i), `column ${i}`).toEqual(col(en, i));
    expect(fr.join("\n")).toContain("Valeur pour la faune");
  });

  test("classic page in French downloads its report in French; English links are unchanged", async ({
    page,
  }) => {
    await page.goto("/v1/?place=country:FRA");
    await expect(page.locator("body")).toHaveAttribute("data-ready", "true", {
      timeout: 30_000,
    });
    const enHref = await page.locator("#export-csv").getAttribute("href");
    expect(enHref).not.toContain("lang=");
    await page.goto("/v1/?place=country:FRA&lang=fr");
    await expect(page.locator("body")).toHaveAttribute("data-ready", "true", {
      timeout: 30_000,
    });
    await expect(page.locator("#export-csv")).toHaveAttribute(
      "href",
      `${enHref}&lang=fr`,
    );
  });

  test("Ocean Case Files in French", async ({ page }) => {
    await open(page, "/play?lang=fr");
    await expect(page.locator("#page-play")).toContainText(
      "Le prochain parc marin des Fidji",
    );
    await expect(page.locator("#page-play")).toContainText(
      "Dossiers de l’océan",
    );
  });
});

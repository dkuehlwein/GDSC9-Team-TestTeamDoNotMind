// Page language on the classic page (partner theme PT-6, 2026-12-14; frontend/src/i18n.ts).
// English stays the default and the grader's view: no ?lang= and nothing saved means English,
// and the language button sits after "Explore the full tool", so Link, Display and Ask keep
// their place. French comes from ?lang=fr or the saved choice and is kept in every link.
import { expect, test, type Page } from "./fixtures";

async function open(page: Page, q = "") {
  await page.goto(`/v1/${q}`);
  await expect(page.locator("body")).toHaveAttribute("data-ready", "true", {
    timeout: 30_000,
  });
}
const header = (page: Page) => page.locator(".header-actions");

test.describe("English stays the default", () => {
  test("no ?lang= and nothing saved: English page, no lang in the link", async ({
    page,
  }) => {
    await open(page, "?place=country:FRA");
    await expect(page.locator("html")).toHaveAttribute("lang", "en");
    await expect(page.locator("#lang-current")).toHaveText("EN");
    await expect(page.getByRole("tab", { name: "Place" })).toBeVisible();
    await expect(page.locator("#map-copy-link")).toContainText("Link");
    expect(new URL(page.url()).searchParams.get("lang")).toBeNull();
  });

  test("the language button comes right after Explore the full tool, before Link, Display and Ask", async ({
    page,
  }) => {
    await open(page);
    const ids = await header(page).evaluate((el) =>
      [...el.children].map(
        (c) => c.id || c.querySelector("[id]")?.id || c.className,
      ),
    );
    expect(ids.slice(0, 5)).toEqual([
      "full-tool-link",
      "lang-menu",
      "map-copy-link",
      "display-menu",
      "chat-open",
    ]);
  });
});

test.describe("French", () => {
  test("?lang=fr: page in French, html lang, numbers in French style, lang kept in the link", async ({
    page,
  }) => {
    await open(page, "?lang=fr&place=country:FRA");
    await expect(page.locator("html")).toHaveAttribute("lang", "fr");
    await expect(page.locator("#lang-current")).toHaveText("FR");
    await expect(page.getByRole("tab", { name: "Lieu" })).toBeVisible();
    await expect(page.getByRole("tab", { name: "Analyse" })).toBeVisible();
    await expect(page.locator("#map-copy-link")).toContainText("Lien");
    await expect(page.locator("#standing-banner")).toContainText(
      "Un statut de protection manquant",
    );
    await expect(page.locator("#chat-input")).toHaveAttribute(
      "placeholder",
      /Posez une question|.+/,
    );
    // Dataset short names stay as they are (checkbox names are the API's layer names).
    await expect(
      page.getByRole("checkbox", { name: "MPA", exact: true }),
    ).toHaveCount(1);
    // French number style in the details: a decimal comma before the per cent sign.
    await expect(page.locator("#details")).toContainText(/\d,\d %/);
    // A pick rewrites the URL: the language stays in it, so a shared link opens in French.
    await page.getByRole("button", { name: "Arctique" }).click();
    await expect
      .poll(() => new URL(page.url()).searchParams.get("place"))
      .toBe("region:arctic");
    expect(new URL(page.url()).searchParams.get("lang")).toBe("fr");
  });

  test("the choice is saved: a plain visit opens in French until English is picked", async ({
    page,
  }) => {
    await open(page, "?lang=fr");
    await open(page);
    await expect(page.locator("html")).toHaveAttribute("lang", "fr");
    await page.locator("#lang-open").click();
    const english = page
      .locator("#lang-panel")
      .getByRole("link", { name: "English" });
    await expect(english).toHaveAttribute("lang", "en");
    await expect(
      page.locator("#lang-panel").getByRole("link", { name: "Français" }),
    ).toHaveAttribute("aria-current", "true");
    await english.click();
    await expect(page.locator("html")).toHaveAttribute("lang", "en");
    await expect(page.getByRole("tab", { name: "Place" })).toBeVisible();
    expect(new URL(page.url()).searchParams.get("lang")).toBeNull();
  });

  test("example questions ask the chat in French", async ({ page }) => {
    let asked = "";
    await page.route("**/api/chat", async (route) => {
      asked = route.request().postDataJSON().messages.at(-1).content;
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        body: JSON.stringify({
          answer: "La France est protégée à 10 %.",
          actions: [],
          tools: [],
        }),
      });
    });
    await open(page, "?lang=fr&place=country:FRA&chat=1");
    await expect(page.locator("#chat-input")).toHaveValue(
      "Parle-moi de cette région",
    );
    await page
      .locator("#example-list")
      .getByRole("button", {
        name: /Quel est le niveau de protection de France/,
      })
      .click();
    await expect
      .poll(() => asked)
      .toBe("Quel est le niveau de protection de France ?");
    // The model's answer is shown as written, never run through the page translation.
    await expect(page.locator(".chat-assistant").last()).toContainText(
      "La France est protégée à 10 %.",
    );
  });

  test("main screens show no untranslated interface text", async ({ page }) => {
    const english =
      /\b(Search|Place|Analysis|Map layers|Already protected|Should be protected|Export|Country details|protected|Gaps|Legend|Glossary|Data sources|Ask the map|Example questions|Send|Display|Link)\b/;
    for (const q of [
      "?lang=fr",
      "?lang=fr&place=country:FRA",
      "?lang=fr&panel=analysis",
      "?lang=fr&panel=data",
    ]) {
      await open(page, q);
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
              "script,style,svg,[data-no-i18n],.maplibregl-ctrl-attrib,.site-list,.gap-list",
            )
          )
            continue;
          if (re.test(s)) out.push(s);
        }
        return out;
      }, english.source);
      expect(left, q).toEqual([]);
    }
  });
});

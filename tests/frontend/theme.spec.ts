// Colour scheme: one set of theme tokens, applied the same way in light and dark mode.
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { expect, test, type Page } from "./fixtures";

const CSS = fileURLToPath(new URL("../../frontend/src/style.css", import.meta.url));

async function open(page: Page, query = "") {
  await page.goto(`/v1/${query}`);
  await expect(page.locator("body")).toHaveAttribute("data-ready", "true", { timeout: 30_000 });
}

/** In-page: every visible text element, its colour and the first opaque background behind it. */
function textContrasts() {
  const parse = (c: string) => {
    const m = c.match(/rgba?\(([^)]+)\)/);
    if (!m) return null;
    const [r, g, b, a = "1"] = m[1].split(/[ ,/]+/).filter(Boolean);
    return { r: +r, g: +g, b: +b, a: +a };
  };
  const lum = ({ r, g, b }: { r: number; g: number; b: number }) => {
    const f = (v: number) => ((v /= 255) <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
  };
  const bgOf = (el: Element | null) => {
    for (; el; el = el.parentElement) {
      const c = parse(getComputedStyle(el).backgroundColor);
      if (c && c.a >= 0.85) return c;
    }
    return null;
  };
  const dimmed = (el: Element | null) => {
    for (; el; el = el.parentElement) {
      if (+getComputedStyle(el).opacity < 1 || (el as HTMLButtonElement).disabled) return true;
    }
    return false;
  };
  const out: { text: string; cls: string; ratio: number }[] = [];
  const roots = document.querySelectorAll(".sidebar, .details, .site-header, .map-controls, .map-topright, .map-legend");
  for (const root of roots) {
    for (const el of root.querySelectorAll<HTMLElement>("*")) {
      const own = [...el.childNodes].some((n) => n.nodeType === 3 && n.textContent!.trim());
      if (!own || !el.offsetParent || dimmed(el) || !/\w/.test(el.textContent!)) continue;
      const fg = parse(getComputedStyle(el).color);
      const bg = bgOf(el);
      if (!fg || !bg) continue;
      const [hi, lo] = [lum(fg), lum(bg)].sort((a, b) => b - a);
      out.push({ text: el.textContent!.trim().slice(0, 40), cls: el.className.toString(), ratio: (hi + 0.05) / (lo + 0.05) });
    }
  }
  return out;
}

// The OS setting (theme Auto), and a theme forced in the Display menu against the OS (saved in
// localStorage, applied by index.html before first paint).
const CASES = [
  { name: "light mode", os: "light", scheme: "light" },
  { name: "dark mode", os: "dark", scheme: "dark" },
  { name: "forced light on a dark OS", os: "dark", scheme: "light", forced: "light" },
  { name: "forced dark on a light OS", os: "light", scheme: "dark", forced: "dark" },
] as const;

for (const c of CASES) {
  const scheme = c.scheme;
  test.describe(c.name, () => {
    test.use({ colorScheme: c.os });
    if ("forced" in c)
      test.beforeEach(async ({ page }) => {
        await page.addInitScript((t) => localStorage.setItem("gap-theme", t), c.forced);
      });

    test("panels, strip and map controls share one surface tone", async ({ page }) => {
      await open(page, "?place=country:FRA&panel=analysis");
      const lums = await page.evaluate(() => {
        const l = (sel: string) => {
          const el = document.querySelector(sel);
          if (!el) return null;
          const m = getComputedStyle(el).backgroundColor.match(/\d+(\.\d+)?/g)!.map(Number);
          return (0.2126 * m[0] + 0.7152 * m[1] + 0.0722 * m[2]) / 255;
        };
        return { sidebar: l(".sidebar"), details: l(".details"), card: l(".card"), zoom: l(".zoom .ctrl"), btn: l(".btn") };
      });
      for (const [name, v] of Object.entries(lums)) {
        expect(v, name).not.toBeNull();
        if (scheme === "dark") expect(v!, `${name} is dark`).toBeLessThan(0.25);
        else expect(v!, `${name} is light`).toBeGreaterThan(0.8);
      }
    });

    test("all visible text is readable on its background (WCAG AA 4.5:1)", async ({ page }) => {
      for (const panel of ["place", "layers", "data"]) {
        await open(page, `?place=country:FRA&panel=${panel}`);
        await expect(page.locator(".stat").first()).toBeVisible();
        const bad = (await page.evaluate(textContrasts)).filter((r) => r.ratio < 4.5);
        expect(bad, `${panel}: ${JSON.stringify(bad.slice(0, 10), null, 1)}`).toEqual([]);
      }
      // The Display menu panel (inside the header) when open.
      await page.locator("#display-open").click();
      await expect(page.locator("#display-panel")).toBeVisible();
      const bad = (await page.evaluate(textContrasts)).filter((r) => r.ratio < 4.5);
      expect(bad, `display menu: ${JSON.stringify(bad.slice(0, 10), null, 1)}`).toEqual([]);
    });

    test("the base map follows the theme", async ({ page }) => {
      await open(page);
      await expect(page.locator("html")).toHaveAttribute("data-theme", scheme);
      const ocean = await page.evaluate(() => (window as any).__gap.map.getPaintProperty("background", "background-color"));
      const token = await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue("--map-ocean").trim());
      expect(String(ocean)).toBe(token);
    });
  });
}

test("style.css: literal colours only inside the theme token blocks", { tag: "@smoke" }, () => {
  const css = readFileSync(CSS, "utf8")
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/url\("data:[^"]*"\)/g, "");
  // Drop the token blocks (:root and :root[data-theme=...]) and the print sheet (black on white by design).
  const rules = css
    .replace(/:root(\[[^\]]*\])?\s*\{[^}]*\}/g, "")
    .replace(/@media print\s*\{[\s\S]*?\n\}/, "");
  const literals = rules.match(/#[0-9a-fA-F]{3,8}\b|rgba?\([^)]*\)/g) ?? [];
  expect(literals).toEqual([]);
});

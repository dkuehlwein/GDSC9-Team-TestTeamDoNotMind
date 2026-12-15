import { afterEach, describe, expect, it } from "vitest";
import {
  localNumbers,
  setLangForTest,
  t,
  tr,
  trData,
  urlFor,
  useLanguagePack,
  withLang,
  type LanguagePack,
} from "./i18n";
import fr from "./locales/fr.json";

const FR = fr as unknown as LanguagePack;
const FR_STRINGS = FR.strings;
useLanguagePack("fr", FR);

afterEach(() => setLangForTest("en"));

describe("English (the default) changes nothing", () => {
  it("tr, t and numbers return the English text", () => {
    expect(tr("Map layers")).toBe("Map layers");
    expect(t("Tell me about {name}", { name: "France" })).toBe("Tell me about France");
    expect(localNumbers("7,607,834 km² · 79.8%")).toBe("7,607,834 km² · 79.8%");
  });
});

describe("French", () => {
  it("translates exact strings, keeping spaces around them", () => {
    setLangForTest("fr");
    expect(tr("Map layers")).toBe("Couches");
    expect(tr("  Link ")).toBe("  Lien ");
    // the standing banner is written over two lines in the HTML
    expect(
      tr(
        "A missing protection status does not mean an area isn't important.\n   Findings are indicative only, not a recommendation to protect an area.",
      ),
    ).toMatch(/^Un statut/);
  });

  it("fills patterns and formats numbers the French way", () => {
    setLangForTest("fr");
    expect(tr("7,607,834 km² of 9,534,292 km²")).toBe("7 607 834 km² sur 9 534 292 km²");
    expect(tr("Stats for Arctic: 29.3% protected.")).toBe("Statistiques pour Arctique : 29,3 % protégé.");
    expect(tr("Gaps (40)")).toBe("Lacunes (40)");
    expect(tr("High · 0.16 h/km²/yr")).toBe("Élevée · 0,16 h/km²/an");
    // each part of a " · " line on its own
    expect(tr("MPAs 79.8% · OECMs 0.00%")).toBe("MPA 79,8 % · OECM 0,00 %");
  });

  it("leaves ids, dates, versions and unknown text alone", () => {
    setLangForTest("fr");
    expect(tr("2026-12-13.2")).toBe("2026-12-13.2");
    expect(tr("Wallis and Futuna IMMA")).toBe("Wallis and Futuna IMMA");
    expect(localNumbers("v5 (2024-10-10) · 0.1 degree")).toBe("v5 (2024-10-10) · 0.1 degree");
  });

  it("is stable: translating a translated text changes nothing", () => {
    setLangForTest("fr");
    for (const s of [
      ": Share covered by fully or highly protected zones (MPAtlas, MPA Guide levels).",
      "Gaps (40)",
      "79.8%",
    ]) {
      const once = tr(s);
      expect(tr(once)).toBe(once);
    }
  });

  it("t() asks the chat in French", () => {
    setLangForTest("fr");
    expect(t("Tell me about {name}", { name: "France" })).toBe("Parle-moi de France");
    expect(t("Tell me about this region")).toBe("Parle-moi de cette région");
  });

  it("every entry has a non-empty French text and every pattern is anchored", () => {
    for (const [en, fr] of Object.entries(FR_STRINGS)) expect(fr.trim(), en).not.toBe("");
    for (const [src] of FR.patterns) expect(src.startsWith("^") && src.endsWith("$"), src).toBe(true);
  });
});

describe("urlFor", () => {
  it("sets ?lang= for French and drops it for English, keeping the view", () => {
    expect(urlFor("fr", "https://x.test/v1/?place=country:FRA&layers=ebsa,kba")).toBe(
      "/v1/?place=country:FRA&layers=ebsa,kba&lang=fr",
    );
    expect(urlFor("en", "https://x.test/v1/?place=country:FRA&lang=fr")).toBe("/v1/?place=country:FRA");
  });
});

// v2 pages (PT-6, 2026-12-14): number templates, in-site links, server texts.
describe("v2 in French", () => {
  it("number templates match the same text with other figures", () => {
    setLangForTest("fr");
    expect(tr("178 features · as of 2026-11-01")).toBe("178 entités · au 2026-11-01");
    expect(tr("12 features · as of 2025-03-07")).toBe("12 entités · au 2025-03-07");
    expect(tr("1,234 of 5,678")).toBe("1\u202f234 sur 5\u202f678");
    expect(tr("Step 3 of 4")).toBe("Étape 3 sur 4");
    // plural by count (a pattern, not a template)
    expect(tr("1 ranked in this scope")).toBe("1 classé dans ce périmètre");
    expect(tr("10 ranked in this scope")).toBe("10 classés dans ce périmètre");
  });

  it("names inside patterns use their own entry; data names stay as they are", () => {
    setLangForTest("fr");
    expect(tr("Opacity of Marine protected areas")).toBe("Opacité : Aires marines protégées");
    expect(tr("What holds Fiji back")).toBe("Ce qui freine Fiji");
    expect(tr("Arctic Ocean Ecologically Significant Area 4")).toBe("Arctic Ocean Ecologically Significant Area 4");
  });

  it("every French text is stable (the page observer may see it again)", () => {
    setLangForTest("fr");
    const unstable: string[] = [];
    for (const [en, fr] of Object.entries(FR_STRINGS)) {
      // the French text as the page shows it (numbers filled in, French number style)
      const once = tr(/\{\d\}/.test(en) ? fr.replace(/\{(\d)\}/g, (_, i: string) => String(7 + Number(i))) : en);
      if (tr(once) !== once) unstable.push(`${en} -> ${once} -> ${tr(once)}`);
    }
    expect(unstable).toEqual([]);
  });

  it("t() fills a French template and keeps names", () => {
    setLangForTest("fr");
    expect(t("How much of Fiji's waters is protected?")).toBe("Quelle part des eaux des Fidji est protégée ?");
    expect(t("{n} hours a year", { n: "86,038" })).toBe("86\u202f038 heures par an");
  });

  it("trData translates server texts with an entry and leaves ids and names alone", () => {
    setLangForTest("fr");
    const c = trData({
      id: "fiji-next-park",
      title: "Fiji's next marine park",
      place: { place_id: "country:FJI", name: "Fiji" },
      candidates: [{ site_id: "kba:31011", name: "Ringgold Islands Marine" }],
      minutes: 5,
    });
    expect(c).toEqual({
      id: "fiji-next-park",
      title: "Le prochain parc marin des Fidji",
      place: { place_id: "country:FJI", name: "Fiji" },
      candidates: [{ site_id: "kba:31011", name: "Ringgold Islands Marine" }],
      minutes: 5,
    });
    setLangForTest("en");
    const en = { title: "Fiji's next marine park" };
    expect(trData(en)).toBe(en);
  });
});

describe("withLang", () => {
  it("adds ?lang= to in-site page links only", () => {
    expect(withLang("/map?place=country:FRA", "fr")).toBe("/map?place=country:FRA&lang=fr");
    expect(withLang("/methods#m-cite", "fr")).toBe("/methods?lang=fr#m-cite");
    expect(withLang("/v1/", "fr")).toBe("/v1/?lang=fr");
    expect(withLang("/map?lang=fr", "fr")).toBe("/map?lang=fr");
    for (const keep of ["/api/report?place_id=x", "/mcp", "/llms.txt", "https://x.test/map", "//x.test/", "#top"])
      expect(withLang(keep, "fr")).toBe(keep);
    expect(withLang("/map?place=country:FRA", "en")).toBe("/map?place=country:FRA");
  });
});

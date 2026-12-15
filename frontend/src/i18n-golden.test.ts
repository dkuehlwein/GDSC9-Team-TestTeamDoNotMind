// Safety net for the language files (docs/wiki/language-packs.md): i18n-golden.fr.json holds
// [English, tr(), t() if it differs] for every French entry, sample texts for every pattern and
// the strings the tests use, recorded from the French as it was before it moved out of
// TypeScript (2026-12-14). A change to fr.json that alters one of these outputs fails here;
// if the change is intended, update the row.
import { afterAll, describe, expect, it } from "vitest";
import { setLangForTest, t, tr, useLanguagePack, type LanguagePack } from "./i18n";
import golden from "./i18n-golden.fr.json";
import fr from "./locales/fr.json";

const pack = fr as unknown as LanguagePack;
const rows = golden as unknown as [string, string, string?][];

describe("French output is unchanged (golden)", () => {
  afterAll(() => setLangForTest("en"));
  it("tr() and t() give the recorded text", () => {
    useLanguagePack("fr", pack);
    setLangForTest("fr");
    const keys = new Set(Object.keys(pack.strings));
    const diff: string[] = [];
    for (const [en, outTr, outT] of rows) {
      const a = tr(en);
      if (a !== outTr) diff.push(`tr ${JSON.stringify(en)}: ${JSON.stringify(a)} != ${JSON.stringify(outTr)}`);
      if (keys.has(en)) {
        const b = t(en);
        const want = outT ?? outTr;
        if (b !== want) diff.push(`t ${JSON.stringify(en)}: ${JSON.stringify(b)} != ${JSON.stringify(want)}`);
      }
    }
    expect(rows.length).toBeGreaterThan(5000);
    expect(diff.slice(0, 20)).toEqual([]);
  });
});

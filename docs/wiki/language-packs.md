# Language files (PT-6)

English is the source text and is written in the code as plain English. Every other language is one
JSON file, `frontend/src/locales/<code>.json`, keyed by that English text. The build turns each file
into a hashed asset (`/assets/fr-….json`, long-cached like the JS), and `frontend/src/i18n.ts`
fetches only the active language's file before any module uses `t()`/`tr()` (a top-level `await`).
English fetches nothing. If the fetch fails the page stays English. A text with no entry stays
English too. A language file holds no code, only data, and `i18n.ts` holds no language's text.

## Format

```json
{
  "strings":  { "Map layers": "Couches", "{0} features · as of {1}-{2}-{3}": "{0} entités · au {1}-{2}-{3}" },
  "patterns": [["^MPAs (\\S+)$", "", "MPA $1"],
               ["^Tell me about (.+)$", "", ["fn", ["_", "n"], ["cat", "Parle-moi de ", ["name", ["v", "n"]]]]]],
  "tables":   { "FR_LEVEL": { "Low": "Faible" } },
  "helpers":  { "area": ["fn", ["a"], ["?", ["===", ["v", "a"], "the ocean"], "l’océan", ["name", ["v", "a"]]]] }
}
```

- `strings`: English text as the page shows it (spaces collapsed) → translation. A key with `{0}`,
  `{1}`, … is a number template: it matches the same text with any numbers in those places, and the
  translation uses the same `{i}` in any order. Templates win over patterns.
- `patterns`: tried in order after `strings`, each `[regex source, flags, replacement]`, anchored
  `^…$`. A string replacement works like `String.replace` (`$1`). An array replacement is an
  expression over the captures, for texts that need a lookup, a plural or a nested name: the small
  expression language is documented on `Expr` in `i18n.ts` (`cat` joins parts, `v` reads a capture,
  `name` translates a name that has its own entry, `t` reads a table, `?` / `===` / `num` for
  plurals, `call` for a few string methods). It is evaluated, never `eval`ed.
- `tables` and `helpers`: shared lookups (`["t", "DRIVER_FR"]`) and small functions (`["h", "area", x]`)
  the patterns use.

French number style (no-break spaces in thousands, decimal comma before units, a space before
`%`) is applied by `localNumbers()` in `i18n.ts` for every language except English.

## Add a language

1. Copy `fr.json` to `xx.json` and translate the values (keys stay English; keep `{0}` and `$1`).
2. Add `xx` to `Lang` and to `LANGS` in `frontend/src/i18n.ts` (named in its own language).
3. If its number style differs from French, extend `localNumbers()`.

## Find missing strings

- `tests/frontend/language.spec.ts` (classic `/v1/`) and `tests/frontend/language-v2.spec.ts` (v2
  pages) open the main screens in French and list any English left; run them in the mock suite.
- `frontend/src/i18n.test.ts` checks every entry has a translation, every pattern is anchored and
  every translation is stable when the page observer sees it again.
- `frontend/src/i18n-golden.test.ts` compares `tr()`/`t()` against `i18n-golden.fr.json`, recorded
  from the French before it moved out of TypeScript (2026-12-14). A wording change in `fr.json`
  fails it on purpose: update that row of the golden file in the same change.

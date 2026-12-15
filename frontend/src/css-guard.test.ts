// CSS guard (2026-12-14): sizes, spacing and corners come from the tokens in visual-identity.md.
// Strict files must use only tokens. The big legacy files may not get worse: each has a
// baseline count of raw values, and a new raw value fails the test. Lower the baseline when you
// clean a file up (the failure message tells you the new number); never raise it.
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const SRC = fileURLToPath(new URL(".", import.meta.url));

/** Files that may use tokens only (the detail panels of v1 and v2). */
const STRICT = ["details.css", "v2/details.css"];
/** Legacy files: the most raw values allowed. Lower these, never raise them. */
const BASELINE: Record<string, number> = {
  "style.css": 277,
  "v2/v2.css": 496,
};

const SPACING = /^(padding|margin|gap|row-gap|column-gap)(-(top|right|bottom|left|inline|block)(-(start|end))?)?$/;
const OK_WORDS = new Set(["0", "0px", "auto", "inherit", "initial", "unset", "1px", "-1px", "2px", "-2px"]);
const OK_RADIUS = new Set(["0", "6px", "999px", "50%", "inherit"]);

/** Every raw (non-token) size in a stylesheet, as "property: value" strings. */
export function rawValues(css: string): string[] {
  const out: string[] = [];
  const body = css.replace(/\/\*[\s\S]*?\*\//g, "");
  for (const m of body.matchAll(/(?:^|[;{\s])([a-z-]+)\s*:\s*([^;{}]+)/g)) {
    const prop = m[1];
    const value = m[2].trim().replace(/\s*!important$/, "");
    if (prop.startsWith("--")) continue;
    // Drop tokens and calc() wrappers; what is left must be an allowed word or a bare number.
    const rest = value
      .replace(/var\(--[a-z0-9-]+\)/g, " ")
      .replace(/calc\(|\)/g, " ")
      .split(/[\s,]+/)
      .filter((w) => w && !/^[-+*/]$/.test(w) && !/^-?\d*\.?\d+$/.test(w));
    if (prop === "font-size") {
      if (!/^var\(--fs-\d\)$/.test(value) && value !== "inherit") out.push(`${prop}: ${value}`);
    } else if (SPACING.test(prop)) {
      if (rest.some((w) => !OK_WORDS.has(w))) out.push(`${prop}: ${value}`);
    } else if (prop === "border-radius") {
      if (rest.some((w) => !OK_RADIUS.has(w))) out.push(`${prop}: ${value}`);
    }
  }
  return out;
}

const read = (f: string) => readFileSync(SRC + f, "utf8");

describe("css guard", () => {
  it("parses tokens, calc and hairlines as clean", () => {
    expect(rawValues(".a{padding:var(--sp-2) var(--sp-3);margin:0 auto;gap:calc(var(--sp-1) * 2)}")).toEqual([]);
    expect(rawValues(".a{font-size:var(--fs-2);border-radius:var(--r);border-radius:999px}")).toEqual([]);
    expect(rawValues(".a{padding:7px 10px;font-size:13px}")).toEqual(["padding: 7px 10px", "font-size: 13px"]);
    expect(rawValues("@media (max-width:480px){.a{margin-top:0.3rem}}")).toEqual(["margin-top: 0.3rem"]);
  });

  for (const f of STRICT) {
    it(`${f} uses tokens only`, () => {
      expect(rawValues(read(f))).toEqual([]);
    });
  }

  for (const [f, max] of Object.entries(BASELINE)) {
    it(`${f} has no new raw sizes (baseline ${max})`, () => {
      const n = rawValues(read(f)).length;
      expect(n, `${f}: ${n} raw sizes, baseline ${max}. Use --sp-*/--fs-*/--r tokens.`).toBeLessThanOrEqual(max);
    });
  }
});

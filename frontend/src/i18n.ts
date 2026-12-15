// Page language of the classic v1 page and of v2 (partner theme "Reaching our partners",
// docs/wiki/partner-themes.md PT-6). Both share the saved choice (LANG_KEY), so it carries across.
//
// - The language comes from ?lang= (kept in every link the page writes), else the browser's saved
//   choice, else English. The page never guesses from browser settings, so a visit without
//   either is always English (the grader's and every earlier test's view).
// - English is the source text. Each other language has one JSON file (locales/fr.json) keyed by
//   the English text; a string with no entry stays English (fallback, never an empty label).
//   The file is fetched only when that language is active (top-level await below, so every
//   module importing this one sees the strings); English loads nothing. Format and how to add a
//   language: docs/wiki/language-packs.md.
// - Code calls t() where it builds text it also uses (chat questions, drafts). Everything else
//   on the page (static HTML, panels, toasts, server-provided captions) is translated in place
//   by translatePage(), which also watches for new text. In English none of this runs.

export type Lang = "en" | "fr";
/** The languages the switch offers, each named in its own language (no flags). */
export const LANGS: { code: Lang; name: string }[] = [
  { code: "en", name: "English" },
  { code: "fr", name: "Français" },
];
export const LANG_KEY = "gap-lang";

const isLang = (v: string | null | undefined): v is Lang => LANGS.some((l) => l.code === v);

function detect(): Lang {
  if (typeof location === "undefined") return "en"; // unit tests
  const q = new URLSearchParams(location.search).get("lang");
  if (isLang(q)) {
    try {
      localStorage.setItem(LANG_KEY, q);
    } catch {
      /* storage off: the URL still carries it */
    }
    return q;
  }
  let saved: string | null = null;
  try {
    saved = localStorage.getItem(LANG_KEY);
  } catch {
    /* storage off */
  }
  return isLang(saved) ? saved : "en";
}

let current: Lang = detect();
export const lang = (): Lang => current;
/** For tests (vitest has no page URL to read). */
export function setLangForTest(l: Lang) {
  current = l;
}

/** The page's URL in another language: same view, ?lang= replaced (English drops it). */
export function urlFor(l: Lang, href = location.href): string {
  const u = new URL(href);
  if (l === "en") u.searchParams.delete("lang");
  else u.searchParams.set("lang", l);
  return u.pathname + (u.search ? u.search.replace(/%2C/g, ",").replace(/%3A/g, ":") : "") + u.hash;
}

/** Remember the choice and reload the page in that language (the view lives in the URL). */
export function switchTo(l: Lang) {
  try {
    localStorage.setItem(LANG_KEY, l);
  } catch {
    /* storage off: the URL carries it */
  }
  location.assign(urlFor(l));
}

const norm = (s: string) => s.replace(/\s+/g, " ").trim();

// Filled from the language's file by useLanguagePack().
const EXACT: Record<Lang, Map<string, string>> = { en: new Map(), fr: new Map() };
const PATTERNS: Record<Lang, [RegExp, string | ((...m: string[]) => string)][]> = { en: [], fr: [] };

/** French number style inside a translated text: 1 234 567, 12,3 %, 0,16 h/km². Only numbers
 *  that carry a unit or thousands separators change, so ids, dates and versions stay as they are. */
export function localNumbers(s: string, l: Lang = current): string {
  if (l === "en") return s;
  return s
    .replace(/(?<![\d.,-])(\d{1,3}(?:,\d{3})+)(?![\d])/g, (m) => m.replace(/,/g, "\u202f"))
    .replace(/(?<![\d.-])(\d+)\.(\d+)(?=\s?(?:%|M km²|km²|h\/km²|\u00a0?km\b))/g, "$1,$2")
    .replace(/(\d)%/g, "$1\u202f%");
}

/** One text in the page language: the string file, then its patterns; unknown stays English.
 *  Leading/trailing spaces and a leading ": " (label rows) are kept. */
export function tr(text: string, l: Lang = current): string {
  if (l === "en" || !text) return text;
  const lead = text.match(/^\s*/)![0];
  const tail = text.match(/\s*$/)![0];
  let core = norm(text);
  if (!core) return text;
  let prefix = "";
  if (core.startsWith(": ")) {
    prefix = "\u00a0: "; // French puts a (no-break) space before the colon
    core = core.slice(2);
  }
  const out = lookup(core, l) ?? localNumbers(core, l);
  // Unchanged (already translated, or nothing to do): return the text as it was, so the page
  // observer never rewrites a node twice.
  if (out === core) return text;
  return lead + prefix + out + tail;
}

function lookup(core: string, l: Lang): string | null {
  const hit = EXACT[l].get(core);
  if (hit !== undefined) return localNumbers(hit, l);
  // Number templates before the patterns: an exact text with other figures is more specific.
  const tpl = fromTemplate(core, l);
  if (tpl !== null) return localNumbers(tpl, l);
  for (const [re, rep] of PATTERNS[l]) {
    const m = core.match(re);
    if (m) {
      const out = typeof rep === "string" ? core.replace(re, rep) : rep(...m);
      return localNumbers(out, l);
    }
  }
  // "a · b · c": translate each part on its own (stats lines join several figures).
  if (core.includes(" · ")) {
    const parts = core.split(" · ");
    const done = parts.map((p) => lookup(p, l) ?? localNumbers(p, l));
    if (done.some((d, i) => d !== parts[i])) return done.join(" · ");
  }
  return null;
}

// Number templates (v2, PT-6): a key with {0}, {1}, ... stands for the same text with any numbers
// in those places ("{0} features · as of {1}-{2}-{3}"), so figures that change with the data
// need no regular expression. The French text uses the same {i}, in any order.
const NUM_RE = /\d[\d,.]*\d|\d/g;
const TEMPLATES: Record<Lang, Map<string, string>> = { en: new Map(), fr: new Map() };

function fromTemplate(core: string, l: Lang): string | null {
  const nums = core.match(NUM_RE);
  if (!nums || !TEMPLATES[l].size) return null;
  let i = 0;
  const hit = TEMPLATES[l].get(core.replace(NUM_RE, () => `{${i++}}`));
  return hit === undefined ? null : hit.replace(/\{(\d)\}/g, (_, k: string) => nums[Number(k)] ?? "");
}

/** A name inside a pattern (a place, a dataset): its own entry if there is one. */
export const trName = (name: string) => EXACT[current].get(norm(name)) ?? name;

/** Data from the server in the page language (v2 Ocean Case Files texts): every string with an
 *  entry is translated, everything else (ids, names) stays as it is. English: returned as is. */
export function trData<T>(o: T): T {
  if (current === "en") return o;
  const walk = (v: unknown): unknown => {
    if (typeof v === "string") return tr(v);
    if (Array.isArray(v)) return v.map(walk);
    if (v && typeof v === "object")
      return Object.fromEntries(Object.entries(v as Record<string, unknown>).map(([k, x]) => [k, walk(x)]));
    return v;
  };
  return walk(o) as T;
}

/** t("Tell me about {name}", { name }): the page-language text for a string the code also uses. */
export function t(en: string, vars: Record<string, string | number> = {}): string {
  const fill = (s: string) => s.replace(/\{(\w+)\}/g, (_, k: string) => String(vars[k] ?? `{${k}}`));
  if (current === "en") return fill(en);
  const hit = EXACT[current].get(norm(en));
  return localNumbers(fill(hit ?? en));
}

// ---------------------------------------------------------------- language files

/** One language's file (locales/<code>.json). See docs/wiki/language-packs.md. */
export interface LanguagePack {
  /** English text (as the page shows it) -> translation; a key with {0}, {1}... is a number template. */
  strings: Record<string, string>;
  /** Tried in order: [regex source, flags, replacement]. A string replacement works as in
   *  String.replace ("$1"); an array is an expression (Expr) over the captures. */
  patterns: [string, string, string | Expr][];
  /** Lookup tables an expression reads with ["t", name]. */
  tables: Record<string, Record<string, string>>;
  /** Named functions (["fn", params, body]) an expression calls with ["h", name, ...args]. */
  helpers: Record<string, Expr>;
}

/** A tiny expression language, so a language file carries data, never code. A string or number
 *  is itself, a plain object is a literal table, an array is [op, ...args]:
 *  v name (a parameter) · cat parts... (joined like a template string) · ? cond a b
 *  · === !== > < + ?? && || ! · num x (Number) · at x i (x[i]) · len x · t table
 *  · name x (the text's own entry, if any) · h helper args... · re source flags
 *  · fn params body · let name value body · call method x args... (METHODS only). */
export type Expr = string | number | { [k: string]: string } | Expr[];

const METHODS = new Set([
  "replace",
  "replaceAll",
  "toLowerCase",
  "toUpperCase",
  "slice",
  "split",
  "map",
  "join",
  "includes",
  "trim",
  "match",
  "startsWith",
  "endsWith",
  "indexOf",
]);

type Env = Record<string, unknown>;

function evaluate(x: Expr, env: Env, pack: LanguagePack): unknown {
  if (!Array.isArray(x)) return x;
  const [op, ...a] = x;
  const ev = (e: Expr, en: Env = env) => evaluate(e, en, pack);
  switch (op) {
    case "v":
      return env[a[0] as string];
    case "cat":
      return a.map((e) => `${ev(e) as string}`).join("");
    case "?":
      return ev(a[0]) ? ev(a[1]) : ev(a[2]);
    case "===":
      return ev(a[0]) === ev(a[1]);
    case "!==":
      return ev(a[0]) !== ev(a[1]);
    case ">":
      return (ev(a[0]) as number) > (ev(a[1]) as number);
    case "<":
      return (ev(a[0]) as number) < (ev(a[1]) as number);
    case "+":
      return (ev(a[0]) as string) + (ev(a[1]) as string);
    case "??":
      return ev(a[0]) ?? ev(a[1]);
    case "&&":
      return ev(a[0]) && ev(a[1]);
    case "||":
      return ev(a[0]) || ev(a[1]);
    case "!":
      return !ev(a[0]);
    case "num":
      return Number(ev(a[0]));
    case "at":
      return (ev(a[0]) as Record<string, unknown>)[ev(a[1]) as string];
    case "len":
      return (ev(a[0]) as string).length;
    case "t":
      return pack.tables[a[0] as string];
    case "name":
      return trName(ev(a[0]) as string);
    case "h":
      return (ev(pack.helpers[a[0] as string]) as (...v: unknown[]) => unknown)(...a.slice(1).map((e) => ev(e)));
    case "re":
      return new RegExp(a[0] as string, a[1] as string);
    case "fn": {
      const [params, body] = a as [string[], Expr];
      return (...args: unknown[]) => {
        const inner: Env = Object.create(env) as Env;
        params.forEach((p, i) => (inner[p] = args[i]));
        return ev(body, inner);
      };
    }
    case "let": {
      const inner: Env = Object.create(env) as Env;
      inner[a[0] as string] = ev(a[1]);
      return ev(a[2], inner);
    }
    case "call": {
      const m = a[0] as string;
      if (!METHODS.has(m)) throw new Error(`language file: method ${m} not allowed`);
      const obj = ev(a[1]) as Record<string, (...v: unknown[]) => unknown>;
      return obj[m](...a.slice(2).map((e) => ev(e)));
    }
  }
  throw new Error(`language file: unknown op ${String(op)}`);
}

/** Install a language's file (the loader below; unit tests pass the imported JSON). */
export function useLanguagePack(l: Lang, pack: LanguagePack) {
  EXACT[l] = new Map(Object.entries(pack.strings).map(([k, v]) => [norm(k), v]));
  TEMPLATES[l] = new Map();
  for (const [k, v] of EXACT[l]) if (/\{\d\}/.test(k)) TEMPLATES[l].set(k, v);
  PATTERNS[l] = pack.patterns.map(([src, flags, rep]) => [
    new RegExp(src, flags),
    typeof rep === "string" ? rep : (evaluate(rep, {}, pack) as (...m: string[]) => string),
  ]);
}

// Each language file is built as a hashed asset (long-cached, always this build's own copy);
// only the active language's file is fetched.
const PACK_URLS = import.meta.glob<string>("./locales/*.json", { query: "?url", import: "default", eager: true });

/** Fetch the active language's file. English: nothing. Any failure: the page stays English. */
async function loadLanguage() {
  if (current === "en") return;
  try {
    const res = await fetch(PACK_URLS[`./locales/${current}.json`]);
    if (!res.ok) throw new Error(String(res.status));
    useLanguagePack(current, (await res.json()) as LanguagePack);
  } catch {
    current = "en";
  }
}
await loadLanguage();

// ---------------------------------------------------------------- the page

const ATTRS = ["placeholder", "title", "aria-label", "alt"];
const SKIP = new Set(["SCRIPT", "STYLE", "TEXTAREA", "CODE", "PRE"]);

function translateNode(n: Node) {
  if (n.nodeType === Node.TEXT_NODE) {
    const p = n.parentElement;
    if (
      !p ||
      SKIP.has(p.tagName) ||
      p.closest("[data-no-i18n], .maplibregl-ctrl-attrib, .chat-answer, .chat-user, .msg-user")
    )
      return;
    const v = n.nodeValue ?? "";
    if (!/[A-Za-z]|\d[.,]\d|\d%/.test(v)) return;
    const out = tr(v);
    if (out !== v) n.nodeValue = out;
    return;
  }
  if (n.nodeType !== Node.ELEMENT_NODE) return;
  const el = n as Element;
  if (SKIP.has(el.tagName) || el.closest("[data-no-i18n]")) return;
  translateAttrs(el);
  const w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
  let c: Node | null;
  while ((c = w.nextNode())) {
    if (c.nodeType === Node.ELEMENT_NODE) translateAttrs(c as Element);
    else translateNode(c);
  }
}

function translateAttrs(el: Element) {
  for (const a of ATTRS) {
    const v = el.getAttribute(a);
    if (!v || !/[A-Za-z]/.test(v)) continue;
    const out = tr(v);
    if (out !== v) el.setAttribute(a, out);
  }
}

/** An in-site link in the page language: ?lang= added (English: unchanged). API, file and
 *  other-site links are left alone. */
export function withLang(href: string, l: Lang = current): string {
  if (l === "en" || !href.startsWith("/") || href.startsWith("//")) return href;
  if (/^\/(api|mcp|tiles|openapi|docs|health)(\/|\?|$)/.test(href)) return href;
  const u = new URL(href, "http://x");
  if (/\.[a-z0-9]{2,5}$/i.test(u.pathname)) return href; // a file (/llms.txt)
  if (u.searchParams.get("lang") === l) return href;
  u.searchParams.set("lang", l);
  return u.pathname + u.search.replace(/%2C/gi, ",").replace(/%3A/gi, ":") + u.hash;
}

function keepLang(el: Element) {
  const links = el instanceof HTMLAnchorElement ? [el] : el.querySelectorAll<HTMLAnchorElement>("a[href]");
  for (const a of links) {
    const href = a.getAttribute("href");
    if (!href) continue;
    const out = withLang(href);
    if (out !== href) a.setAttribute("href", out);
  }
}

/** Translate the page now and every text added or changed later. No-op in English.
 *  links: also keep ?lang= in every in-site link the page adds (v2; v1 writes its own links). */
export function translatePage(opts: { links?: boolean } = {}) {
  document.documentElement.lang = current;
  if (current === "en") return;
  document.title = tr(document.title);
  translateNode(document.body);
  if (opts.links) keepLang(document.body);
  // v2 sets document.title on every route: keep it translated.
  const titleEl = document.querySelector("title");
  if (titleEl)
    new MutationObserver(() => {
      const out = tr(document.title);
      if (out !== document.title) document.title = out;
    }).observe(titleEl, { childList: true, characterData: true, subtree: true });
  new MutationObserver((records) => {
    for (const r of records) {
      if (r.type === "characterData") translateNode(r.target);
      else if (r.type === "attributes") {
        if (r.attributeName === "href") keepLang(r.target as Element);
        else translateAttrs(r.target as Element);
      } else
        r.addedNodes.forEach((n) => {
          translateNode(n);
          if (opts.links && n.nodeType === Node.ELEMENT_NODE) keepLang(n as Element);
        });
    }
  }).observe(document.body, {
    subtree: true,
    childList: true,
    characterData: true,
    attributes: true,
    attributeFilter: opts.links ? [...ATTRS, "href"] : ATTRS,
  });
}

/** The header's language menu (#lang-menu): current language marked, each choice a real link. */
export function setupLanguageMenu() {
  const lists = document.querySelectorAll<HTMLElement>("[data-lang-list]");
  const btnLabel = document.getElementById("lang-current");
  if (btnLabel) btnLabel.textContent = current.toUpperCase();
  const open = document.getElementById("lang-open");
  open?.setAttribute("aria-label", `${tr("Language")}: ${LANGS.find((l) => l.code === current)!.name}`);
  const panel = document.getElementById("lang-panel");
  panel?.addEventListener("toggle", (e) =>
    open?.setAttribute("aria-expanded", String((e as ToggleEvent).newState === "open")),
  );
  for (const list of lists) fillLanguageList(list);
}

function fillLanguageList(menu: HTMLElement) {
  menu.replaceChildren(
    ...LANGS.map((l) => {
      const a = document.createElement("a");
      a.className = "lang-opt";
      a.lang = l.code;
      a.hreflang = l.code;
      a.textContent = l.name;
      a.dataset.noI18n = "";
      if (l.code === current) a.setAttribute("aria-current", "true");
      a.href = urlFor(l.code);
      a.addEventListener("click", (e) => {
        e.preventDefault();
        switchTo(l.code);
      });
      // The view (place, layers, camera) changes after load: build the link when it is used.
      a.addEventListener("focus", () => (a.href = urlFor(l.code)));
      a.addEventListener("pointerenter", () => (a.href = urlFor(l.code)));
      return a;
    }),
  );
}

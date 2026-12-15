// Protection over the years, partner theme 2 (docs/wiki/partner-themes.md PT-2): how protection grew
// since 2000 and how far the recent pace is from 30% by 2030 (GET /api/v2/progress).
// Two step areas (designated; confirmed fully or highly protected, both shares of the whole scope),
// the 30% goal line, a dashed "recent pace" line and a dotted "needed" line from today to 2030.
// The areas are the past reconstructed from the parks listed today; today's figure is a bar of its
// own at the end, with the area that has no recorded year on top of it as a dashed block.
// One component for two scopes: the Home band (the whole ocean, `scope: "world"`) and the /map
// Summary of a country, territory or EEZ (`scope: "place"`), where the pace is said in km² a
// year and never as "N times faster" (a ratio against a pace near 0 means nothing), and 30% is
// named as the global benchmark.
// No sums in the browser: every number comes from the API; the chart only places them.
import type { ProgressResponse, ProgressSeries } from "./api";
import { km2, share } from "./format";
import { h, statusPill } from "./ui";

const NS = "http://www.w3.org/2000/svg";
const W = 760;
const H = 230;
const M = { l: 40, r: 150, t: 14, b: 26 };
const BAR = 9;
/** Dated growth after the pace window worth marking on the chart (0.1 points of the scope). */
const SINCE_MIN = 0.001;

export interface ProgressChartOptions {
  /** "world" (Home, the default) or "place" (a country, territory or EEZ in the /map Summary). */
  scope?: "world" | "place";
  /** Element id of the card; the sentences get `<id>-summary` ("progress-summary" on Home). */
  id?: string;
  /** Unresolved strict area today (pct_highly_protected `unresolved_km2`), so a 0% strict is
   *  never shown bare where MPAtlas zones there share one shape with conflicting levels. */
  strictUnresolvedKm2?: number;
}

function el<K extends keyof SVGElementTagNameMap>(
  tag: K,
  attrs: Record<string, string | number>,
  text?: string,
): SVGElementTagNameMap[K] {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, String(v));
  if (text !== undefined) e.textContent = text;
  return e;
}

/** Points per year, the last one at today's value (which includes area with no recorded year). */
function steps(s: ProgressSeries, last: number): { year: number; share: number }[] {
  const pts = s.points.filter((p) => p.year < last).map((p) => ({ year: p.year, share: p.share }));
  if (s.today) pts.push({ year: last, share: s.today.share });
  return pts;
}

/** The dated area at the end of the release year (today's value without the no-year part). */
const datedLast = (s: ProgressSeries, last: number) =>
  s.points.find((p) => p.year === last)?.share ?? s.points[s.points.length - 1]?.share ?? 0;

const pts1 = (v: number) => {
  const p = v * 100;
  return `${p < 1 ? p.toFixed(2) : p.toFixed(1)} points`;
};

/** "about 325 km²", "about 110,000 km²": three significant figures, as the numbers are rough. */
export const aboutKm2 = (v: number) => {
  if (v <= 0) return km2(0);
  const f = 10 ** Math.max(Math.floor(Math.log10(v)) - 2, 0);
  return km2(Math.round(v / f) * f);
};

export function progressNotes(p: ProgressResponse, des: ProgressSeries, place: boolean) {
  const noYear = des.no_year_share;
  const last = p.last_year;
  const strictRaw = p.series.find((s) => s.group === "highly");
  const texts = p.caveat_texts ?? {};
  return h(
    "details",
    { class: "progress-notes" },
    h(
      "summary",
      {},
      !place
        ? "Historical figures and limitations"
        : p.status === "estimate"
          ? "About these numbers (estimate)"
          : "About these numbers",
    ),
    h(
      "ul",
      {},
      noYear !== null && noYear > 0
        ? h(
            "li",
            {},
            place
              ? `${share(noYear)} of its waters is protected by parks with no recorded year: it is in today's value only.`
              : `${share(noYear)} of the ocean is protected by parks with no recorded year: it is in today's value only.`,
          )
        : null,
      ...p.caveats.filter((c) => texts[c]).map((c) => h("li", {}, texts[c])),
    ),
    table(des, strictRaw, last, place),
  );
}

export function progressChart(p: ProgressResponse, opts: ProgressChartOptions = {}): HTMLElement | null {
  const place = opts.scope === "place";
  const cardId = opts.id ?? (place ? "place-progress" : "reality-progress");
  const summaryId = place ? `${cardId}-summary` : "progress-summary";
  const des = p.series.find((s) => s.group === "protected");
  const strictRaw = p.series.find((s) => s.group === "highly");
  // Strict drawn only where it has a value: "not assessed" is said in the legend, never a 0 line.
  const strict = strictRaw?.today ? strictRaw : undefined;
  if (!des?.today || des.points.length < 2) return null;
  const first = p.first_year;
  const last = p.last_year;
  const goal = p.target.share;
  const goalYear = Math.max(p.target.year, last + 1);
  const proj = des.pace?.projected_share ?? null;
  const maxV = Math.max(goal, des.today.share, strict?.today?.share ?? 0, proj ?? 0) * 1.12;
  const x = (yr: number) => M.l + ((yr - first) / (goalYear - first)) * (W - M.l - M.r);
  const y = (v: number) => H - M.b - (Math.min(v, maxV) / maxV) * (H - M.t - M.b);
  const where = place ? "its waters" : "the ocean";

  const svg = el("svg", {
    viewBox: `0 0 ${W} ${H}`,
    class: "progress-svg",
    role: "img",
    "aria-label":
      `Share of ${where} designated as protected from ${first} to today: ${share(des.points[0].share)} in ${first}, ` +
      `${share(des.today.share)} today` +
      // Strict is a separate measurement (MPAtlas), not a part of the designated share: MPAtlas
      // can record strict zones the WDPA does not contain (Portugal), so never "of which".
      (strict?.today ? `; confirmed fully or highly protected ${share(strict.today.share)} today` : "") +
      (proj !== null ? `. At the recent pace, ${share(proj)} by ${p.target.year}` : "") +
      (place ? `; 30% by ${p.target.year} is the global benchmark.` : `; the goal is 30% by ${p.target.year}.`),
  });

  // Dated growth after the pace window (the release year): a pale band "after <year>".
  const shown = [des, strict].filter((s): s is ProgressSeries => !!s);
  const since = shown.filter((s) => (s.pace?.since_to_year_share ?? 0) >= SINCE_MIN);
  const sinceYear = since[0]?.pace?.to_year ?? null;
  if (sinceYear !== null) {
    const band = el("rect", {
      x: x(sinceYear),
      y: M.t,
      width: x(last) + 2 * BAR + 6 - x(sinceYear),
      height: H - M.t - M.b,
      class: "pc-since",
    });
    band.append(el("title", {}, `After ${sinceYear}: in today's value, not in the recent pace`));
    svg.append(band);
  }

  // grid and y axis (0, 10, 20, 30%)
  for (let v = 0; v <= maxV + 1e-9; v += 0.1) {
    svg.append(el("line", { x1: M.l, x2: W - M.r, y1: y(v), y2: y(v), class: "pc-grid" }));
    svg.append(
      el("text", { x: M.l - 6, y: y(v) + 4, class: "pc-tick", "text-anchor": "end" }, `${Math.round(v * 100)}%`),
    );
  }
  for (let yr = Math.ceil(first / 5) * 5; yr <= goalYear; yr += 5)
    svg.append(el("text", { x: x(yr), y: H - 8, class: "pc-tick", "text-anchor": "middle" }, String(yr)));

  // Reconstructed years as step areas up to the release year (dated area only): designated
  // behind, strict in front.
  const area = (s: ProgressSeries, cls: string) => {
    const pts = s.points.map((q) => ({ year: q.year, share: q.share }));
    if (!pts.length) return;
    let d = `M${x(pts[0].year)},${y(0)}`;
    let prev = pts[0].share;
    d += ` L${x(pts[0].year)},${y(prev)}`;
    for (const q of pts.slice(1)) {
      d += ` L${x(q.year)},${y(prev)} L${x(q.year)},${y(q.share)}`;
      prev = q.share;
    }
    const top = d;
    d += ` L${x(last)},${y(0)} Z`;
    svg.append(el("path", { d, class: `pc-area pc-recon ${cls}` }));
    svg.append(el("path", { d: top, class: `pc-edge ${cls}` }));
  };
  // The larger series behind, so neither hides the other (strict can exceed designated).
  if (strict?.today && strict.today.share > des.today.share) {
    area(strict, "pc-strong");
    area(des, "pc-paper");
  } else {
    area(des, "pc-paper");
    if (strict) area(strict, "pc-strong");
  }

  // Today's figure: one bar per series just after the release year, the part with no recorded
  // year as a dashed block on top.
  const bar = (s: ProgressSeries, k: number, cls: string) => {
    if (!s.today) return;
    const bx = x(last) + 2 + k * (BAR + 2);
    const dated = Math.min(datedLast(s, last), s.today.share);
    const r = el("rect", { x: bx, y: y(dated), width: BAR, height: y(0) - y(dated), class: `pc-bar ${cls}` });
    r.append(
      el(
        "title",
        {},
        `Today: ${share(s.today.share)} ${s.group === "protected" ? "designated" : "confirmed fully or highly protected"}`,
      ),
    );
    svg.append(r);
    if (s.today.share - dated > 1e-6) {
      const nb = el("rect", {
        x: bx,
        y: y(s.today.share),
        width: BAR,
        height: Math.max(y(dated) - y(s.today.share), 1),
        class: "pc-bar-noyear",
      });
      nb.append(el("title", {}, `${share(s.today.share - dated)} with no recorded year: in today's value only`));
      svg.append(nb);
    }
  };
  bar(des, 0, "pc-paper");
  if (strict) bar(strict, 1, "pc-strong");

  // 30% goal
  svg.append(el("line", { x1: M.l, x2: W - M.r, y1: y(goal), y2: y(goal), class: "pc-goal" }));
  // The goal's name sits above its line, right-aligned to the 2030 end: in the margin the
  // longer French label ran out of the card.
  svg.append(
    el(
      "text",
      { x: x(p.target.year), y: y(goal) - 7, class: "pc-label pc-label-strong", "text-anchor": "end" },
      place ? `30% global benchmark by ${p.target.year}` : `30% goal by ${p.target.year}`,
    ),
  );

  // needed and recent-pace lines from today to the target year
  const t0 = des.today.share;
  if (t0 < goal)
    svg.append(el("line", { x1: x(last), y1: y(t0), x2: x(p.target.year), y2: y(goal), class: "pc-needed" }));
  if (proj !== null) {
    svg.append(el("line", { x1: x(last), y1: y(t0), x2: x(p.target.year), y2: y(proj), class: "pc-pace" }));
    svg.append(el("circle", { cx: x(p.target.year), cy: y(proj), r: 4, class: "pc-dot-hollow" }));
    svg.append(el("text", { x: W - M.r + 6, y: y(proj) + 4, class: "pc-label" }, `${share(proj)} at recent pace`));
  }
  svg.append(el("circle", { cx: x(last), cy: y(t0), r: 4.5, class: "pc-dot" }));
  svg.append(
    el(
      "text",
      { x: x(last) - 8, y: y(t0) - 9, class: "pc-label pc-label-strong", "text-anchor": "end" },
      `Today ${share(t0)}`,
    ),
  );

  // hover: one column per year with a native tooltip (designated, strict)
  const strictAt = new Map((strict ? steps(strict, last) : []).map((q) => [q.year, q.share]));
  const colW = x(first + 1) - x(first);
  for (const q of steps(des, last)) {
    const r = el("rect", {
      x: x(q.year) - colW / 2,
      y: M.t,
      width: colW,
      height: H - M.t - M.b,
      class: "pc-hit",
    });
    const sv = strictAt.get(q.year);
    r.append(
      el(
        "title",
        {},
        `${q.year === last ? "Today" : `End of ${q.year}`}: ${share(q.share)} designated` +
          (sv !== undefined ? `, ${share(sv)} confirmed fully or highly protected` : ""),
      ),
    );
    svg.append(r);
  }

  const key = (cls: string, text: string) =>
    h("span", { class: "gauge-key" }, h("i", { class: cls, "aria-hidden": "true" }), text);
  const noYear = des.no_year_share;
  const keys = [
    strict
      ? key("g-strong", "Confirmed fully or highly protected")
      : place
        ? h(
            "span",
            { class: "gauge-key", "data-series": "highly" },
            "Confirmed fully or highly protected",
            statusPill("not_assessed", "Not assessed"),
          )
        : null,
    key("g-paper", place ? "Designated (MPAs and OECMs)" : "Protected on paper"),
    key("k-today", "Today's figure"),
    noYear !== null && noYear >= 0.0005 ? key("k-noyear", "No recorded year (today only)") : null,
    sinceYear !== null ? key("k-since", `After ${sinceYear}: not in the recent pace`) : null,
    key("k-pace", "Recent pace"),
    key("k-needed", "Needed for 30%"),
  ];

  const pace = des.pace;
  const start = des.points[0];
  // One sentence per text, so each translates on its own (PT-6); English reads the same.
  const sentences = place ? placeSentences(des, strictRaw, opts.strictUnresolvedKm2 ?? 0) : [];
  if (!place) {
    sentences.push(
      `Protection on paper grew from ${share(start.share)} of the ocean in ${start.year} to ${share(t0)} today.`,
    );
    if (pace && pace.per_year !== null && pace.projected_share !== null) {
      let s2 = `At the pace of ${pace.from_year}–${pace.to_year} (+${pts1(pace.per_year)} a year) it reaches ${share(pace.projected_share)} by ${pace.projected_year}`;
      s2 += pace.on_track
        ? ", enough for 30%."
        : pace.needed_per_year !== null
          ? `; 30% needs +${pts1(pace.needed_per_year)} a year` +
            (pace.times_faster_needed ? `, about ${Math.round(pace.times_faster_needed)} times faster.` : ".")
          : ".";
      sentences.push(s2);
    }
    if (strict?.today && strict.pace?.per_year != null)
      sentences.push(
        `Confirmed fully or highly protected: ${share(strict.today.share)} today, +${pts1(strict.pace.per_year)} a year.`,
      );
  }

  // A card like the four tiles above it: the plot on the left at about its own size (so its text
  // matches the page's type scale), the legend and the sentences beside it (2026-12-14:
  // the full-width chart did not fit the visual identity).
  return h(
    "div",
    { class: `reality-progress${place ? " place-progress" : ""}`, id: cardId },
    h(
      "div",
      { class: "progress-head" },
      h(place ? "h4" : "h3", {}, place ? "Protection over the years" : "Are we on track for 30% by 2030?"),
      h(
        "span",
        { class: "muted small" },
        place
          ? `Share of its waters, ${first} to today, from the parks listed today by their designation year`
          : `Share of the whole ocean, ${first} to today`,
      ),
    ),
    h(
      "div",
      { class: "progress-body" },
      h("div", { class: "progress-plot" }, svg),
      h(
        "div",
        { class: "progress-side" },
        h("div", { class: "progress-keys" }, ...keys),
        h(
          "p",
          { class: "reality-summary", id: summaryId },
          ...sentences.flatMap((t, k) => (k ? [" ", h("span", {}, t)] : [h("span", {}, t)])),
        ),
        place
          ? h(
              "p",
              { class: "muted small", "data-field": "benchmark" },
              `30% by ${p.target.year} is the global benchmark (Kunming–Montreal Target 3), not a binding national target.`,
            )
          : null,
        place ? progressNotes(p, des, true) : null,
      ),
    ),
  );
}

/** The place sentences: distance to 30% in points and km², the recent pace against the pace
 *  needed in km² a year (never a ratio), growth after the pace window, and the strict series. */
export function placeSentences(
  des: ProgressSeries,
  strict: ProgressSeries | undefined,
  strictUnresolvedKm2 = 0,
): string[] {
  const out: string[] = [];
  const t0 = des.today!.share;
  const pace = des.pace;
  if (t0 >= 0.3) out.push(`${share(t0)} designated · at or above the 30% benchmark.`);
  else {
    const area = pace?.remaining_km2;
    const distance = area && area > 0 ? ` (${km2(area)})` : "";
    out.push(`${share(t0)} designated · ${((0.3 - t0) * 100).toFixed(1)} points${distance} to 30%.`);
  }
  if (pace && pace.per_year_km2 !== undefined) {
    const yrs = `${pace.from_year}–${pace.to_year}`;
    const need = pace.needed_per_year_km2;
    const recent =
      pace.per_year_km2 > 0
        ? `Recent growth (${yrs}) about ${aboutKm2(pace.per_year_km2)} a year`
        : `No new designated area dated ${yrs}`;
    if (pace.remaining_km2 <= 0 || need === null) out.push(`${recent}.`);
    else if (pace.on_track) out.push(`${recent}, enough for 30% by ${pace.projected_year} at that pace.`);
    else out.push(`${recent}; 30% by ${pace.projected_year} would need about ${aboutKm2(need)} a year.`);
    if ((pace.since_to_year_share ?? 0) >= SINCE_MIN)
      out.push(
        `After ${pace.to_year}: +${pts1(pace.since_to_year_share)} designated (${km2(pace.since_to_year_km2)}), not in the recent pace.`,
      );
  }
  if (strict?.today) {
    out.push(
      strictUnresolvedKm2 > 0
        ? `Confirmed fully or highly protected: ${share(strict.today.share)} today; ${km2(strictUnresolvedKm2)} unresolved (zones share one shape).`
        : `Confirmed fully or highly protected: ${share(strict.today.share)} today.`,
    );
    const sp = strict.pace;
    if (sp && (sp.since_to_year_share ?? 0) >= SINCE_MIN)
      out.push(
        `After ${sp.to_year}: +${pts1(sp.since_to_year_share)} confirmed fully or highly protected (${km2(sp.since_to_year_km2)}), not in the recent pace.`,
      );
  } else out.push("Confirmed fully or highly protected: not assessed here.");
  return out;
}

/** The same numbers as a table, every 5 years and today. */
function table(des: ProgressSeries, strict: ProgressSeries | undefined, last: number, place = false): HTMLElement {
  const s = new Map((strict ? steps(strict, last) : []).map((q) => [q.year, q.share]));
  const missing = place && !strict?.today ? "Not assessed" : "—";
  const rows = steps(des, last).filter((q) => q.year % 5 === 0 || q.year === last);
  return h(
    "table",
    { class: "progress-table" },
    h(
      "thead",
      {},
      h("tr", {}, h("th", {}, "Year"), h("th", {}, "Designated"), h("th", {}, "Confirmed fully or highly")),
    ),
    h(
      "tbody",
      {},
      ...rows.map((q) =>
        h(
          "tr",
          {},
          h("td", {}, q.year === last ? `Today (${last})` : `End of ${q.year}`),
          h("td", {}, share(q.share)),
          h("td", {}, s.has(q.year) ? share(s.get(q.year)!) : missing),
        ),
      ),
    ),
  );
}

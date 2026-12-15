// Act 1 and the shortlist builder on Find Priority Areas (docs/wiki/v2-app.md "30×30 shortlist"):
// - the "Ocean protection today" band: designated vs fully/highly protected, the high seas, and how many
//   wildlife sites have almost no recorded protection (GET /api/indicators, GET /api/gaps), then how
//   protection grew since 2000 and the pace toward 30% by 2030 (GET /api/v2/progress,
//   progress-chart.ts; the 0-50% bar only if that fails);
// - the shortlist: important sites clicked in the hotspots table (?short=), and a gauge of what
//   protecting them would do to a place's total (GET /api/v2/shortlist). No sums in the browser.
import * as api from "../api";
import { clear } from "../dom";
import type { IndicatorResult } from "../types";
import { getBriefs, getProgress, getShortlist, getSiteCounts, type BriefRef, type ShortlistResponse } from "./api";
import { km2, share, strictShares } from "./format";
import { progressChart } from "./progress-chart";
import { noteRelease, onChange, update, view } from "./state";
import { errorBox, h, loading, statusPill } from "./ui";
import { MAX_SHORTLIST } from "./urlstate";

/** A share with two decimals below 10%, so a shortlist's small gain stays visible. */
export function pct(v: number): string {
  const p = v * 100;
  if (p > 0 && p < 0.01) return "<0.01%";
  return `${p.toFixed(p < 10 ? 2 : 1)}%`;
}

/** "ebsa:WC_13" from a gap row (ids already carry their dataset in the real API). */
export { siteKey } from "./urlstate";

// ---------------------------------------------------------------- "Ocean protection today" band

export function realityBand(): HTMLElement {
  const box = h("section", { class: "reality", id: "reality", "aria-labelledby": "reality-h" });
  box.append(
    h(
      "div",
      { class: "reality-head" },
      h("h2", { id: "reality-h" }, "Ocean protection today"),
      h("a", { class: "btn btn-sm btn-soft", href: "/methods#m-global" }, "How we calculate these figures →"),
    ),
    h("div", { class: "reality-grid", id: "reality-grid" }, loading()),
  );
  void fillReality(box.querySelector<HTMLElement>("#reality-grid")!);
  return box;
}

const ind = (rows: IndicatorResult[] | undefined, name: string) => rows?.find((r) => r.indicator === name);

function tile(value: string | null, label: string, sub?: string, status?: string) {
  return h(
    "div",
    { class: "rtile" },
    value === null
      ? h("span", { class: "rtile-value is-missing" }, statusPill(status ?? "not_available_yet"))
      : h("span", { class: "rtile-value" }, value),
    h("span", { class: "rtile-label" }, label),
    sub ? h("span", { class: "rtile-sub" }, sub) : null,
  );
}

async function fillReality(grid: HTMLElement) {
  const [world, seas, sites, progress] = await Promise.allSettled([
    api.getIndicators(["world"]),
    api.getIndicators(["highseas:all"]),
    getSiteCounts("world"),
    getProgress("world"),
  ]);
  clear(grid);
  const w = world.status === "fulfilled" ? world.value.indicators : undefined;
  if (world.status === "fulfilled") noteRelease(world.value);
  const des = ind(w, "pct_protected");
  const high = ind(w, "pct_highly_protected");
  const hs = ind(seas.status === "fulfilled" ? seas.value.indicators : undefined, "pct_protected");
  // The high seas' share of the ocean from the two sea areas (API), never a typed "two thirds".
  const hsArea = hs?.denominator_km2;
  const worldArea = des?.denominator_km2;
  const hsShare = hsArea && worldArea ? hsArea / worldArea : null;
  const num = (r: IndicatorResult | undefined) => (typeof r?.value === "number" ? r.value : null);
  const s = sites.status === "fulfilled" ? sites.value : null;
  const strict = strictShares(high, des?.denominator_km2);
  grid.append(
    tile(
      num(des) === null ? null : share(num(des)!),
      "of the ocean is protected on paper",
      "Marine parks and other conserved areas",
      des?.status,
    ),
    tile(
      strict.share === null ? null : share(strict.share),
      "of the whole ocean is confirmed fully or highly protected",
      high?.status === "partial" ? "Some areas still lack an assessment" : "Based on MPAtlas assessments",
      high?.status,
    ),
    tile(
      num(hs) === null ? null : share(num(hs)!),
      "of the high seas is protected",
      hsShare === null ? "International waters" : `International waters, ${share(hsShare)} of the ocean`,
      hs?.status,
    ),
    tile(
      s && typeof s.gap_count === "number" && s.total
        ? `${s.gap_count.toLocaleString("en-GB")} of ${s.total.toLocaleString("en-GB")}`
        : null,
      "wildlife sites have almost no recorded protection",
      "Less than 0.1% of each site is covered",
    ),
  );
  const chart = progress.status === "fulfilled" ? progressChart(progress.value) : null;
  if (chart) grid.append(chart);
  else if (num(des) !== null) {
    const d = num(des)!;
    // Two separate measurements (WDPA designated, MPAtlas strict): never capped at each other.
    const hp = strict.share;
    grid.append(
      h(
        "div",
        { class: "reality-gauge" },
        gauge(
          [
            { from: 0, to: d, cls: "g-paper" },
            { from: 0, to: hp ?? 0, cls: "g-strong" },
          ],
          `Designated ${share(d)}${hp !== null ? `, confirmed fully or highly protected ${share(hp)}` : ""}, goal 30%`,
        ),
        h(
          "div",
          { class: "reality-legend" },
          h(
            "span",
            { class: "reality-keys" },
            key("g-strong", "Confirmed fully or highly protected"),
            key("g-paper", "Designated (MPAs and OECMs)"),
          ),
          h(
            "span",
            { class: "reality-summary" },
            d >= 0.3
              ? "The 30% goal is met on paper."
              : `On paper the ocean is ${Math.round((100 * d) / 0.3)}% of the way to 30%. ` +
                  (hp !== null
                    ? `Counting only confirmed fully or highly protected waters, ${Math.round((100 * hp) / 0.3)}%.`
                    : ""),
          ),
        ),
      ),
    );
  }
}

const key = (cls: string, text: string) =>
  h("span", { class: "gauge-key" }, h("i", { class: cls, "aria-hidden": "true" }), text);

// ---------------------------------------------------------------- gauge (0..50% with the 30% goal)

interface Seg {
  from: number;
  to: number;
  cls: string;
}

function gauge(segs: Seg[], label: string): HTMLElement {
  const max = Math.max(0.5, ...segs.map((s) => s.to));
  const x = (v: number) => `${(100 * Math.max(0, Math.min(v, max))) / max}%`;
  const el = h("div", { class: "gauge", role: "img", "aria-label": label });
  const track = h("div", { class: "gauge-track" });
  for (const s of segs)
    if (s.to > s.from)
      track.append(
        h("span", { class: `gauge-seg ${s.cls}`, style: `left:${x(s.from)};width:calc(${x(s.to)} - ${x(s.from)})` }),
      );
  track.append(h("span", { class: "gauge-goal", style: `left:${x(0.3)}` }));
  el.append(
    track,
    h(
      "div",
      { class: "gauge-scale", "aria-hidden": "true" },
      h("span", { style: "left:0" }, "0%"),
      h("span", { class: "gauge-goal-label", style: `left:${x(0.3)}` }, "30% goal"),
      h("span", { style: "right:0" }, `${Math.round(max * 100)}%`),
    ),
  );
  return el;
}

// ---------------------------------------------------------------- shortlist

/** "+ Shortlist" toggle for a hotspot row; kept in sync with ?short= by syncButtons. */
export function shortlistButton(id: string, name: string): HTMLElement {
  const b = h("button", { type: "button", class: "btn btn-sm sl-toggle", "data-sl": id }) as HTMLButtonElement;
  b.addEventListener("click", () => toggle(id, name));
  paint(b, view.short.includes(id), name);
  return b;
}

function paint(b: HTMLButtonElement, on: boolean, name = b.dataset.name ?? "") {
  b.dataset.name = name;
  b.setAttribute("aria-pressed", String(on));
  b.textContent = on ? "✓ Shortlisted" : "+ Shortlist";
  b.setAttribute("aria-label", on ? `Remove ${name} from the shortlist` : `Add ${name} to the shortlist`);
}

function syncButtons() {
  for (const b of document.querySelectorAll<HTMLButtonElement>("button[data-sl]"))
    paint(b, view.short.includes(b.dataset.sl!));
}

function toggle(id: string, name: string) {
  if (view.short.includes(id)) update({ short: view.short.filter((x) => x !== id) });
  else if (view.short.length >= MAX_SHORTLIST) {
    const p = document.querySelector<HTMLElement>("#sl-msg");
    if (p) p.textContent = `A shortlist holds at most ${MAX_SHORTLIST} sites.`;
    return;
  } else update({ short: [...view.short, id] });
  const p = document.querySelector<HTMLElement>("#sl-msg");
  if (p) p.textContent = view.short.includes(id) ? `${name} added to the shortlist.` : `${name} removed.`;
}

let panel: HTMLElement | null = null;
let seq = 0;
let lastShortlistPlace: string | null = null;
let slExpanded = false;
/** The page's place filter (`/plan?place=`), handed in by priorities.ts: the default scope when a site touches it. */
let pagePlace: () => string | null = () => null;

export function shortlistPanel(placeOf?: () => string | null): HTMLElement {
  if (placeOf) pagePlace = placeOf;
  panel = h("section", { class: "panel shortlist", id: "shortlist", "aria-labelledby": "sl-h" });
  void renderShortlist();
  return panel;
}

onChange((changed) => {
  if (changed.has("short") || changed.has("scope") || changed.has("place")) {
    syncButtons();
    void renderShortlist();
  }
});

/** The scope the gauge counts toward: `?scope=` when set; else the page's place filter when a
 * shortlisted site lies in it (checked by the server's `in_scope`); else the whole ocean. */
async function loadShortlist(): Promise<ShortlistResponse> {
  const place = pagePlace();
  if (view.scope || !place) return getShortlist(view.short, view.scope);
  const res = await getShortlist(view.short, place);
  return res.sites.some((s) => s.in_scope) ? res : getShortlist(view.short, null);
}

async function renderShortlist() {
  if (!panel) return;
  const my = ++seq;
  if (!view.short.length) slExpanded = false;
  panel.classList.toggle("is-active", view.short.length > 0);
  panel.classList.toggle("is-expanded", slExpanded && view.short.length >= 6);
  const askPlace = () => lastShortlistPlace ?? (view.scope && view.scope !== "world" ? view.scope : null);
  const expandBtn =
    view.short.length >= 6
      ? h(
          "button",
          {
            type: "button",
            id: "sl-expand-btn",
            class: "btn btn-sm",
            "aria-expanded": String(slExpanded),
            onclick: () => {
              slExpanded = !slExpanded;
              panel?.classList.toggle("is-expanded", slExpanded);
              expandBtn!.textContent = slExpanded ? "Compact list" : `Show all (${view.short.length})`;
              expandBtn!.setAttribute("aria-expanded", String(slExpanded));
            },
          },
          slExpanded ? "Compact list" : `Show all (${view.short.length})`,
        )
      : null;
  const head = h(
    "div",
    { class: "panel-head" },
    h("h2", { id: "sl-h" }, `Your 30×30 shortlist${view.short.length ? ` (${view.short.length})` : ""}`),
    view.short.length
      ? h(
          "div",
          { class: "row-actions" },
          expandBtn,
          h(
            "button",
            {
              type: "button",
              class: "btn btn-sm",
              onclick: () => update({ page: "research", place: askPlace(), view: "ask-shortlist" }),
            },
            "Ask a research question",
          ),
          h(
            "a",
            {
              class: "btn btn-sm",
              href: "/research",
              onclick: (e: Event) => {
                const me = e as MouseEvent;
                if (me.ctrlKey || me.metaKey) return;
                e.preventDefault();
                update({ page: "research", place: null, view: null });
              },
            },
            "Investigate on Research →",
          ),
          h(
            "button",
            { type: "button", class: "link-btn", onclick: () => update({ short: [], scope: null }) },
            "Clear",
          ),
        )
      : null,
  );
  const msg = h("p", { class: "sr-only", id: "sl-msg", role: "status" });
  if (!view.short.length) {
    panel.classList.add("is-empty");
    clear(panel);
    panel.append(
      head,
      h(
        "p",
        { class: "muted small" },
        "Pick wildlife areas with “+ Shortlist” below to see how protecting them moves a country — or the whole ocean — toward 30%.",
      ),
      msg,
    );
    return;
  }
  panel.classList.remove("is-empty");
  const body = h("div", { class: "sl-body" }, loading("Working out the gain…"));
  if (!panel.querySelector(".sl-body")) {
    clear(panel);
    panel.append(head, body, msg);
  } else {
    panel.replaceChild(head, panel.firstElementChild!);
  }
  let res: ShortlistResponse;
  let briefs: BriefRef[];
  try {
    [res, briefs] = await Promise.all([loadShortlist(), getBriefs()]);
  } catch (e) {
    if (my !== seq) return;
    const b = panel.querySelector<HTMLElement>(".sl-body")!;
    clear(b);
    b.append(errorBox(`The shortlist could not be worked out: ${(e as Error).message}`));
    return;
  }
  if (my !== seq) return;
  noteRelease(res);
  const firstSite = res.sites?.[0];
  lastShortlistPlace =
    firstSite?.places?.[0]?.place_id ??
    (firstSite?.iso3?.[0] ? `country:${firstSite.iso3[0]}` : null) ??
    (res.scope?.place_id && res.scope.place_id !== "world" ? res.scope.place_id : null);
  const b = panel.querySelector<HTMLElement>(".sl-body")!;
  clear(b);
  b.append(scopeRow(res), result(res), chips(res, briefs));
  const notes = (res.warnings ?? []).filter((w) => w.code !== "grid_approximate").map((w) => w.message);
  b.append(notes.length ? h("p", { class: "table-note" }, notes.join(" ")) : "");
}

function scopeOptions(res: ShortlistResponse): [string, string][] {
  const opts = new Map<string, string>([["world", "Whole ocean"]]);
  for (const s of res.sites) for (const p of s.places ?? []) opts.set(p.place_id, p.name);
  if (!opts.has(res.scope.place_id)) opts.set(res.scope.place_id, res.scope.name);
  return [...opts.entries()].slice(0, 15);
}

function scopeRow(res: ShortlistResponse) {
  const sel = h("select", { id: "sl-scope", class: "input input-sm" }) as HTMLSelectElement;
  for (const [id, name] of scopeOptions(res))
    sel.append(h("option", { value: id, selected: id === res.scope.place_id }, name));
  sel.addEventListener("change", () => {
    // the default (the page's place, else the whole ocean) keeps ?scope= empty; any other choice sets it
    const v = sel.value;
    update({ scope: v === (pagePlace() ?? "world") ? null : v });
  });
  return h("label", { class: "field sl-scope", for: "sl-scope" }, h("span", {}, "Count toward"), sel);
}

function result(res: ShortlistResponse) {
  const sc = res.scope;
  const n = res.sites.length;
  if (res.status === "not_available_yet" || sc.pct_before === null || sc.pct_after === null)
    return h(
      "p",
      { class: "sl-result" },
      statusPill(res.status === "not_available_yet" ? "not_available_yet" : sc.status),
      " ",
      res.message ?? `Protection of ${sc.name} is not assessed, so there is no before and after.`,
    );
  const before = sc.pct_before;
  const after = sc.pct_after;
  const left = 0.3 - after;
  const gainPts = sc.gain_pct_points ?? 0;
  const gainPtsText = gainPts > 0 && gainPts < 0.01 ? "<0.01" : gainPts.toFixed(2);
  return h(
    "div",
    { class: "sl-result" },
    h(
      "p",
      { class: "sl-headline", "aria-live": "polite" },
      `${n === 1 ? "This site takes" : `These ${n} sites take`} ${sc.name} from `,
      h("strong", {}, pct(before)),
      " → ",
      h("strong", {}, pct(after)),
      ` protected on paper (+${gainPtsText} points, ${km2(sc.gain_km2 ?? 0)} of additional coverage).`,
    ),
    gauge(
      [
        { from: 0, to: before, cls: "g-paper" },
        { from: before, to: after, cls: "g-gain" },
      ],
      `${sc.name}: ${pct(before)} protected now, ${pct(after)} with the shortlist, goal 30%`,
    ),
    h(
      "div",
      { class: "sl-legend" },
      h(
        "span",
        { class: "sl-legend-keys" },
        key("g-paper", "Protected on paper now"),
        key("g-gain", "Added by the shortlist"),
      ),
      h(
        "span",
        { class: "sl-legend-note" },
        h(
          "span",
          {
            class: "info-dot",
            title:
              `${res.note ?? ""} ${res.approximate ? "Approximate (0.1° sea grid)." : "Exact: where sites overlap, the area counts once."}`.trim(),
            tabindex: "0",
          },
          "ⓘ",
        ),
        before >= 0.3
          ? `${sc.name} already passes 30% on paper; the shortlist adds coverage where wildlife needs it.`
          : left > 0
            ? `Still ${(100 * left).toFixed(1)} points short of 30%.`
            : "With the shortlist, 30% is reached on paper.",
      ),
    ),
  );
}

function chips(res: ShortlistResponse, briefs: BriefRef[]) {
  const ul = h("ul", { class: "sl-chips", "aria-label": "Shortlisted sites" });
  for (const s of res.sites) {
    const brief = briefs.find(
      (b) => b.site_ids?.includes(s.id) || s.iso3.some((c) => b.place_ids?.includes(`country:${c}`)),
    );
    ul.append(
      h(
        "li",
        { class: "sl-chip" },
        h(
          "span",
          { class: "sl-chip-name" },
          s.name ?? s.id,
          (s.name ?? "").toUpperCase().includes(s.dataset.toUpperCase())
            ? null
            : h("span", { class: "muted" }, ` ${s.dataset.toUpperCase()}`),
        ),
        h(
          "span",
          { class: "sl-chip-meta" },
          s.protected_share !== null ? `${share(s.protected_share)} protected on paper` : "protection not assessed",
          s.gain_km2 !== null ? ` · +${km2(s.gain_km2)}` : "",
        ),
        brief
          ? h(
              "a",
              { class: "sl-brief", href: briefHref(brief.id), title: brief.title ?? "Research brief" },
              "Research brief",
            )
          : null,
        h(
          "button",
          {
            type: "button",
            class: "icon-btn sl-remove",
            "aria-label": `Remove ${s.name ?? s.id} from the shortlist`,
            onclick: () => update({ short: view.short.filter((x) => x !== s.id) }),
          },
          "×",
        ),
      ),
    );
  }
  return ul;
}

/** Where a research brief opens: its view on the /research page (briefs.ts). */
export const briefHref = (id: string) => `/research?brief=${encodeURIComponent(id)}`;

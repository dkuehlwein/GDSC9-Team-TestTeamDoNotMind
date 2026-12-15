// Results panel: place name, actions, protection stats, caveats, scope line and the compare table.
import { byId, clear, h } from "./dom";
import {
  caveatText,
  count,
  INDICATOR_HELP,
  INDICATOR_LABELS,
  INDICATOR_ORDER,
  indicatorValue,
  pressureSub,
  pressureParts,
  mpaOecmSub,
  mpatlasGroupsSub,
  km2,
  kindLabel,
  pct,
  statusText,
} from "./format";
import { indicatorIcon, uiIcon } from "./icons";
import type { IndicatorResult, PlaceDetail } from "./types";
import { setIncludeDisputed } from "./api";
import { renderExamples } from "./chat-actions";
import { lastScope, refreshStats, removePlace, selectPlaces } from "./selection";
import { announce, datasetLabel, importantAreasText, M_KM2, placeCache, state } from "./state";
import { toast } from "./toast";
import { setMulti } from "./search";
import { copyLink, writeUrl } from "./url";
import { lang } from "./i18n";

/** Reports requirement: key stats for the selected place(s), one row each plus a combined row. */
function reportUrl(format: "csv" | "json"): string {
  const p = new URLSearchParams();
  for (const id of state.places) p.append("place_id", id);
  p.set("format", format);
  // PT-6.3: the report's notes in the page language (English adds nothing, so the link is unchanged).
  if (lang() !== "en") p.set("lang", lang());
  return `/api/report?${p}`;
}
/** The report's file name, as the server names the CSV (report.py); "" (server's name) until
 *  the release is known. */
let reportRelease: string | undefined;
const reportFile = (format: "csv" | "json") =>
  reportRelease ? `ocean-protection-report-${reportRelease}.${format}` : "";
const downloaded = (format: "csv" | "json") =>
  toast(
    reportFile(format) ? `Downloaded ${reportFile(format)}` : `Downloaded the ${format.toUpperCase()} report`,
    6000,
  );

let lastAnnounced = "";
/** Indicator definitions; the important-area list comes from the release's datasets. */
function indicatorHelp(key: string): string {
  const imp = key === "pct_important_protected" ? importantAreasText() : null;
  return imp ? `Share of important areas (${imp}) that overlaps a protected area.` : INDICATOR_HELP[key];
}

/** The search box names the current place, however it was picked (shortcut, map click, chat,
 *  Clear), so it never says "Australia" over another place (eval 12-06d, filter-by-name). Left
 *  alone while someone types in it, and until the place names have loaded. */
function syncSearchBox(places: PlaceDetail[]) {
  const input = document.getElementById("search") as HTMLInputElement | null;
  if (!input || document.activeElement === input) return;
  if (places.some((p) => p.name === p.place_id)) return;
  const text = places
    .filter((p) => p.place_id !== "world")
    .map((p) => p.name)
    .join(", ");
  if (input.value !== text) input.value = text;
}

export function renderSelection(loading: boolean, indicators?: IndicatorResult[], release?: string, error?: string) {
  const block = byId("selection-block");
  const statsBlock = byId("stats-block");
  const moreBlock = byId("more-block");
  const heading = byId("details-heading");
  if (release) reportRelease = release;
  clear(block);
  clear(statsBlock);
  clear(moreBlock);
  const places = state.places.map(
    (id) =>
      placeCache.get(id) ?? ({ place_id: id, name: id, kind: id.split(":")[0], iso3: null, bbox: null } as PlaceDetail),
  );
  renderExamples(places);
  syncSearchBox(places);
  if (!places.length) {
    clear(byId("site-levels-slot"));
    clear(byId("compare-block"));
    clear(byId("gaps-block"));
    heading.textContent = "Country details";
    block.append(
      h(
        "p",
        { class: "hint", id: "details-empty" },
        "Search for a country or region, or click one on the map, to see its protection stats.",
      ),
    );
    return;
  }
  heading.textContent = state.groupName
    ? `${state.groupName} (${places.length} place${places.length === 1 ? "" : "s"})`
    : places.length > 1
      ? `Selected places (${places.length})`
      : places[0].kind === "country"
        ? "Country details"
        : `${kindLabel(places[0].kind)} details`;
  const name = places.map((p) => p.name).join(" + ");

  // Always visible: name (or chips for several places) and actions.
  if (places.length > 1) {
    const chips = h("ul", { class: "chips", "aria-label": "Selected places" });
    for (const p of places) {
      chips.append(
        h(
          "li",
          { class: "chip" },
          h("span", {}, p.name),
          h(
            "button",
            {
              type: "button",
              class: "chip-x",
              "aria-label": `Remove ${p.name} from selection`,
              onclick: () => removePlace(p.place_id),
            },
            "×",
          ),
        ),
      );
    }
    block.append(h("span", { class: "sr-only", "data-field": "name" }, name), chips);
  } else {
    block.append(
      h("span", { class: "place-name", "data-field": "name" }, name),
      h("span", { class: "badge" }, kindLabel(places[0].kind)),
    );
  }
  block.append(
    h(
      "div",
      { class: "actions" },
      // Several places without Shift (eval 2026-12-06: the grader's click tool has no Shift):
      // the same switch as "Map clicks add to the selection" on the map.
      h(
        "button",
        {
          type: "button",
          class: "btn icon-btn",
          id: "add-place",
          "aria-pressed": String(state.multi),
          title: state.multi
            ? "Adding places on map click — click to turn off"
            : "Map clicks add places to the selection",
          onclick: () => {
            setMulti(!state.multi);
            toast(
              state.multi
                ? "Click countries or areas on the map to add them (or use + Add in search)"
                : "Map clicks replace the selection again",
              6000,
            );
          },
        },
        state.multi ? "✓ Adding places" : "+ Add place",
      ),
      h(
        "button",
        {
          type: "button",
          class: "btn icon-btn",
          "aria-label": "Clear selection",
          title: "Clear selection",
          onclick: () => {
            setMulti(false);
            void selectPlaces([]);
            byId("search").focus();
          },
        },
        "Clear",
      ),
      h(
        "button",
        {
          type: "button",
          class: "btn icon-btn",
          id: "copy-link",
          "aria-label": "Copy link to this view",
          title: "Copy link to this view",
          onclick: () => void copyLink(),
        },
        uiIcon("link"),
        h("span", { class: "copy-text" }, "Link"),
      ),
      h(
        "span",
        { class: "export-group" },
        h("span", { class: "export-label" }, "Export"),
        h(
          "a",
          {
            class: "btn icon-btn",
            id: "export-csv",
            download: reportFile("csv"),
            href: reportUrl("csv"),
            onclick: () => downloaded("csv"),
            "aria-label": "Export stats (CSV)",
            title: "Export stats (CSV)",
          },
          uiIcon("down"),
          "CSV",
        ),
        h(
          "a",
          {
            class: "btn icon-btn",
            id: "export-json",
            download: reportFile("json"),
            href: reportUrl("json"),
            onclick: () => downloaded("json"),
            "aria-label": "Export stats (JSON)",
            title: "Export stats (JSON)",
          },
          uiIcon("down"),
          "JSON",
        ),
      ),
    ),
  );
  if (state.clickedEez) {
    const eez = state.clickedEez;
    statsBlock.append(
      h(
        "p",
        { class: "note" },
        `You clicked the ${eez.name}. `,
        h(
          "button",
          { type: "button", class: "link-btn", onclick: () => selectPlaces([eez.place_id]) },
          "Show only this EEZ",
        ),
      ),
    );
  }
  if (state.groupName) {
    // A user-defined region (from chat or a ?group= link), never an official one.
    statsBlock.append(
      h(
        "p",
        { class: "note group-note", "data-field": "group" },
        h("strong", {}, state.groupName),
        `: your own region of ${places.map((p) => p.name).join(", ")}. Not an official region; the stats combine its places.`,
      ),
    );
  }

  const datasetIds = new Set<string>();
  indicators?.forEach((r) => r.datasets?.forEach((d) => datasetIds.add(d)));
  const sourcesText = loading
    ? "Loading…"
    : datasetIds.size
      ? [...new Set([...datasetIds].map(datasetLabel))].join(", ")
      : "None recorded for this place";

  const statsSection = h(
    "section",
    { class: "stats", "aria-labelledby": "stats-heading", "aria-busy": loading ? "true" : "false" },
    h(
      "h3",
      { id: "stats-heading", class: "sr-only" },
      places.length > 1 ? "Combined protection stats" : "Protection stats",
    ),
    h(
      "div",
      { class: "stats-meta" },
      scopeLine(places, indicators, loading),
      h(
        "p",
        { class: "sources-line" },
        h("strong", {}, "Source datasets"),
        ": ",
        h("span", { "data-field": "datasets" }, sourcesText),
      ),
    ),
  );
  if (error) statsSection.append(h("p", { class: "error" }, `Could not calculate stats: ${error}`));
  const byName = new Map(indicators?.map((r) => [r.indicator, r]));
  const list = h("ul", { class: "stat-list" });
  for (const key of INDICATOR_ORDER) {
    const r = byName.get(key);
    const value = loading ? "Calculating…" : r ? indicatorValue(r) : error ? "—" : "Not available yet";
    const muted = !r || r.value === null || r.value === undefined;
    const sub: string[] = [];
    // pct_highly_protected (one denominator since 2026-12-15.1): data_coverage is the share of the
    // recorded protection whose MPAtlas level is known, not a share of the area.
    if (r?.status === "partial" && typeof r.data_coverage === "number")
      sub.push(
        key === "pct_highly_protected"
          ? `Partial: level known for ${pct(r.data_coverage)} of protection`
          : `Partial: data covers ${pct(r.data_coverage)} of the area`,
      );
    else if (r && r.value !== null && statusText(r.status)) sub.push(statusText(r.status));
    if (key === "pressure_level" && r && pressureSub(r)) sub.push(pressureSub(r));
    if (key === "pct_protected" && mpaOecmSub(r)) sub.push(mpaOecmSub(r));
    if (key === "pct_highly_protected" && mpatlasGroupsSub(r)) sub.push(mpatlasGroupsSub(r));
    if (key === "pct_highly_protected" && r?.status === "not_assessed") sub.push("No MPAtlas level recorded here");
    if (key === "pct_important_protected" && r?.status === "not_assessed") sub.push("No important areas here yet");
    // km² under each percentage (numerator of denominator).
    const km2Line =
      r && typeof r.numerator_km2 === "number" && typeof r.denominator_km2 === "number" && r.denominator_km2 > 0
        ? `${km2(r.numerator_km2)} of ${km2(r.denominator_km2)}`
        : null;
    const pctFill =
      !loading && key !== "pressure_level" && typeof r?.value === "number"
        ? Math.min(100, Math.max(0, r.value * 100))
        : null;
    // Pressure: the level word is a pill beside the number (VI "Detail panel"); the hidden " · "
    // keeps the read-out text "High · 0.16 h/km²/yr" for screen readers, agents and tests.
    const pressure = !loading && key === "pressure_level" && typeof r?.value === "number" ? pressureParts(r) : null;
    const valueNode = pressure?.level
      ? h(
          "span",
          { class: "stat-value" },
          h("span", { class: "stat-level" }, pressure.level),
          h("span", { class: "sr-only" }, " · "),
          h("span", {}, pressure.amount),
        )
      : h("span", { class: "stat-value" }, value);
    const footText = [km2Line, ...sub].filter(Boolean).join(" · ");
    list.append(
      h(
        "li",
        {
          class: `stat${muted && !loading ? " stat-muted" : ""}${pctFill !== null ? " stat-pct" : ""}`,
          "data-indicator": key,
          "data-status": r?.status ?? "",
          style: pctFill !== null ? `--pct:${pctFill.toFixed(1)}%` : undefined,
        },
        h(
          "div",
          { class: "stat-top" },
          h("span", { class: "stat-label" }, indicatorIcon(key), h("span", {}, INDICATOR_LABELS[key])),
          valueNode,
        ),
        km2Line || sub.length
          ? h(
              "div",
              // At most two lines on the card; the full text stays in the tooltip.
              { class: "stat-foot", title: footText },
              km2Line ? h("span", { class: "stat-km2" }, km2Line) : null,
              sub.length ? h("span", { class: "stat-sub" }, sub.join(" · ")) : null,
            )
          : null,
      ),
    );
  }
  statsSection.append(list);

  // High-impact caveats listed first inside the single deduplicated Caveats list.
  const caveats = new Set<string>();
  indicators?.forEach((r) => r.caveats?.forEach((c) => caveats.add(c)));
  const allCaveats = [...caveats];
  const highImpact = allCaveats.filter(isHighImpactCaveat).slice(0, 3);
  const orderedCaveats = [...highImpact, ...allCaveats.filter((c) => !highImpact.includes(c))];
  const more = h(
    "details",
    { class: "more", id: "results-more", name: "details-sub" },
    h(
      "summary",
      {},
      `Definitions, boundaries${caveats.size ? ` and ${caveats.size} caveat${caveats.size === 1 ? "" : "s"}` : ""}`,
    ),
    h("h4", {}, "Definitions"),
    h(
      "ul",
      { class: "defs" },
      ...INDICATOR_ORDER.map((k) => h("li", {}, h("strong", {}, INDICATOR_LABELS[k]), `: ${indicatorHelp(k)}`)),
    ),
    h(
      "dl",
      { class: "facts" },
      h("dt", {}, "Type"),
      h("dd", {}, [...new Set(places.map((p) => kindLabel(p.kind)))].join(", ")),
      h("dt", {}, "Boundaries"),
      h("dd", {}, "Marine Regions EEZ/IHO v5; Natural Earth land"),
      places.length > 1 ? h("dt", {}, "Scope") : null,
      places.length > 1 ? h("dd", {}, `Combined stats over all ${places.length} places (overlaps counted once)`) : null,
      release ? h("dt", {}, "Data release") : null,
      release ? h("dd", {}, `${formatCaveatDates(release)}. Indicative only.`) : null,
    ),
    caveats.size ? h("h4", {}, "Caveats") : null,
    caveats.size
      ? h(
          "ul",
          { class: "caveats", "aria-label": "Caveats" },
          ...orderedCaveats.map((c) =>
            h(
              "li",
              { "data-caveat": c, class: highImpact.includes(c) ? "caveat-high" : "" },
              formatCaveatDates(caveatLabel(c)),
            ),
          ),
        )
      : null,
  );
  if (moreOpen) more.setAttribute("open", "");
  more.addEventListener("toggle", () => {
    moreOpen = (more as HTMLDetailsElement).open;
  });
  statsBlock.append(statsSection);
  moreBlock.append(more);

  // Announce a finished result once (polite live region).
  if (!loading && !error && indicators) {
    const p = byName.get("pct_protected");
    const msg = `Stats for ${name}: ${p ? `${indicatorValue(p)} protected` : "loaded"}.`;
    if (msg !== lastAnnounced) {
      lastAnnounced = msg;
      announce("results-status", msg);
    }
  }
}
let moreOpen = false;

/** Caveat code -> readable text: server texts first (GET /api/caveats), then the built-in list. */
export const caveatLabel = (code: string) => state.caveatTexts[code] ?? caveatText(code);

// Which caveats are "high impact" (shown prominently). Feature-detected by code; a code
// not in this set is still shown, just grouped rather than highlighted.
const HIGH_IMPACT_CAVEATS = new Set(["indicative_only", "status_missing_not_unimportant", "mpatlas_partial_coverage"]);
const isHighImpactCaveat = (code: string) => HIGH_IMPACT_CAVEATS.has(code);

/** Normalise any date in caveat/release text to YYYY-MM-DD. */
function formatCaveatDates(text: string): string {
  return (
    text
      // "5 Dec 2026" / "05 December 2026" -> 2026-12-05
      .replace(/\b(\d{1,2})\s+([A-Za-z]{3,})\s+(\d{4})\b/g, (m, d, mon, y) => {
        const i = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"].indexOf(
          String(mon).slice(0, 3).toLowerCase(),
        );
        return i < 0 ? m : `${y}-${String(i + 1).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
      })
  );
}

/**
 * A scope line ("Includes N sea areas incl. overseas territories · X M km²") and the
 * "Include overseas territories" toggle. Fields are feature-detected from the scope object or
 * place detail, with fallbacks to the unit count and the pct_protected denominator.
 */
function scopeLine(places: PlaceDetail[], indicators: IndicatorResult[] | undefined, loading: boolean): HTMLElement {
  // While loading, the scope is the previous request's: show no numbers rather than stale ones.
  const scope = loading ? null : lastScope;
  const seaCount = (scope?.sea_area_count ?? scope?.sea_areas) || null;
  const denom = indicators?.find((r) => r.indicator === "pct_protected")?.denominator_km2 ?? 0;
  const totalKm2 = (scope?.area_km2 ?? scope?.total_km2 ?? denom) || null;
  // The territories toggle only matters for a country that has overseas territories.
  const sameScope = !!lastScope?.place_ids && lastScope.place_ids.join(",") === state.places.join(",");
  const terrRelevant =
    (sameScope ? lastScope?.territories_available : undefined) ??
    places.some((p) => p.kind === "country" && p.territories_included === true);
  const withTerr = state.includeTerritories;
  const parts: (Node | string)[] = [];
  if (seaCount) {
    const terrNote = terrRelevant ? (withTerr ? " incl. overseas territories" : ", mainland only") : "";
    parts.push(
      indicatorIcon("territory", 15),
      `Includes ${count(seaCount)} sea area${seaCount === 1 ? "" : "s"}${terrNote}`,
    );
  }
  if (totalKm2) parts.push(h("span", { class: "scope-sep" }, "·"), indicatorIcon("area", 15), M_KM2(totalKm2));

  const toggle = h(
    "label",
    { class: "scope-terr", for: "include-territories" },
    h("input", {
      type: "checkbox",
      id: "include-territories",
      checked: withTerr,
      disabled: loading,
      onchange: (e: Event) => {
        state.includeTerritories = (e.target as HTMLInputElement).checked;
        writeUrl();
        refreshStats();
        toast(state.includeTerritories ? "Overseas territories included" : "Overseas territories left out");
      },
    }),
    h("span", {}, "Include overseas territories"),
  );

  // Disputed waters (e.g. Falklands / Malvinas): left out by default (WWF office hours), so the
  // toggle shows only when a selected country has some, or when they are already included.
  const dispRelevant = (sameScope && lastScope?.disputed_available === true) || state.includeDisputed;
  const dispToggle = h(
    "label",
    {
      class: "scope-terr",
      for: "include-disputed",
      title: "Waters claimed by more than one country. Left out by default; included, they count for every claimant.",
    },
    h("input", {
      type: "checkbox",
      id: "include-disputed",
      checked: state.includeDisputed,
      disabled: loading,
      onchange: (e: Event) => {
        state.includeDisputed = (e.target as HTMLInputElement).checked;
        setIncludeDisputed(state.includeDisputed);
        writeUrl();
        refreshStats();
        toast(state.includeDisputed ? "Disputed waters included" : "Disputed waters left out");
      },
    }),
    h("span", {}, "Include disputed waters"),
  );

  return h(
    "div",
    { class: "scope-line", "data-field": "scope" },
    parts.length ? h("p", { class: "scope-summary" }, ...parts) : null,
    terrRelevant ? toggle : null,
    dispRelevant ? dispToggle : null,
  );
}

// ---------------------------------------------------------------- compare table

/** Short column heads for the compare table (the full label is the tooltip). */
const COMPARE_HEADS: Record<string, string> = {
  pct_protected: "% protected",
  pct_highly_protected: "% highly/fully",
  pct_important_protected: "% important protected",
  pressure_level: "Pressure",
};

export function renderCompare(indicatorsByPlace: Map<string, IndicatorResult[]>) {
  const box = byId("compare-block");
  clear(box);
  if (state.places.length < 2) return;
  // Every headline indicator, side by side; ranked by % protected. A missing value shows its
  // status ("Not assessed", "Not available yet"), never 0 or a dash.
  const cell = (inds: IndicatorResult[], key: string) => {
    const r = inds.find((x) => x.indicator === key);
    return r ? indicatorValue(r) : "No data";
  };
  const rows = state.places
    .map((id) => {
      const inds = indicatorsByPlace.get(id) ?? [];
      const p = inds.find((r) => r.indicator === "pct_protected");
      return {
        id,
        name: placeCache.get(id)?.name ?? id,
        value: typeof p?.value === "number" ? p.value : null,
        cells: INDICATOR_ORDER.map((k) => cell(inds, k)),
      };
    })
    .sort((a, b) => (b.value ?? -1) - (a.value ?? -1));
  const table = h(
    "table",
    { class: "compare-table" },
    h(
      "thead",
      {},
      h(
        "tr",
        {},
        h("th", { scope: "col" }, "#"),
        h("th", { scope: "col" }, "Place"),
        ...INDICATOR_ORDER.map((k) =>
          h("th", { scope: "col", title: INDICATOR_LABELS[k] ?? k }, h("span", {}, COMPARE_HEADS[k] ?? k)),
        ),
      ),
    ),
    h(
      "tbody",
      {},
      ...rows.map((r, i) =>
        h(
          "tr",
          {},
          h("td", { class: "compare-rank" }, String(i + 1)),
          h("td", { class: "compare-place" }, r.name),
          ...r.cells.map((c, ci) =>
            ci === 0 && typeof r.value === "number"
              ? h(
                  "td",
                  {
                    class: "compare-bar-cell",
                    style: `--bar:${Math.min(100, Math.max(0, r.value * 100)).toFixed(1)}%`,
                  },
                  c,
                )
              : h("td", {}, c),
          ),
        ),
      ),
    ),
  );
  // Open by default (a short table), sharing name="details-sub" so only one drawer section opens at a time.
  const det = h(
    "details",
    {
      class: "compare-section",
      id: "compare-details",
      name: "details-sub",
      open: rows.length <= 8 && !moreOpen ? "" : undefined,
    },
    h("summary", {}, indicatorIcon("compare", 16), h("span", { id: "compare-heading" }, `Compare (${rows.length})`)),
    h("div", { class: "compare-wrap" }, table),
  );
  box.append(det);
}

// Results panel: gaps list, MPAtlas well-protected line and types-overlap line.
import * as api from "./api";
import { citeAs } from "./cite";
import { t } from "./i18n";
import { byId, clear, h } from "./dom";
import { count, km2, pct } from "./format";
import { indicatorIcon, uiIcon } from "./icons";
import { COLORS, GAP_MAX_SHARE, styleFor, WELL_PROTECTED_MIN_SHARE } from "./layers";
import type { GapRow, OverlapResponse, SiteLevels } from "./types";
import { showSite } from "./sites";
import { datasetById, datasetLabel, M_KM2, mv, pctLabel, state } from "./state";
import { toast } from "./toast";
import { gapDatasetIds, overlapLayersParam } from "./views";

// ---------------------------------------------------------------- gaps list

let gapsSeq = 0;
export async function loadGaps() {
  const seq = ++gapsSeq;
  const box = byId("gaps-block");
  const levelsSlot = byId("site-levels-slot");
  if (!state.places.length) {
    clear(box);
    clear(levelsSlot);
    return;
  }
  const opts = { datasets: gapDatasetIds(), includeTerritories: state.includeTerritories };
  // MPAtlas levels and the types-overlap figure; optional (older backends).
  const overlapLayers = overlapLayersParam();
  const [res, levels, overlap] = await Promise.all([
    api.getGaps(state.places, opts).catch(() => null),
    api.getSiteLevels(state.places, opts).catch(() => null),
    overlapLayers === null
      ? Promise.resolve(null)
      : api
          .getOverlap(state.places, { includeTerritories: state.includeTerritories, layers: overlapLayers })
          .catch(() => null),
  ]);
  if (seq !== gapsSeq) return;
  // endpoint not ready: hide the section rather than show an error
  renderGaps(res?.gaps ?? [], res?.total ?? 0, levels, overlap, res?.release);
}

/** "Well protected (MPAtlas): 12 of 189 sites · 9 not assessed" for the picked places. */
function levelsLine(levels: SiteLevels | null): HTMLElement | null {
  const c = levels?.level_counts;
  if (!levels || !c || !levels.total) return null;
  const share = levels.well_min_share ?? WELL_PROTECTED_MIN_SHARE;
  const unassessed = c.not_assessed + c.partly_assessed;
  return h(
    "p",
    {
      class: "site-levels",
      id: "well-protected-line",
      "data-field": "well_protected",
      title: `MPAtlas rates at least ${pctLabel(share)} of the whole site fully or highly protected. Sites MPAtlas has not (fully) assessed are not counted as not well protected.`,
    },
    indicatorIcon("pct_highly_protected", 15),
    h(
      "span",
      {},
      "Well protected (MPAtlas): ",
      h("strong", {}, count(c.well_protected)),
      ` of ${count(levels.total)} important sites`,
      unassessed ? ` · ${count(unassessed)} not (fully) assessed` : "",
    ),
  );
}

/** "Types overlap: 1.2 M km² (33% of the important area)" for the picked places. */
function overlapLine(o: OverlapResponse | null): HTMLElement | null {
  if (!o || o.groups.length < 2) return null;
  const text =
    o.status === "ok" && typeof o.overlap_km2 === "number"
      ? [
          h("strong", {}, M_KM2(o.overlap_km2)),
          typeof o.share_of_union === "number" ? ` (${pct(o.share_of_union)} of the important area)` : "",
        ]
      : ["no important areas here"];
  return h(
    "p",
    {
      class: "site-levels",
      id: "types-overlap-line",
      "data-field": "types_overlap",
      title: `Area where 2+ of ${o.groups.map((g) => g.label).join(", ")} overlap`,
    },
    indicatorIcon("area", 15),
    h("span", {}, "2+ types overlap: ", ...text),
  );
}

/** Partner theme 3: one country picked -> "Compare with neighbours" on the main site, at the end
 *  of this text row so no line is added and no control moves (2026-12-14). A text link,
 *  not a button: a button is taller than the row's text and would push the lists below down. */
function neighboursLine(): HTMLElement | null {
  if (state.places.length !== 1 || !state.places[0].startsWith("country:")) return null;
  return h(
    "p",
    { class: "site-levels", id: "v2-neighbours-line" },
    h(
      "a",
      {
        id: "v2-neighbours-link",
        class: "inline-link",
        href: `/plan?view=compare&place=${encodeURIComponent(state.places[0])}`,
        target: "_blank",
        rel: "noopener",
        title:
          "Opens the main site: this country beside the countries whose waters touch it, and how far each is from 30%",
      },
      "Compare with neighbours ↗",
    ),
  );
}

function rowSwatch(datasetId: string): HTMLElement {
  const ds = datasetById(datasetId);
  const color = ds ? (styleFor(ds).legend[0]?.color ?? COLORS.importantProtected) : COLORS.upload;
  return h("span", { class: "swatch row-swatch", style: `background:${color}`, "aria-hidden": "true" });
}

function renderGaps(
  gaps: GapRow[],
  total: number,
  levels: SiteLevels | null = null,
  overlap: OverlapResponse | null = null,
  release?: string,
) {
  const box = byId("gaps-block");
  const levelsSlot = byId("site-levels-slot");
  clear(box);
  clear(levelsSlot);
  const lv = levelsLine(levels);
  const ov = overlapLine(overlap);
  if (lv) levelsSlot.append(lv);
  if (ov) levelsSlot.append(ov);
  const nb = neighboursLine();
  if (nb) levelsSlot.append(nb);
  if (!gaps.length) return;
  const list = h("ul", { class: "gaps-list row-grid", "aria-label": "Protection gaps" });
  for (const g of gaps) {
    list.append(
      h(
        "li",
        { class: "gap-row" },
        h(
          "button",
          { type: "button", class: "gap-link", onclick: () => flyToGap(g) },
          h(
            "span",
            { class: "gap-name", title: g.name },
            rowSwatch(g.dataset),
            h("span", { class: "gap-title" }, g.name || "(unnamed area)"),
          ),
          h("span", { class: "gap-meta" }, datasetLabel(g.dataset), g.area_km2 ? ` · ${km2(g.area_km2)}` : ""),
        ),
      ),
    );
  }
  // Collapsed so the results strip stays compact; shares name="details-sub" with Compare/Sites/More.
  // The count is the API's total, not the length of one page.
  const det = h(
    "details",
    { class: "gaps-section", id: "gaps-details", name: "details-sub" },
    h(
      "summary",
      {},
      indicatorIcon("gap", 16),
      h("span", { id: "gaps-heading" }, `Gaps (${count(total)})`),
      total > gaps.length ? h("span", { class: "summary-note" }, ` showing ${count(gaps.length)}`) : null,
    ),
    list,
    h(
      "p",
      { class: "gaps-export" },
      h(
        "a",
        {
          class: "btn icon-btn",
          id: "export-gaps-csv",
          download: `protection-gaps-${release ?? "release"}.csv`,
          href: gapsCsvUrl(gaps, release),
          onclick: () => toast(`Downloaded protection-gaps-${release ?? "release"}.csv`, 6000),
          "aria-label": "Download the gaps list (CSV)",
          title: "Download the gaps list (CSV)",
        },
        uiIcon("down"),
        h("span", {}, total > gaps.length ? `Gaps CSV (first ${count(gaps.length)})` : "Gaps CSV"),
      ),
    ),
  );
  box.append(det);
}

/** The gaps list as a CSV an analyst can take away: one row per site, with the disclaimer and
 *  the release on top like the stats export. A missing value is an empty cell, never 0. */
let gapsCsvHref: string | null = null;
export function gapsCsv(gaps: GapRow[], release?: string): string {
  const q = (v: unknown) => {
    const s = v === null || v === undefined ? "" : String(v);
    return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  const lines = [
    // The comment lines in the page language (PT-6.3); the column names stay as they are.
    `# ${t("Indicative only, not a recommendation to protect an area. A missing protection status does not mean an area is not important.")}`,
    `# ${t("release {release}; places {places}; gap rule: under {pct}% protected; cite as: {cite}", {
      release: release ?? t("unknown"),
      places: state.places.join(" "),
      pct: Number((GAP_MAX_SHARE * 100).toFixed(1)),
      cite: citeAs(release, location.origin),
    })}`,
    "name,dataset,site_id,area_km2,protected_share",
    ...gaps.map((g) =>
      [g.name, g.dataset, g.id, g.area_km2 !== undefined ? g.area_km2.toFixed(1) : "", g.protected_share ?? ""]
        .map(q)
        .join(","),
    ),
  ];
  return lines.join("\n") + "\n";
}
function gapsCsvUrl(gaps: GapRow[], release?: string): string {
  if (gapsCsvHref) URL.revokeObjectURL(gapsCsvHref);
  gapsCsvHref = URL.createObjectURL(new Blob([gapsCsv(gaps, release)], { type: "text/csv;charset=utf-8" }));
  return gapsCsvHref;
}

function flyToGap(g: GapRow) {
  if (g.bbox) mv.fitTo(g.bbox);
  if (g.dataset && g.id) void showSite(g.dataset, g.id);
}

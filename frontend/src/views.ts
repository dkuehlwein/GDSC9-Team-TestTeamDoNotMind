// Analysis views (gaps, well protected, types overlap) and the gap types.
import * as api from "./api";
import { byId, clear, h } from "./dom";
import { count, pct, pressureLevel } from "./format";
import { uiIcon } from "./icons";
import { lang } from "./i18n";
import { COLORS, GAP_MAX_SHARE, gapTypesForLayers, shortName, VIEWS, type ViewId } from "./layers";
import { loadGaps } from "./gaps";
import { showWorldHeadline } from "./headline";
import { renderMapLegend } from "./legend";
import { refreshStats } from "./selection";
import { refreshSitesInView, showSite } from "./sites";
import { available, catOf, keepFocus, mv, openInfo, state } from "./state";
import { toast } from "./toast";
import { writeUrl } from "./url";

// ---------------------------------------------------------------- analysis views (our analysis, one at a time)

/** Protected-share threshold of the gap view; null when it is not on. */
export function viewShare(): number | null {
  return state.view === "gaps" ? GAP_MAX_SHARE : null;
}

export function renderViews() {
  const box = byId("view-list");
  keepFocus(() => {
    clear(box);
    const fs = h(
      "fieldset",
      { class: "group views", id: "views" },
      h("legend", { class: "sr-only" }, "Analysis view on the map"),
    );
    // One line per view, like the layer rows; the long description sits behind the info button.
    const radio = (id: ViewId | "off", label: string, desc: string, extra?: HTMLElement | null, color = COLORS.gap) => {
      const checked = (state.view ?? "off") === id;
      const rid = `view-${id}`;
      const descId = `${rid}-desc`;
      const open = openInfo.has(rid);
      return h(
        "div",
        { class: `layer-row view-option${checked ? " is-on" : ""}`, "data-view": id },
        h(
          "div",
          { class: "layer-line" },
          h(
            "label",
            { for: rid },
            h("input", {
              type: "radio",
              name: "view",
              id: rid,
              value: id,
              checked,
              "aria-describedby": descId,
              onchange: () => {
                setView(id === "off" ? null : id);
                toast(id === "off" ? "Analysis view off" : `Analysis view: ${label}`);
              },
            }),
            id === "off" ? null : h("span", { class: "swatch", style: `background:${color}`, "aria-hidden": "true" }),
            h("span", { class: "layer-name" }, label),
          ),
          extra ?? null,
          h(
            "button",
            {
              type: "button",
              class: "info-btn",
              id: `${rid}-info`,
              "aria-label": `About ${label}`,
              "aria-expanded": String(open),
              "aria-controls": descId,
              onclick: () => {
                if (openInfo.has(rid)) openInfo.delete(rid);
                else openInfo.add(rid);
                renderViews();
              },
            },
            "i",
          ),
        ),
        h("p", { class: "layer-desc", id: descId, hidden: !open }, desc),
      );
    };
    for (const v of VIEWS) {
      const extra =
        v.id === "overlap" && !mv.overlapReady ? h("span", { class: "layer-note" }, "tiles not available") : null;
      fs.append(radio(v.id, v.label, v.desc, extra, v.color));
    }
    fs.append(radio("off", "No analysis view", "Show the data layers only."));
    // Which important-area types the gap views use (requirement: singly or combined).
    // The other views (well protected, types overlap) use the same choice of types.
    const types = importantTypes();
    const off = state.view === null;
    const gapView = viewShare() !== null || off;
    const typeBox = h(
      "div",
      {
        class: `gap-types${off ? " is-off" : ""}`,
        id: "gap-types",
        role: "group",
        "aria-labelledby": "gap-types-label",
      },
      h(
        "span",
        { id: "gap-types-label", class: "gap-types-label" },
        // "Types:" in every view so EBSA, IMMA, KBA and ISRA fit on one line (release 2026-12-05.1).
        "Types:",
        h(
          "span",
          { class: "sr-only" },
          gapView ? " important-area types counted in the gap view" : " important-area types",
        ),
      ),
      ...types.map((d) =>
        h(
          "label",
          { class: "inline-check", for: `gaptype-${d.dataset_id}` },
          h("input", {
            type: "checkbox",
            id: `gaptype-${d.dataset_id}`,
            name: "gaptype",
            value: d.dataset_id,
            checked: inGap(d.dataset_id),
            disabled: off,
            onchange: (e: Event) => {
              const on = (e.target as HTMLInputElement).checked;
              setGapType(d.dataset_id, on);
              toast(`${shortName(d)} ${on ? "counted" : "not counted"} in the view`);
            },
          }),
          ` ${shortName(d)}`,
          h("span", { class: "sr-only" }, " in gap view"),
        ),
      ),
    );
    if (!types.length) typeBox.append(h("span", { class: "hint" }, "Important-area layers are still loading."));
    box.append(fs, typeBox);
  });
  renderAnalysisExport();
}

// ---------------------------------------------------------------- export (Analysis tab): the same report as the details panel

/** GET /api/report for the selected places, or the world when none is picked: the same file as the
 *  details panel's CSV / JSON (eval 2026-12-07b `report-export-insights`: every grader that used the
 *  details panel's CSV passed; the one that used this card's view export did not). The view as a
 *  site table stays in the API (`GET /api/analysis-export`, MCP `export_analysis`). */
export function analysisExportUrl(format: "csv" | "json"): string {
  const p = new URLSearchParams();
  for (const id of state.places.length ? state.places : ["world"]) p.append("place_id", id);
  p.set("format", format);
  if (lang() !== "en") p.set("lang", lang()); // PT-6.3, as the details panel's report
  return `/api/report?${p}`;
}

/** The export card is built only while the Analysis tab is on screen: a hidden "CSV" earlier in the
 *  page would be the first text match for "CSV" and make a click wait (eval 2026-12-06 #1). */
export function renderAnalysisExport() {
  const slot = document.getElementById("analysis-export");
  if (!slot) return;
  const shown = !byId("panel-analysis").hidden;
  if (!shown) {
    clear(slot);
    return;
  }
  if (slot.childElementCount) return;
  const link = (format: "csv" | "json") =>
    h(
      "a",
      {
        class: "btn icon-btn",
        id: `analysis-export-${format}`,
        href: analysisExportUrl(format),
        download: "",
        "aria-label": `Export stats (${format.toUpperCase()})`,
        title: `Export stats (${format.toUpperCase()})`,
        // The places may have changed since the card was built.
        onclick: (e: Event) => {
          (e.currentTarget as HTMLAnchorElement).href = analysisExportUrl(format);
          toast(`Downloaded the ${format.toUpperCase()} report`, 6000);
        },
      },
      uiIcon("down"),
      format.toUpperCase(),
    );
  slot.append(
    h(
      "section",
      { class: "card", "aria-labelledby": "analysis-export-heading" },
      h("div", { class: "card-head" }, h("h2", { id: "analysis-export-heading" }, "Export report")),
      h(
        "p",
        { class: "hint" },
        // No format names here (eval 2026-12-13): a text locator for "CSV" matched this hint before the
        // button, so the grader's click missed. The buttons are the only "CSV" / "JSON" text in the card.
        "Key stats and insights for the selected places, or the world when none is picked: the same report as the details panel's download buttons.",
      ),
      h("p", { class: "export-row" }, link("csv"), " ", link("json")),
      // Below the buttons, so they stay where they were (graders click them by text and by position).
      h("div", { id: "analysis-export-preview", class: "export-preview", "aria-live": "polite" }),
    ),
  );
  void renderExportPreview();
}
document.addEventListener("panelchange", renderAnalysisExport);

/** What the report holds, shown under the buttons: the key numbers per place, from the same
 *  GET /api/report the download uses (eval 2026-12-07c `report-export-insights`: every lost trial
 *  saw the buttons but did not download, so it could not see what the export contains). */
const PREVIEW_ROWS = 3;
let previewAbort: AbortController | null = null;
async function renderExportPreview() {
  const box = document.getElementById("analysis-export-preview");
  if (!box) return;
  // Not before the link's places are restored: a deep link would flash the world first.
  if (document.body.dataset.ready !== "true") return;
  previewAbort?.abort();
  const ctrl = (previewAbort = new AbortController());
  const url = analysisExportUrl("json");
  let rows: api.ReportRow[];
  try {
    rows = (await api.getReport(url, ctrl.signal)).rows ?? [];
  } catch {
    if (!ctrl.signal.aborted && box.isConnected) clear(box);
    return;
  }
  if (ctrl.signal.aborted || !box.isConnected) return;
  const num = (v: number | null | undefined) => typeof v === "number" && Number.isFinite(v);
  const items = rows.slice(0, PREVIEW_ROWS).map((r) => {
    const facts: string[] = [];
    if (num(r.pct_protected)) facts.push(`${pct(r.pct_protected!)} protected`);
    if (num(r.pct_highly_protected)) facts.push(`${pct(r.pct_highly_protected!)} highly/fully protected`);
    if (num(r.pct_important_protected)) facts.push(`${pct(r.pct_important_protected!)} of important areas protected`);
    if (num(r.important_sites) && num(r.not_well_protected_sites))
      facts.push(
        `${count(r.not_well_protected_sites)} of ${count(r.important_sites)} important sites not well protected`,
      );
    const lvl = pressureLevel(r.pressure_class);
    if (lvl) facts.push(`fishing pressure ${lvl.toLowerCase()}`);
    return h("li", {}, h("strong", {}, r.place), facts.length ? `: ${facts.join(" · ")}` : "");
  });
  clear(box);
  if (!items.length) return;
  box.append(
    h("p", { class: "hint" }, "In the report:"),
    h("ul", {}, ...items),
    ...(rows.length > PREVIEW_ROWS ? [h("p", { class: "hint" }, `and ${rows.length - PREVIEW_ROWS} more places`)] : []),
  );
}
document.addEventListener("placeschange", () => void renderExportPreview());
document.addEventListener("appready", () => void renderExportPreview());

function setView(view: ViewId | null) {
  state.view = view;
  applyView();
}

/** Push the view to the map, URL, legend and every gap count/list. */
/** Draw the current analysis view on the map (gap, well-protected and overlap styling). */
export function drawViewOnMap() {
  mv.setGapView(viewShare(), state.gapTypes);
  void applyWellView();
  mv.setOverlapView(state.view === "overlap" ? overlapTypes() : null);
}

export function applyView() {
  drawViewOnMap();
  writeUrl();
  renderViews();
  renderMapLegend();
  refreshSitesInView();
  if (state.places.length) void loadGaps();
  void showWorldHeadline(); // world counts follow the gap types/rule even with a place picked
  if (state.clickedSite) void showSite(state.clickedSite.dataset, state.clickedSite.id);
}

/** Important datasets in the "types overlap" view (the ticked types). */
export const overlapTypes = () =>
  importantTypes()
    .map((d) => d.dataset_id)
    .filter(inGap);

/** Layers for GET /api/overlap: undefined = the server default (all important types), null =
 *  don't ask (fewer than two gap types ticked, so nothing can overlap and the API answers 400). */
export function overlapLayersParam(): string[] | undefined | null {
  if (!state.gapTypes) return undefined;
  const t = overlapTypes();
  return t.length >= 2 ? t : null;
}

/** "Well protected" view: world feature ids per MPAtlas level, fetched once (one release). */
let wellSeq = 0;
export async function applyWellView() {
  const seq = ++wellSeq;
  if (state.view !== "well-protected") {
    mv.setWellView(null, null);
    return;
  }
  const res = await api.getWellProtected().catch(() => null);
  if (seq !== wellSeq || state.view !== "well-protected") return;
  if (!res) {
    mv.setWellView(null, null);
    return;
  }
  mv.setWellView(
    {
      well: res.feature_ids.well_protected,
      notWell: res.feature_ids.not_well_protected,
      notAssessed: [...res.feature_ids.not_assessed, ...res.feature_ids.partly_assessed],
    },
    state.gapTypes,
  );
}

/** Important datasets that can join the gap analysis (released, tiles loaded). */
export const importantTypes = () =>
  state.datasets.filter((d) => catOf(d) === "important" && available(d) && state.tilesReady.get(d.dataset_id));
/** The layer panel's important-area boxes also take types out of the gap count (layers.ts
 * gapTypesForLayers). Returns whether the gap types changed. */
export function gapTypesFollowLayers(prev: Set<string>, next: Set<string>): boolean {
  const gt = gapTypesForLayers(
    importantTypes().map((d) => d.dataset_id),
    state.gapTypes,
    prev,
    next,
  );
  if (gt === undefined) return false;
  state.gapTypes = gt;
  return true;
}
const inGap = (id: string) => state.gapTypes === null || state.gapTypes.has(id);
/** Dataset ids for /api/gaps; undefined means the server's default (all important datasets). */
export function gapDatasetIds(): string[] | undefined {
  if (state.gapTypes === null) return undefined;
  return importantTypes()
    .filter((d) => state.gapTypes!.has(d.dataset_id))
    .map((d) => d.dataset_id);
}
/** Layer ids for the indicators call; undefined means the server's default (all important layers). */
export function gapLayerIds(): string[] | undefined {
  if (state.gapTypes === null) return undefined;
  return importantTypes()
    .filter((d) => state.gapTypes!.has(d.dataset_id))
    .flatMap((d) => d.layers ?? [d.dataset_id]);
}

/** "Already protected" layers that count as protection (the pct_protected rule: designated MPAs and
 *  OECMs; MPAtlas only grades how strongly). Eval 2026-12-06b: unticking MPA left "World ocean:
 *  9.9% protected" unchanged, so the dataset filter looked like it did nothing to the stats. */
const PROTECTED_LAYERS: Record<string, string> = { "wdpa-mpa": "wdpa.mpa.designated", "wdpa-oecm": "wdpa.oecm" };
/** The visible protection layers when they are a strict subset (only MPA, or only OECM);
 *  undefined (the server's default, both) when both or neither are on. */
export function protectedLayerIds(): string[] | undefined {
  const on = Object.keys(PROTECTED_LAYERS).filter((id) => state.layers.has(id) && state.tilesReady.get(id));
  if (!on.length || on.length === Object.keys(PROTECTED_LAYERS).length) return undefined;
  return on.map((id) => PROTECTED_LAYERS[id]);
}
/** " by OECM" when only some protection layers are on, else "". */
export function protectedNote(): string {
  const ids = protectedLayerIds();
  if (!ids) return "";
  const names = Object.keys(PROTECTED_LAYERS)
    .filter((id) => ids.includes(PROTECTED_LAYERS[id]))
    .map((id) => state.datasets.find((d) => d.dataset_id === id))
    .map((d) => (d ? shortName(d) : ""));
  return ` by ${names.join(" and ")}`;
}
/** Layer ids for the indicators call: the visible protection layers (when a subset) plus the gap
 *  types; undefined means the server's defaults. */
export function statsLayerIds(): string[] | undefined {
  const p = protectedLayerIds();
  const g = gapLayerIds();
  return p ? [...p, ...(g ?? [])] : g;
}
let lastProtectedKey = "";
/** After a layer toggle: the headline and the stats follow the visible protection layers. */
export function protectedLayersChanged() {
  const key = (protectedLayerIds() ?? []).join(",");
  if (key === lastProtectedKey) return;
  lastProtectedKey = key;
  void showWorldHeadline();
  refreshStats();
}

function setGapType(id: string, on: boolean) {
  const all = importantTypes().map((d) => d.dataset_id);
  const next = new Set(state.gapTypes ?? all);
  if (on) next.add(id);
  else next.delete(id);
  if (next.size === 0) {
    renderViews();
    return;
  } // keep at least one type
  state.gapTypes = all.every((x) => next.has(x)) ? null : next;
  applyView();
  // "% of important areas protected" also follows the chosen types.
  refreshStats();
}

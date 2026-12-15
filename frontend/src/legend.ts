// Base map legend and the on-map legend of visible layers and views.
import { byId, clear, h } from "./dom";
import {
  COLORS,
  FULL_NAMES,
  fullName,
  GAP_LABEL,
  REGIONS_ID,
  shortName,
  styleFor,
  LAYER_OVERLAP_COLORS,
  OVERLAP_COLORS,
  WELL_COLORS,
  WELL_LABELS,
  type LegendItem,
} from "./layers";
import { layerModeGroups, modeOverlap, subLegend } from "./layer-panel";
import { datasetLabel, isLayer, M_KM2, mv, state } from "./state";
import { importantTypes, overlapTypes } from "./views";

/** Base map legend (dataset colours live in the layer rows). */
export function renderLegend() {
  const ul = byId("legend-list");
  if (!ul.childElementCount) {
    const items: LegendItem[] = [
      // CSS variables, so the swatches switch with the light/dark theme like the map does.
      { color: "var(--map-land)", label: "Land (countries)", outline: "var(--map-land-line)" },
      { color: "var(--map-eez)", label: "EEZ waters", outline: "var(--map-eez-line)" },
      { color: COLORS.highlight, label: "Selected country / EEZ / region", outline: "var(--map-highlight-line)" },
    ];
    for (const it of items) {
      ul.append(
        h(
          "li",
          {},
          h("span", {
            class: "swatch",
            style: `background:${it.color};${it.outline ? `border-color:${it.outline}` : ""}`,
            "aria-hidden": "true",
          }),
          it.label,
        ),
      );
    }
  }
  renderMapLegend();
}

/** Overlap computed in view (no overlap tiles): e.g. " (zoom in to draw it)". */
const overlapNote = () => (mv.overlapNote ? ` (${mv.overlapNote})` : "");

/** On-map legend overlay listing ONLY the currently visible layers. */
export function renderMapLegend() {
  const ul = byId("map-legend-list");
  clear(ul);
  // "Overlap only" hides the stacked data layers, so they get no legend rows.
  const stacked = !(state.layerMode === "overlap" && mv.overlapReady);
  const visible = state.datasets.filter(
    (d) => stacked && isLayer(d) && state.layers.has(d.dataset_id) && state.tilesReady.get(d.dataset_id),
  );
  const rows: { color: string; label: string; outline?: string; variant?: string; title?: string }[] = [];
  for (const d of visible) {
    const sub = subLegend(d);
    // A one-colour layer (e.g. EBSA) has no sub-levels: one row with its own name.
    if (!sub.length) rows.push({ color: styleFor(d).legend[0]?.color ?? "#999", label: shortName(d) });
    for (const l of sub)
      rows.push({
        color: l.color,
        label: `${shortName(d)}: ${l.label}`,
        outline: l.outline,
        variant: (l as { variant?: string }).variant,
        title: l.title,
      });
  }
  for (const u of state.uploads) if (state.layers.has(u.id)) rows.push({ color: COLORS.upload, label: u.name });
  if (state.layers.has(REGIONS_ID))
    rows.push(
      {
        color: "transparent",
        label: "World regions: continents",
        outline: "var(--map-region-continent)",
        variant: "region",
      },
      {
        color: "transparent",
        label: "World regions: oceans",
        outline: "var(--map-region-ocean)",
        variant: "region-ocean",
      },
    );
  // The analysis view is a layer too: it gets its legend row.
  if (state.view === "gaps" && importantTypes().length)
    rows.push({ color: COLORS.gap, label: GAP_LABEL, outline: COLORS.gapLine });
  if (state.view === "well-protected" && importantTypes().length) {
    rows.push(
      { color: WELL_COLORS.well, label: WELL_LABELS.well, outline: WELL_COLORS.line },
      { color: WELL_COLORS.notWell, label: WELL_LABELS.notWell, outline: WELL_COLORS.line },
      { color: WELL_COLORS.notAssessed, label: WELL_LABELS.notAssessed, outline: WELL_COLORS.line },
    );
  }
  if (state.view === "overlap" && mv.overlapReady) {
    const t = overlapTypes();
    rows.push({
      color: OVERLAP_COLORS.fill,
      label:
        t.length >= 2
          ? `2+ types overlap (${t.map(datasetLabel).join(", ")})${overlapNote()}`
          : "Types overlap: tick 2+ types",
      outline: OVERLAP_COLORS.line,
    });
  }
  if (state.layerMode === "overlap" && mv.overlapReady) {
    const { groups, byCategory } = layerModeGroups();
    const what = byCategory
      ? groups.map((g) => (g.length > 1 ? `(${g.map(datasetLabel).join(" or ")})` : datasetLabel(g[0]))).join(" and ")
      : groups.flat().map(datasetLabel).join(" and ");
    const o = modeOverlap?.res;
    const fig = o && typeof o.overlap_km2 === "number" ? `: ${M_KM2(o.overlap_km2)}` : "";
    rows.unshift({
      color: LAYER_OVERLAP_COLORS.fill,
      outline: LAYER_OVERLAP_COLORS.line,
      label: groups.length >= 2 ? `Overlap only: ${what}${fig}${overlapNote()}` : "Overlap only: turn on 2+ layers",
    });
  }
  byId("map-legend").hidden = rows.length === 0;
  // What the short names mean: the visible layers first, then every other dataset, so the legend
  // is also the glossary (eval 2026-12-06b: EBSA, IMMA, KBA, ISRA were only short names).
  const terms = byId("map-legend-terms");
  clear(terms);
  const named = state.datasets.filter((d) => isLayer(d) && FULL_NAMES[d.dataset_id]);
  const order = [...visible.filter((d) => named.includes(d)), ...named.filter((d) => !visible.includes(d))];
  for (const d of order)
    terms.append(h("li", {}, h("abbr", { title: fullName(d) }, shortName(d)), ` = ${fullName(d)}`));
  terms.hidden = rows.length === 0 || order.length === 0;
  for (const r of rows) {
    ul.append(
      h(
        "li",
        r.title ? { title: r.title } : {},
        h("span", {
          class: `swatch${r.variant ? ` swatch-${r.variant}` : ""}`,
          style: `background:${r.color};${r.outline ? `border-color:${r.outline}` : ""}`,
          "aria-hidden": "true",
        }),
        r.label,
      ),
    );
  }
  fitLegend();
}

let fitWatch = false;
/** Keep the on-map legend clear of the zoom, link/draw and pan buttons: it scrolls inside the
 *  room left under them. A map too short for even its title folds the legend instead. */
export function fitLegend() {
  const legend = byId("map-legend");
  const controls = document.querySelector<HTMLElement>(".map-controls");
  const area = legend.parentElement;
  if (!controls || !area) return;
  if (!fitWatch) {
    fitWatch = true;
    mv.map.on("resize", fitLegend);
  }
  const a = area.getBoundingClientRect();
  const c = controls.getBoundingClientRect();
  if (!a.height || !c.height) return;
  const bottomGap = 12;
  const room = Math.floor(a.bottom - c.bottom - 8 - bottomGap);
  const mobile = window.matchMedia("(max-width: 899px)").matches;
  const maxH = mobile ? Math.max(room, Math.min(180, Math.floor(a.height * 0.55))) : Math.max(room, 0);
  legend.style.maxHeight = `${maxH}px`;
  legend.style.overflowY = "auto";
  if (!mobile && room < 48) legend.removeAttribute("open");
}

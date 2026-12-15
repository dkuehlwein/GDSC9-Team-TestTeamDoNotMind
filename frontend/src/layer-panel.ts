// Map layers (Place tab): data layer list grouped by category, the category filter, and the layer mode (stacked or overlap only).
import * as api from "./api";
import { byId, clear, h } from "./dom";
import { CATEGORY_LABELS, COLORS, REGIONS_ID, shortName, styleFor, type LayerMode, type LegendItem } from "./layers";
import type { Dataset, DatasetCategory, OverlapResponse } from "./types";
import { renderMapLegend } from "./legend";
import { refreshSitesInView } from "./sites";
import {
  available,
  catOf,
  datasetById,
  keepFocus,
  mv,
  openInfo,
  state,
  upcomingDatasets,
  upcomingLabel,
} from "./state";
import { toast } from "./toast";
import { applyView, gapTypesFollowLayers, protectedLayersChanged } from "./views";
import { writeUrl } from "./url";

// ---------------------------------------------------------------- layers + categories + legend

export function setLayers(next: Set<string>) {
  state.layers = next;
  applyLayerMode();
  for (const u of state.uploads) mv.setDatasetVisible(u.id, next.has(u.id));
  mv.setRegionsVisible(next.has(REGIONS_ID));
  layersChanged();
}

/** After the visible layers or the layer mode change: URL, layer list, legend, Sites in view. */
function layersChanged() {
  writeUrl();
  keepFocus(renderLayerList);
  renderMapLegend();
  refreshSitesInView();
  protectedLayersChanged();
}

// ---------------------------------------------------------------- layer mode

/** Datasets the overlap tiles carry a flag for (pipeline/tiles/build_tiles.py overlap_props). */
const OVERLAP_DATASETS = new Set(["wdpa-mpa", "wdpa-oecm", "mpatlas", "ebsa", "imma", "kba", "isra"]);

/**
 * Groups for "overlap only", the same rule as GET /api/overlap (ocean_core/overlap.py): visible
 * layers from 2+ categories -> one group per category (e.g. MPA or OECM, and EBSA or KBA); all in
 * one category -> one group per dataset. Fewer than two groups: nothing can overlap.
 */
export function layerModeGroups(): { groups: string[][]; byCategory: boolean; ids: string[] } {
  const ids = [...state.layers].filter((id) => OVERLAP_DATASETS.has(id) && datasetById(id) && state.tilesReady.get(id));
  const cats = [...new Set(ids.map((id) => catOf(datasetById(id)!)))];
  if (cats.length >= 2)
    return { groups: cats.map((c) => ids.filter((id) => catOf(datasetById(id)!) === c)), byCategory: true, ids };
  return { groups: ids.map((id) => [id]), byCategory: false, ids };
}

/** Draw the data layers stacked, or (overlap mode) hide them and draw only where they overlap. */
function applyLayerMode() {
  const overlap = state.layerMode === "overlap" && mv.overlapReady;
  for (const d of state.datasets) mv.setDatasetVisible(d.dataset_id, state.layers.has(d.dataset_id) && !overlap);
  const groups = overlap ? layerModeGroups().groups : null;
  mv.setLayerOverlap(groups);
  // Uploads join "overlap only" too: only their part inside the visible data is filled.
  mv.setUploadOverlap(
    groups,
    state.uploads.map((u) => u.id).filter((id) => state.layers.has(id)),
  );
  if (overlap) void loadModeOverlap();
}

export function setLayerMode(mode: LayerMode) {
  if (mode === state.layerMode) return;
  state.layerMode = mode;
  applyLayerMode();
  layersChanged();
}

/** A layer's name for messages: the dataset's short name, World regions, or the uploaded file's name. */
const layerLabel = (id: string) => {
  if (id === REGIONS_ID) return "World regions";
  const d = datasetById(id);
  return d ? shortName(d) : (state.uploads.find((u) => u.id === id)?.name ?? id);
};

/** Overlap area of the visible layers for the picked places (or the world), for the legend. */
export let modeOverlap: { key: string; res: OverlapResponse | null } | null = null;
let modeSeq = 0;
export async function loadModeOverlap() {
  const { groups, ids } = layerModeGroups();
  const scope = state.places.length ? state.places : ["world"];
  const key = `${scope.join(",")}|${ids.join(",")}|${state.includeTerritories}`;
  if (groups.length < 2) {
    modeOverlap = null;
    renderMapLegend();
    return;
  }
  if (modeOverlap?.key === key) return;
  const seq = ++modeSeq;
  const res = await api
    .getOverlap(scope, { layers: ids, mode: "all", includeTerritories: state.includeTerritories })
    .catch(() => null);
  if (seq !== modeSeq) return;
  modeOverlap = { key, res };
  renderMapLegend();
}

function layerModeRow(): HTMLElement {
  const opt = (mode: LayerMode, label: string) =>
    h(
      "label",
      { class: "seg-opt", for: `layermode-${mode}` },
      h("input", {
        type: "radio",
        name: "layermode",
        id: `layermode-${mode}`,
        value: mode,
        checked: state.layerMode === mode,
        disabled: mode === "overlap" && !mv.overlapReady,
        onchange: () => {
          setLayerMode(mode);
          toast(
            mode === "overlap"
              ? "Overlap only: showing where the visible layers overlap"
              : "Layered: all visible layers drawn",
          );
        },
      }),
      h("span", {}, label),
    );
  return h(
    "div",
    { class: "layer-mode", role: "radiogroup", "aria-labelledby": "layermode-label", id: "layer-mode" },
    h("span", { id: "layermode-label", class: "gap-types-label" }, "Show:"),
    h("div", { class: "seg-pill-group seg-pill-compact" }, opt("stack", "Layered"), opt("overlap", "Overlap only")),
    mv.overlapReady ? null : h("span", { class: "sr-only" }, " (overlap map tiles not available)"),
  );
}

const toggleable = () => [
  ...state.datasets.filter((d) => available(d) && state.tilesReady.get(d.dataset_id)).map((d) => d.dataset_id),
  ...state.uploads.map((u) => u.id),
  REGIONS_ID,
];

/** Legend sub-levels for a layer, without repeating the layer's own name. With `compact` (the
 *  Layers panel), also without a last word every level shares ("Low fishing" -> "Low"), so
 *  short scales such as the GFW levels fit on one line and the tab keeps room at 1440 x 900.
 *  The map legend keeps the full labels. */
export function subLegend(d: Dataset, compact = false): LegendItem[] {
  const short = shortName(d);
  const leg = styleFor(d).legend;
  const items = leg
    .map((l) => ({
      ...l,
      label: l.label
        .replace(new RegExp(`^${short}\\s*:?\\s*`), "")
        .replace(/^\((.*)\)$/, "$1")
        .replace(` (${short})`, ""),
    }))
    .filter((l) => l.label && (leg.length > 1 || l.label !== short));
  const suffix = items[0]?.label.match(/ \S+$/)?.[0];
  if (
    compact &&
    items.length > 1 &&
    suffix &&
    items.every((l) => l.label.endsWith(suffix) && l.label !== suffix.trim())
  )
    return items.map((l) => ({ ...l, label: l.label.slice(0, -suffix.length) }));
  return items;
}

type SubLegendItem = LegendItem & { variant?: string };

function layerRow(opts: {
  id: string;
  short: string;
  desc: string;
  color: string;
  swatchClass?: string;
  swatchOutline?: string;
  inputName?: string;
  checked: boolean;
  disabled: boolean;
  note?: string;
  legend?: SubLegendItem[];
  onlyLabel: string;
  /** Uploads: a remove button at the end of the row. */
  onRemove?: () => void;
}) {
  const cb = `layer-${opts.id}`;
  const descId = `layer-desc-${opts.id}`;
  const infoId = `layer-info-${opts.id}`;
  const open = openInfo.has(opts.id);
  const swatchStyle = `background:${opts.color}${opts.swatchOutline ? `;border-color:${opts.swatchOutline}` : ""}`;
  const row = h(
    "li",
    {
      class: `layer-row${opts.disabled ? " is-disabled" : ""}${opts.checked ? "" : " is-off"}`,
      "data-dataset": opts.id,
    },
    h(
      "div",
      { class: "layer-line" },
      h(
        "label",
        { for: cb },
        // value = dataset id, so DOM readers see "wdpa-mpa", not the browser default "on".
        h("input", {
          type: "checkbox",
          id: cb,
          name: opts.inputName ?? "layer",
          value: opts.id,
          checked: opts.checked,
          disabled: opts.disabled,
          "aria-describedby": descId,
          onchange: (e: Event) => toggleLayer(opts.id, (e.target as HTMLInputElement).checked),
        }),
        h("span", {
          class: `swatch${opts.swatchClass ? ` ${opts.swatchClass}` : ""}`,
          style: swatchStyle,
          "aria-hidden": "true",
        }),
        // Named by the dataset alone, so getByRole("checkbox", { name: "MPA", exact: true }) finds it (eval 12-06e).
        h("span", { class: "layer-name" }, opts.short),
      ),
      opts.note ? h("span", { class: "layer-note" }, opts.note) : null,
      h(
        "button",
        {
          type: "button",
          class: "info-btn",
          id: infoId,
          "aria-label": `About ${opts.short}`,
          "aria-expanded": String(open),
          "aria-controls": descId,
          onclick: () => {
            if (openInfo.has(opts.id)) openInfo.delete(opts.id);
            else openInfo.add(opts.id);
            keepFocus(renderLayerList);
          },
        },
        "i",
      ),
      h(
        "button",
        {
          type: "button",
          class: "only-btn",
          id: `layer-only-${opts.id}`,
          disabled: opts.disabled,
          "aria-label": opts.onlyLabel,
          title: opts.onlyLabel,
          onclick: () => {
            setLayers(new Set([opts.id]));
            toast(`Showing only ${opts.short}`);
          },
        },
        "only",
      ),
      opts.onRemove
        ? h(
            "button",
            {
              type: "button",
              class: "remove-btn",
              id: `layer-remove-${opts.id}`,
              "aria-label": `Remove ${opts.short}`,
              title: `Remove ${opts.short}`,
              onclick: opts.onRemove,
            },
            "×",
          )
        : null,
    ),
    h("p", { class: "layer-desc", id: descId, hidden: !open }, opts.desc),
  );
  if (opts.legend?.length) {
    row.append(
      h(
        "ul",
        { class: "sublegend", "aria-label": `${opts.short} legend` },
        ...opts.legend.map((l) =>
          h(
            "li",
            l.title ? { title: l.title } : {},
            h("span", {
              class: `swatch${l.variant ? ` swatch-${l.variant}` : ""}`,
              style: `background:${l.color}${l.outline ? `;border-color:${l.outline}` : ""}`,
              "aria-hidden": "true",
            }),
            l.label,
          ),
        ),
      ),
    );
  }
  return row;
}

const GROUPS: { cat: DatasetCategory; label: string }[] = [
  { cat: "protected", label: CATEGORY_LABELS.protected },
  { cat: "important", label: CATEGORY_LABELS.important },
  { cat: "pressure", label: CATEGORY_LABELS.pressure },
  { cat: "other", label: "Other" },
];

/**
 * Data layers, grouped by category. The category checkbox is the "filter by category" control:
 * it turns all of its datasets on or off. Each dataset row below it is that dataset's own layer
 * toggle. One list, so there is no second filter to keep in sync.
 */
export function renderLayerList() {
  const box = byId("layer-list");
  clear(box);
  const shown = state.datasets.filter((d) => (d.category as string) !== "reference" && available(d));
  for (const g of GROUPS) {
    const ds = shown.filter((d) => catOf(d) === g.cat);
    const isCat = g.cat !== "other";
    if (!ds.length && !isCat) continue;
    const loadedIds = ds.filter((d) => state.tilesReady.get(d.dataset_id) === true).map((d) => d.dataset_id);
    const on = loadedIds.filter((id) => state.layers.has(id)).length;
    const head = h("div", { class: "layer-group-head" });
    if (isCat) {
      const input = h("input", {
        type: "checkbox",
        id: `cat-${g.cat}`,
        name: "category",
        value: g.cat,
        checked: on > 0,
        disabled: loadedIds.length === 0,
        onchange: (e: Event) => {
          const on = (e.target as HTMLInputElement).checked;
          const next = new Set(state.layers);
          loadedIds.forEach((id) => (on ? next.add(id) : next.delete(id)));
          const gapsChanged = on && gapTypesFollowLayers(state.layers, next);
          setLayers(next);
          if (gapsChanged) applyView();
          toast(`${g.label} layers ${on ? "on" : "off"}`);
        },
      }) as HTMLInputElement;
      input.indeterminate = on > 0 && on < loadedIds.length;
      head.append(
        h(
          "label",
          { for: `cat-${g.cat}`, class: "cat-check" },
          input,
          h("span", { id: `group-${g.cat}`, class: "cat-name" }, g.label),
        ),
      );
    } else {
      head.append(h("h3", { id: `group-${g.cat}`, class: "cat-name" }, g.label));
    }
    if (!ds.length) {
      // One line: the disabled box already says "not yet"; screen readers get the full text.
      head.append(
        h(
          "span",
          { class: "layer-note" },
          h("span", { class: "sr-only" }, "Not available yet: "),
          // Same for every category; the dates are in the "N more coming" line below.
          "coming later",
        ),
      );
      box.append(h("div", { class: "layer-group is-empty", "data-category": g.cat }, head));
      continue;
    }
    const ul = h("ul", { class: "layer-list", "aria-labelledby": `group-${g.cat}` });
    for (const d of ds) {
      const loaded = state.tilesReady.get(d.dataset_id) === true;
      ul.append(
        layerRow({
          id: d.dataset_id,
          short: shortName(d),
          desc: d.title,
          color: styleFor(d).legend[0]?.color ?? "#999",
          checked: state.layers.has(d.dataset_id) && loaded,
          disabled: !loaded,
          note: loaded ? undefined : state.tilesReady.has(d.dataset_id) ? "Tiles not available yet" : "Loading…",
          legend: subLegend(d, true),
          onlyLabel: `Show only ${shortName(d)}`,
        }),
      );
    }
    box.append(h("div", { class: "layer-group", "data-category": g.cat }, head, ul));
  }
  if (state.uploads.length) {
    const ul = h("ul", { class: "layer-list", "aria-labelledby": "group-uploads" });
    for (const u of state.uploads) {
      ul.append(
        layerRow({
          id: u.id,
          short: u.name,
          desc: `Your upload: ${u.name} (${u.count} features, this browser only)`,
          color: COLORS.upload,
          checked: state.layers.has(u.id),
          disabled: false,
          onlyLabel: `Show only uploaded ${u.name}`,
          onRemove: () => removeUpload(u.id),
        }),
      );
    }
    box.append(
      h(
        "div",
        { class: "layer-group uploads-group" },
        h(
          "div",
          { class: "layer-group-head uploads-head" },
          h("h3", { id: "group-uploads", class: "cat-name" }, "Your uploads"),
        ),
        ul,
      ),
    );
  }
  renderRegionsGroup();
  const modeBox = byId("layer-mode-box");
  clear(modeBox);
  modeBox.append(layerModeRow());
  // Unreleased datasets fold into one line.
  const upcoming = upcomingDatasets();
  const coming = byId("layers-coming");
  coming.textContent = upcoming.length
    ? `${upcoming.length} more coming: ${upcoming.map(upcomingLabel).join(", ")}`
    : "";
}

/** World regions rendered in the same group + layer-row structure as dataset categories. */
function renderRegionsGroup() {
  const slot = byId("regions-slot");
  clear(slot);
  const on = state.layers.has(REGIONS_ID);
  const catInput = h("input", {
    type: "checkbox",
    id: "cat-regions",
    name: "category",
    value: "regions",
    checked: on,
    "aria-labelledby": "group-regions",
    onchange: (e: Event) => {
      const checked = (e.target as HTMLInputElement).checked;
      const next = new Set(state.layers);
      if (checked) next.add(REGIONS_ID);
      else next.delete(REGIONS_ID);
      setLayers(next);
      toast(`Regions layers ${checked ? "on" : "off"}`);
    },
  });
  const head = h(
    "div",
    { class: "layer-group-head" },
    h(
      "div",
      { class: "cat-check" },
      catInput,
      h("h3", { id: "group-regions", class: "cat-name" }, h("label", { for: "cat-regions" }, "Regions")),
    ),
  );
  const ul = h(
    "ul",
    { class: "layer-list", "aria-labelledby": "group-regions" },
    layerRow({
      id: REGIONS_ID,
      short: "World regions",
      desc: "Continent and ocean-basin outlines with their names, separate from country and EEZ boundaries.",
      color: "transparent",
      swatchClass: "swatch-region",
      swatchOutline: "var(--map-region-continent)",
      inputName: "regions",
      checked: on,
      disabled: false,
      legend: [
        { color: "transparent", outline: "var(--map-region-continent)", variant: "region", label: "Continents" },
        { color: "transparent", outline: "var(--map-region-ocean)", variant: "region-ocean", label: "Oceans" },
      ],
      onlyLabel: "Show only World regions",
    }),
  );
  slot.append(
    h("div", { class: "layer-group regions-group", role: "group", "aria-labelledby": "group-regions" }, head, ul),
  );
}

/** Take an upload off the map and out of the list (the server copy expires on its own). */
function removeUpload(id: string) {
  const u = state.uploads.find((x) => x.id === id);
  if (!u) return;
  state.uploads = state.uploads.filter((x) => x.id !== id);
  mv.removeUpload(id);
  const next = new Set(state.layers);
  next.delete(id);
  setLayers(next);
  toast(`Removed ${u.name}`);
  byId("layers-all").focus(); // the removed row took the focused button with it
}

/** One dataset's box. For an important-area type, unticking also takes it out of the gap count
 * and ticking puts it back (views.ts gapTypesFollowLayers; eval 2026-12-07b). Bulk buttons (All,
 * None, only, category heads) and the chat leave the gap types alone. */
function toggleLayer(id: string, on: boolean) {
  const next = new Set(state.layers);
  if (on) next.add(id);
  else next.delete(id);
  const gapsChanged = gapTypesFollowLayers(state.layers, next);
  setLayers(next);
  if (gapsChanged) applyView();
  toast(
    `${layerLabel(id)} layer ${on ? "on" : "off"}${gapsChanged ? (on ? ", counted in gaps" : ", not counted in gaps") : ""}`,
  );
}

export function setupLayerPanel() {
  byId("layers-all").addEventListener("click", () => {
    const next = new Set(toggleable());
    const gapsChanged = gapTypesFollowLayers(state.layers, next);
    setLayers(next);
    if (gapsChanged) applyView();
    toast("All layers on");
  });
  byId("layers-none").addEventListener("click", () => {
    setLayers(new Set());
    toast("All layers off");
  });
}

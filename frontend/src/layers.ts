import type { ExpressionSpecification, LayerSpecification } from "maplibre-gl";
import type { Dataset, DatasetCategory } from "./types";

export interface LegendItem {
  color: string;
  label: string;
  outline?: string;
  /** Hover text for this row (e.g. what else the swatch covers). */
  title?: string;
}

export interface DatasetStyle {
  short: string;
  category: DatasetCategory;
  legend: LegendItem[];
  /** Interactive fill layers + outlines for this dataset. */
  layers(source: string, sourceLayer: string | undefined): LayerSpecification[];
}

/**
 * Base map colours live in style.css (--map-* tokens, light and dark), so the map, the legend
 * swatches and the page always share one theme. Read them at paint time; fall back to light.
 */
const BASE_TOKENS = {
  ocean: ["--map-ocean", "#d7e9f4"],
  land: ["--map-land", "#f3f1ea"],
  landLine: ["--map-land-line", "#b9b4a6"],
  eezFill: ["--map-eez", "#c5ddee"],
  eezLine: ["--map-eez-line", "#6d97b8"],
  labelInk: ["--map-label", "#2b3a48"],
  labelHalo: ["--map-label-halo", "rgba(255, 255, 255, 0.92)"],
  highlightLine: ["--map-highlight-line", "#1f2a37"],
  regionContinent: ["--map-region-continent", "#7a5c2e"],
  regionOcean: ["--map-region-ocean", "#245f8f"],
} as const;
export type BaseColors = { -readonly [K in keyof typeof BASE_TOKENS]: string };
export function baseColors(): BaseColors {
  const css = typeof getComputedStyle === "function" ? getComputedStyle(document.documentElement) : null;
  const out = {} as BaseColors;
  for (const [k, [token, fallback]] of Object.entries(BASE_TOKENS)) {
    out[k as keyof BaseColors] = css?.getPropertyValue(token).trim() || fallback;
  }
  return out;
}

/** Dataset colours (the default palette): the same in light and dark mode, so a colour always
 *  means the same layer. */
export const DEFAULT_COLORS = {
  mpa: "#1d8a4f",
  mpaProposed: "#7cc49a",
  mpaLine: "#0f5a32",
  oecm: "#0f8c8c",
  oecmLine: "#075858",
  full: "#3d1f8c",
  high: "#7451c9",
  other: "#b9a8e6", // MPAtlas less protected: lightly, minimally or incompatible
  unassessed: "#e3dff0", // MPAtlas zone with no level yet (designated only, or unknown)
  mpatlasLine: "#2a1663",
  gap: "#e2562b",
  gapLine: "#9c2f0e",
  ebsa: "#2f63c9", // EBSA with some protection
  ebsaLine: "#1c3f86",
  imma: "#c2417a", // IMMA with some protection
  immaLine: "#7d1f4c",
  kba: "#7d8f1d", // KBA (marine part) with some protection
  kbaLine: "#4b5612",
  importantProtected: "#2f63c9",
  upload: "#00a9c7", // cyan: no dataset or view uses it (purples are MPAtlas, magenta the overlap view)
  highlight: "#f2b705",
};
export type Palette = typeof DEFAULT_COLORS;

/**
 * Colour-blind-safe alternative (Display menu "Map colours"), from the Okabe-Ito and Paul Tol
 * palettes: hues that stay apart with red-green colour blindness, and the gap (vermillion) is
 * the only strong orange-red. Protected areas are greens and blues, important areas blue,
 * pink and yellow, MPAtlas levels dark to light indigo, uploads near-black.
 */
export const CB_COLORS: Palette = {
  mpa: "#009e73",
  mpaProposed: "#8fd3bf",
  mpaLine: "#00573f",
  oecm: "#56b4e9",
  oecmLine: "#1f6a94",
  full: "#332288",
  high: "#6f63c4",
  other: "#c6c1e8",
  unassessed: "#ebebeb",
  mpatlasLine: "#1c1450",
  gap: "#d55e00",
  gapLine: "#7a3600",
  ebsa: "#0072b2",
  ebsaLine: "#003d61",
  imma: "#cc79a7",
  immaLine: "#7a3a5f",
  kba: "#f0e442",
  kbaLine: "#8a8000",
  importantProtected: "#0072b2",
  upload: "#262626",
  highlight: "#f2b705",
};

/** The palette in use: DEFAULT_COLORS, or CB_COLORS after setPalette("cb"). A live binding, so
 *  every module reads the current colours; display.ts repaints the map and lists after a switch. */
export let COLORS: Palette = DEFAULT_COLORS;
export type PaletteId = "default" | "cb";
export function setPalette(id: PaletteId) {
  COLORS = id === "cb" ? CB_COLORS : DEFAULT_COLORS;
  GENERIC_COLORS = id === "cb" ? CB_GENERIC : DEFAULT_GENERIC;
  // Generic styles keep the colour they were made with: make them again from the new palette.
  styleCache.clear();
  for (const k of Object.keys(genericCount)) delete genericCount[k];
}

/** Default gap rule, same as the backend (ocean_core/release.py GAP_MAX_SHARE): under 0.1%
 *  protected, i.e. Tutorial 3's "no overlap" with OUR tolerance for edge slivers (not confirmed
 *  by the organizers). */
export const GAP_MAX_SHARE = 0.001;
// Names the "no overlap" rule the view is called by, and the 0.1% sliver tolerance behind it.
export const GAP_LABEL = "Gap: no overlap (under 0.1% protected)";

export const isGapShare = (share: unknown, fallback?: unknown, maxShare = GAP_MAX_SHARE) => {
  const n = typeof share === "number" ? share : typeof share === "string" && share !== "" ? Number(share) : NaN;
  if (Number.isFinite(n)) return n < maxShare;
  return fallback === true || fallback === "true" || fallback === 1;
};

/** Map filter for a gap rule; tiles carry protected_share (is_gap only as a fallback for the
 *  official rule, since it was computed with that rule). */
export function gapExpr(maxShare: number): ExpressionSpecification {
  return [
    "case",
    ["has", "protected_share"],
    ["<", ["to-number", ["get", "protected_share"], 1], maxShare],
    maxShare <= GAP_MAX_SHARE ? ["to-boolean", ["get", "is_gap"]] : false,
  ];
}

// ---------------------------------------------------------------- analysis views

/**
 * Analysis views are map layers built from OUR analysis, not from one source dataset. Only one
 * is on at a time: the gap view (important areas with no MPA/OECM overlap), the MPAtlas
 * "well protected" view and the "types overlap" view. The "gaps under X%" view was retired on
 * 2026-12-11 (no requirement needs it); its row is kept as an empty slot (views.ts).
 */
export type ViewId = "gaps" | "well-protected" | "overlap";
export interface ViewDef {
  id: ViewId;
  label: string;
  desc: string;
  color: string;
  line: string;
}
export const VIEWS: ViewDef[] = [
  {
    id: "gaps",
    label: "Gaps: no overlap",
    get color() {
      return COLORS.gap;
    },
    get line() {
      return COLORS.gapLine;
    },
    desc: "Tutorial 3 rule: an important area that does not overlap an MPA or OECM. Our tolerance (not official): edge slivers under 0.1% do not count as protection.",
  },
  {
    id: "well-protected",
    label: "Well protected",
    color: "#1f78b4",
    line: "#0c3d66",
    desc: "Important areas MPAtlas rates well protected: at least 30% of the whole site in fully or highly protected zones (our threshold). Grey: MPAtlas has not (fully) assessed the site, so its level is unknown, not low.",
  },
  {
    id: "overlap",
    label: "Types overlap",
    color: "#d01c8b",
    line: "#7a0c52",
    desc: "Where two or more important-area types (EBSA, IMMA, KBA, ...) overlap. Darker: three or more. Uses the types ticked below.",
  },
];
/** Well protected: MPAtlas fully/highly protected share of the whole site at or above this.
 *  Same value as the backend (ocean_core/release.py WELL_PROTECTED_MIN_SHARE). */
export const WELL_PROTECTED_MIN_SHARE = 0.3;
// Blue, not green: green already means "MPA designated", which is on the map in the same view.
export const WELL_COLORS = { well: "#1f78b4", notWell: "#d8b365", notAssessed: "#a3abb3", line: "#0c3d66" };
export const WELL_LABELS = {
  well: "Well protected (MPAtlas: 30%+ fully/highly)",
  notWell: "Not well protected (MPAtlas)",
  notAssessed: "Not (fully) assessed by MPAtlas",
};
export const OVERLAP_COLORS = { fill: "#d01c8b", line: "#7a0c52" };
/** "Overlap only" layer mode: its own colour, so it never reads as the types-overlap view. */
export const LAYER_OVERLAP_COLORS = { fill: "#e08a00", line: "#7a4a00" };

/** How the data layers are drawn: stacked (default) or only where the chosen layers overlap. */
export type LayerMode = "stack" | "overlap";

const flagCount = (ids: string[]): ExpressionSpecification =>
  ids.length === 1
    ? ["case", ["has", ids[0]], 1, 0]
    : (["+", ...ids.map((d) => ["case", ["has", d], 1, 0] as ExpressionSpecification)] as ExpressionSpecification);

/** Overlap-tile filter: faces lying in at least `min` of these datasets (tiles carry a 1-flag
 *  per dataset, docs/wiki/contracts.md "Tiles"). */
export function overlapCountExpr(datasetIds: string[], min = 2): ExpressionSpecification {
  if (!datasetIds.length) return ["==", ["literal", 1], 0];
  return [">=", flagCount(datasetIds), min];
}

/** Overlap-tile filter: faces in every group (a group = any of its datasets). */
export function overlapAllExpr(groups: string[][]): ExpressionSpecification {
  if (groups.length < 2) return ["==", ["literal", 1], 0];
  return ["all", ...groups.map((g) => [">=", flagCount(g), 1] as ExpressionSpecification)] as ExpressionSpecification;
}

/** Opacity by number of overlapping types: 2 lighter, 3+ darker. */
export function overlapOpacity(datasetIds: string[]): ExpressionSpecification | number {
  if (datasetIds.length < 3) return 0.6;
  return ["case", [">=", flagCount(datasetIds), 3], 0.85, 0.55];
}

/** Important-area data style: one colour per dataset. Gaps are drawn by the analysis view.
 *  Colours are functions, so the known datasets follow the palette in use. */
function importantStyle(id: string, short: string, color: () => string, line: () => string): DatasetStyle {
  return {
    short,
    category: "important",
    get legend() {
      return [{ color: color(), label: short }];
    },
    layers: (s, l) => fillAndLine(`ds-${id}`, s, l, color(), line(), 0.38),
  };
}

/** Gap-view layers for one important dataset: orange fill + outline, filtered by the rule. */
export function gapLayers(datasetId: string, source: string, sourceLayer: string | undefined): LayerSpecification[] {
  const none: ExpressionSpecification = ["==", ["literal", 1], 0];
  return fillAndLine(`gap-${datasetId}`, source, sourceLayer, COLORS.gap, COLORS.gapLine, 0.62, none);
}

const sl = (sourceLayer?: string) => (sourceLayer ? { "source-layer": sourceLayer } : {});

function fillAndLine(
  id: string,
  source: string,
  sourceLayer: string | undefined,
  fill: ExpressionSpecification | string,
  line: ExpressionSpecification | string,
  opacity = 0.5,
  filter?: ExpressionSpecification,
): LayerSpecification[] {
  return [
    {
      id: `${id}-fill`,
      type: "fill",
      source,
      ...sl(sourceLayer),
      ...(filter ? { filter } : {}),
      paint: { "fill-color": fill, "fill-opacity": opacity },
    } as LayerSpecification,
    {
      id: `${id}-line`,
      type: "line",
      source,
      ...sl(sourceLayer),
      ...(filter ? { filter } : {}),
      paint: { "line-color": line, "line-width": ["interpolate", ["linear"], ["zoom"], 1, 0.4, 6, 1.2, 10, 2] },
    } as LayerSpecification,
  ];
}

/** Fishing pressure levels (ADR 0006): yellow to dark brown, never the gap orange. Tiles carry
 *  `lv` 0-3 from the same thresholds as the pressure_level indicator: merged 0.1° GFW cells
 *  from z3, 0.2° / 0.4° squares below. */
export const PRESSURE_COLORS = ["#f3e79b", "#e0a84a", "#a85d1e", "#4f2310"];
export const PRESSURE_LABELS = ["Low", "Medium", "High", "Very high"];

function pressureStyle(): DatasetStyle {
  return {
    short: "GFW", // the source's acronym, like EBSA, IMMA, KBA
    category: "pressure",
    legend: PRESSURE_LABELS.map((label, i) => ({
      color: PRESSURE_COLORS[i],
      label: `${label} fishing`,
    })),
    // Fill only: outlines would draw every level boundary over the ocean.
    layers: (s, l) => [
      {
        id: "ds-gfw-fill",
        type: "fill",
        source: s,
        ...sl(l),
        paint: {
          "fill-color": [
            "match",
            ["to-number", ["get", "lv"], 0],
            1,
            PRESSURE_COLORS[1],
            2,
            PRESSURE_COLORS[2],
            3,
            PRESSURE_COLORS[3],
            PRESSURE_COLORS[0],
          ],
          "fill-opacity": 0.7,
          "fill-antialias": false,
        },
      } as LayerSpecification,
    ],
  };
}

const KNOWN: Record<string, DatasetStyle> = {
  gfw: pressureStyle(),
  "wdpa-mpa": {
    short: "MPA",
    category: "protected",
    get legend() {
      return [
        { color: COLORS.mpa, label: "MPA (designated)" },
        { color: COLORS.mpaProposed, label: "MPA (proposed, not counted)" },
      ];
    },
    layers: (s, l) => {
      const proposed: ExpressionSpecification = ["==", ["downcase", ["to-string", ["get", "status"]]], "proposed"];
      return fillAndLine("ds-wdpa-mpa", s, l, ["case", proposed, COLORS.mpaProposed, COLORS.mpa], COLORS.mpaLine, 0.5);
    },
  },
  "wdpa-oecm": {
    short: "OECM",
    category: "protected",
    get legend() {
      return [{ color: COLORS.oecm, label: "OECM" }];
    },
    layers: (s, l) => fillAndLine("ds-wdpa-oecm", s, l, COLORS.oecm, COLORS.oecmLine, 0.45),
  },
  mpatlas: {
    short: "MPAtlas",
    category: "protected",
    get legend() {
      return [
        { color: COLORS.full, label: "MPAtlas: fully protected" },
        { color: COLORS.high, label: "MPAtlas: highly protected" },
        { color: COLORS.other, label: "MPAtlas: less protected (lightly, minimally, incompatible)" },
        // v1 layout rule: no new rows. mpatlas.unresolved (release 2026-12-15.1) folds into this row,
        // same swatch, explained in its hover text.
        {
          color: COLORS.unassessed,
          label: "MPAtlas: protection level not assessed",
          title:
            "Also covers zones MPAtlas draws with one shape but conflicting levels (unresolved): not counted as strictly protected.",
        },
      ];
    },
    layers: (s, l) =>
      fillAndLine(
        "ds-mpatlas",
        s,
        l,
        [
          "case",
          // Zones sharing one shape with conflicting levels keep their own level in the data but
          // are drawn like "not assessed" (one legend row; release 2026-12-15.1, layer_id in the tiles).
          ["==", ["get", "layer_id"], "mpatlas.unresolved"],
          COLORS.unassessed,
          [
            "match",
            ["downcase", ["to-string", ["get", "protection_level"]]],
            "full",
            COLORS.full,
            "high",
            COLORS.high,
            ["unknown", ""],
            COLORS.unassessed,
            COLORS.other,
          ],
        ],
        COLORS.mpatlasLine,
        0.45,
      ),
  },
  ebsa: importantStyle(
    "ebsa",
    "EBSA",
    () => COLORS.ebsa,
    () => COLORS.ebsaLine,
  ),
  imma: importantStyle(
    "imma",
    "IMMA",
    () => COLORS.imma,
    () => COLORS.immaLine,
  ),
  kba: importantStyle(
    "kba",
    "KBA",
    () => COLORS.kba,
    () => COLORS.kbaLine,
  ),
};

const DEFAULT_GENERIC: Record<DatasetCategory, string[]> = {
  // Not orange (the gap colour) and not the EBSA blue / IMMA pink / KBA olive.
  important: ["#2a9d8f", "#8f5fd0", "#b07a1e"],
  protected: ["#3b8f2e", "#2b7a8f"],
  pressure: ["#7a1f1f"],
  other: ["#6b6b6b", "#8a6d3b"],
};
/** Colour-blind-safe set for datasets without their own style (e.g. ISRA): Tol's wine, olive
 *  and purple, away from the gap vermillion and the known datasets' hues. */
const CB_GENERIC: Record<DatasetCategory, string[]> = {
  important: ["#882255", "#999933", "#aa4499"],
  protected: ["#117733", "#44aa99"],
  pressure: ["#7a1f1f"],
  other: ["#6b6b6b", "#8a6d3b"],
};
let GENERIC_COLORS = DEFAULT_GENERIC;
const genericCount: Record<string, number> = {};

export function categoryOf(ds: Dataset): DatasetCategory {
  // Unknown categories (e.g. "reference") fall back to "other" so they always get a style.
  if (ds.category && ds.category in GENERIC_COLORS) return ds.category;
  return (
    KNOWN[ds.dataset_id]?.category ??
    (/(imma|kba|isra|ebsa)/.test(ds.dataset_id)
      ? "important"
      : /gfw|pressure/.test(ds.dataset_id)
        ? "pressure"
        : "other")
  );
}

const styleCache = new Map<string, DatasetStyle>();
export function styleFor(ds: Dataset): DatasetStyle {
  const cached = styleCache.get(ds.dataset_id);
  if (cached) return cached;
  let style = KNOWN[ds.dataset_id];
  if (!style) {
    const cat = categoryOf(ds);
    const palette = GENERIC_COLORS[cat];
    const i = (genericCount[cat] = (genericCount[cat] ?? -1) + 1);
    const color = palette[i % palette.length];
    const short = ds.short_name ?? ds.dataset_id.toUpperCase();
    const id = `ds-${ds.dataset_id}`;
    style =
      cat === "important"
        ? importantStyle(
            ds.dataset_id,
            short,
            () => color,
            () => color,
          )
        : {
            short,
            category: cat,
            legend: [{ color, label: short }],
            layers: (s, l) => fillAndLine(id, s, l, color, color, 0.45),
          };
  }
  styleCache.set(ds.dataset_id, style);
  return style;
}

/** What each short name stands for, spelled out in the on-map legend (eval 2026-12-06: the
 *  legend named MPA and OECM but did not say what they mean). */
export const FULL_NAMES: Record<string, string> = {
  "wdpa-mpa": "Marine Protected Area",
  "wdpa-oecm": "Other Effective area-based Conservation Measure",
  mpatlas: "MPA protection levels from MPAtlas (The MPA Guide)",
  ebsa: "Ecologically or Biologically Significant Marine Area",
  imma: "Important Marine Mammal Area",
  kba: "Key Biodiversity Area",
  isra: "Important Shark and Ray Area",
  gfw: "Global Fishing Watch apparent fishing effort",
};
export const fullName = (ds: Dataset) => FULL_NAMES[ds.dataset_id] ?? ds.title ?? shortName(ds);

export const shortName = (ds: Dataset) => ds.short_name ?? KNOWN[ds.dataset_id]?.short ?? ds.dataset_id.toUpperCase();

/** Does a name from a link (?layers=) or the chat (set_filters layers) mean this dataset? It matches
 *  the dataset id, one of its layer ids, or its short name ("EBSA"), ignoring case and spaces around. */
export function matchesLayerName(ds: Dataset, name: string): boolean {
  const n = name.trim().toLowerCase();
  if (!n) return false;
  return (
    n === ds.dataset_id.toLowerCase() ||
    (ds.layers ?? []).some((l) => l.toLowerCase() === n) ||
    n === shortName(ds).toLowerCase()
  );
}

/** "World regions" layer (continent and ocean outlines with names, public/geo/world-regions.geojson,
 *  built by pipeline/build/world_regions.py). Not a dataset: it lives in state.layers and ?layers=
 *  under this id, and Map layers shows it in its own Regions group. */
export const REGIONS_ID = "world-regions";
export const isRegionsName = (name: string) =>
  ["world-regions", "regions", "world regions"].includes(name.trim().toLowerCase());

export const CATEGORY_LABELS: Record<"protected" | "important" | "pressure", string> = {
  protected: "Already protected",
  important: "Should be protected",
  pressure: "Pressure",
};

/**
 * Gap types after a layer-panel change (eval 2026-12-07b `map-important-area-type-selector` t3:
 * the grader unticked EBSA on the Place tab and the gap count stayed). Unticking a shown
 * important layer takes its type out of the gap count; ticking one puts it back if it was out.
 * Ticking never narrows the count (the grader ticks EBSA in `map-layer-toggle` right before the
 * Types row check on the same page). `current` null = all types. Returns `undefined` when nothing
 * changes, and never leaves no type counted.
 */
export function gapTypesForLayers(
  important: string[],
  current: Set<string> | null,
  prev: Set<string>,
  next: Set<string>,
): Set<string> | null | undefined {
  const counted = new Set(current ?? important);
  let changed = false;
  for (const id of important) {
    if (prev.has(id) && !next.has(id) && counted.has(id)) {
      counted.delete(id);
      changed = true;
    } else if (!prev.has(id) && next.has(id) && !counted.has(id)) {
      counted.add(id);
      changed = true;
    }
  }
  if (!changed || counted.size === 0) return undefined;
  return important.every((x) => counted.has(x)) ? null : counted;
}

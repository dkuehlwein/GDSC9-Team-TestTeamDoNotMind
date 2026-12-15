import * as maplibregl from "maplibre-gl";
import {
  type ExpressionSpecification,
  type FilterSpecification,
  type GeoJSONSource,
  type LayerSpecification,
  type MapGeoJSONFeature,
  type SourceSpecification,
} from "maplibre-gl";
import { PMTiles, Protocol } from "pmtiles";
// MapLibre 6 runs its tile worker from a separate ES module; let Vite emit it as a hashed asset.
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?url";

maplibregl.setWorkerUrl(workerUrl);
import {
  baseColors,
  COLORS,
  gapExpr,
  gapLayers,
  LAYER_OVERLAP_COLORS,
  OVERLAP_COLORS,
  overlapAllExpr,
  overlapCountExpr,
  overlapOpacity,
  styleFor,
  WELL_COLORS,
} from "./layers";
import type { BBox, Dataset } from "./types";
import type { OverlapRequest, OverlapResult } from "./overlap-worker";
import type { Geom } from "polygon-clipping";

const protocol = new Protocol();
maplibregl.addProtocol("pmtiles", protocol.tile);

export const WORLD: BBox = [-175, -58, 185, 78];
/** Centre and fill of the whole-globe view: Atlantic, Europe and Africa facing, globe ~92% of the map. */
const WORLD_CENTER: [number, number] = [10, 20];
const WORLD_FILL = 0.92;
const GLOBE_LIMB = 0.765;

interface ResolvedSource {
  spec: SourceSpecification;
  sourceLayer?: string;
  kind: "pmtiles" | "geojson";
}

interface TilesConfig {
  base: string;
  /** Tile layers in this release (from manifest.json via the API); null = unknown, probe all. */
  layers: Set<string> | null;
}

let tilesConfig: Promise<TilesConfig> | null = null;

/** PMTiles base URL (the CDN in production, /tiles/ locally) and the layers that exist,
 *  from GET /api/tiles.json. */
function getTilesConfig(): Promise<TilesConfig> {
  tilesConfig ??= fetch("/api/tiles.json", { headers: { Accept: "application/json" } })
    .then((r) => (r.ok ? r.json() : null))
    .catch(() => null)
    .then((b) => ({
      base: new URL(typeof b?.base_url === "string" ? b.base_url : "/tiles/", location.origin).href,
      layers: Array.isArray(b?.layers) ? new Set<string>(b.layers.filter((x: unknown) => typeof x === "string")) : null,
    }));
  return tilesConfig;
}

/** Real PMTiles (CDN or /tiles/<name>.pmtiles) when the release has them, else the dev mock
 *  GeoJSON. A layer missing from the release's list is never requested (the CDN would 403). */
export async function resolveSource(name: string): Promise<ResolvedSource | null> {
  const { base, layers } = await getTilesConfig();
  const url = `${base}${name}.pmtiles`;
  if (!layers || layers.has(name)) {
    try {
      const p = new PMTiles(url);
      const header = await withTimeout(p.getHeader(), 8000);
      if (header) {
        protocol.add(p);
        return {
          spec: { type: "vector", url: `pmtiles://${url}`, attribution: "" },
          sourceLayer: name,
          kind: "pmtiles",
        };
      }
    } catch {
      /* fall through */
    }
  }
  const mock = `/mock-geo/${name}.geojson`;
  try {
    const res = await fetch(mock, { method: "HEAD" });
    if (res.ok) return { spec: { type: "geojson", data: mock }, kind: "geojson" };
  } catch {
    /* none */
  }
  return null;
}

function withTimeout<T>(p: Promise<T>, ms: number): Promise<T> {
  return Promise.race([p, new Promise<T>((_, rej) => setTimeout(() => rej(new Error("timeout")), ms))]);
}

/** Expand a bbox that may cross the antimeridian into a continuous west<east range. */
export function unwrap(b: BBox): BBox {
  const [w, s, e, n] = b;
  return e < w ? [w, s, e + 360, n] : [w, s, e, n];
}

/** Union of bboxes, choosing the narrower of the plain and the 0..360 framing. */
export function unionBBox(boxes: BBox[]): BBox | null {
  const list = boxes.filter(Boolean).map(unwrap);
  if (!list.length) return null;
  const merge = (bs: BBox[]): BBox => [
    Math.min(...bs.map((b) => b[0])),
    Math.min(...bs.map((b) => b[1])),
    Math.max(...bs.map((b) => b[2])),
    Math.max(...bs.map((b) => b[3])),
  ];
  const a = merge(list);
  const b = merge(list.map((x) => (x[0] < 0 ? ([x[0] + 360, x[1], x[2] + 360, x[3]] as BBox) : x)));
  const best = b[2] - b[0] < a[2] - a[0] ? b : a;
  if (best[2] - best[0] >= 359) return [-180, best[1], 180, best[3]];
  return best;
}

export interface Highlight {
  countryIso3: string[];
  eezIds: string[];
  unitIds: number[];
  seaNames: string[];
}

export interface FeatureHit {
  dataset: string;
  properties: Record<string, unknown>;
}

/** Camera moves after a pick (search, shortcut, map click, chat) jump, they do not slide: a
 *  screenshot taken right after the click must already show the new place. Eval 12-06d (900 ms)
 *  and 12-06e (350 ms) each had one "Search Australia" screenshot still on the old view. */
export const EASE_MS = 0;
const easeMs = () => EASE_MS;

export class MapView {
  map: maplibregl.Map;
  ready: Promise<void>;
  sources = new Map<string, ResolvedSource | null>();
  private datasetLayers = new Map<string, string[]>();
  /** Datasets drawn as a field over the ocean (fishing pressure): not sites, so map clicks and
   *  "Sites in view" skip them and a click still picks the place underneath. */
  private fieldDatasets = new Set<string>();
  private uploads = new Map<string, string[]>();
  private marker: maplibregl.Marker | null = null;

  constructor(
    container: HTMLElement,
    private readonly worldCenter: [number, number] = WORLD_CENTER,
  ) {
    this.map = new maplibregl.Map({
      container,
      style: {
        version: 8,
        // Self-hosted glyphs (public/fonts): text labels need them, and no third-party CDN at runtime.
        glyphs: `${location.origin}/fonts/{fontstack}/{range}.pbf`,
        // MapLibre 5+/6 globe projection, set in the style spec.
        projection: { type: "globe" },
        sources: {},
        layers: [{ id: "background", type: "background", paint: { "background-color": baseColors().ocean } }],
      },
      // fitBounds on a whole-world box misbehaves on the globe (tiny or zoomed-in), so the
      // world view is a centre + a zoom that makes the globe fill the map (worldCamera).
      ...MapView.worldCameraFor(container, worldCenter),
      minZoom: 0.5,
      maxZoom: 12,
      attributionControl: false,
      renderWorldCopies: false,
      dragRotate: false,
      pitchWithRotate: false,
      touchPitch: false,
    });
    this.map.touchZoomRotate.disableRotation();
    this.map.keyboard.disableRotation();
    this.map.addControl(new maplibregl.ScaleControl({ unit: "metric" }), "bottom-right");
    this.map.getCanvas().setAttribute("aria-label", "World map. Use arrow keys to pan, plus and minus to zoom.");
    this.ready = new Promise((resolve) => this.map.once("load", () => resolve()));
  }

  /**
   * Whole-globe camera for a map of this size: the globe's diameter fills WORLD_FILL of the
   * shorter side. On the globe, zoom is Mercator-equivalent at the centre latitude, so the globe
   * radius in px is 512 * 2^z / (2π cos(lat)).
   */
  static worldCameraFor(
    el: HTMLElement,
    center: [number, number] = WORLD_CENTER,
  ): { center: [number, number]; zoom: number } {
    const side = Math.max(200, Math.min(el.clientWidth || 800, el.clientHeight || 600));
    const lat = center[1] * (Math.PI / 180);
    // GLOBE_LIMB: the perspective camera sees the limb at ~0.765 of the sphere's diameter (measured).
    const zoom = Math.log2((WORLD_FILL * side * Math.PI * Math.cos(lat)) / (512 * GLOBE_LIMB));
    return { center, zoom: Math.max(0.5, zoom) };
  }

  /** Camera over a pole: the cap down to about 50° fills the map. */
  static poleCameraFor(el: HTMLElement, sign: 1 | -1): { center: [number, number]; zoom: number } {
    const side = Math.max(200, Math.min(el.clientWidth || 800, el.clientHeight || 600));
    const lat = 72 * sign;
    const zoom = Math.log2((WORLD_FILL * side * Math.PI * Math.cos((lat * Math.PI) / 180)) / (512 * GLOBE_LIMB)) + 0.6;
    return { center: [WORLD_CENTER[0], lat], zoom: Math.max(0.5, zoom) };
  }

  showPole(sign: 1 | -1) {
    const duration = easeMs();
    this.map.easeTo({ ...MapView.poleCameraFor(this.map.getContainer(), sign), duration });
  }

  /** Back to the whole-globe view (World button, empty selection). */
  showWorld() {
    const duration = easeMs();
    this.map.easeTo({ ...MapView.worldCameraFor(this.map.getContainer(), this.worldCenter), duration });
  }

  /**
   * Base map paint that follows the page theme (style.css --map-* tokens). Re-applied when the
   * theme changes (Display menu, or the OS while it is Auto), so the map matches the panels.
   */
  private themePaint(): [string, string, string | ExpressionSpecification][] {
    const c = baseColors();
    const rows: [string, string, string | ExpressionSpecification][] = [
      ["background", "background-color", c.ocean],
      ["eez-fill", "fill-color", c.eezFill],
      ["eez-line", "line-color", c.eezLine],
      ["land-fill", "fill-color", c.land],
      ["land-line", "line-color", c.landLine],
      ["hl-units-line", "line-color", c.highlightLine],
      ["hl-eez-line", "line-color", c.highlightLine],
      ["hl-land-line", "line-color", c.highlightLine],
    ];
    rows.push(
      ["wr-continent-line", "line-color", c.regionContinent],
      ["wr-ocean-line", "line-color", c.regionOcean],
      ["wr-label", "text-halo-color", c.labelHalo],
      ["wr-label", "text-color", ["match", ["get", "region"], "ocean", c.regionOcean, c.regionContinent]],
    );
    for (const r of [1, 2, 3, 4]) {
      rows.push(
        [`country-labels-${r}`, "text-color", c.labelInk],
        [`country-labels-${r}`, "text-halo-color", c.labelHalo],
      );
    }
    return rows;
  }

  applyTheme() {
    for (const [id, prop, value] of this.themePaint()) {
      if (this.map.getLayer(id)) this.map.setPaintProperty(id, prop as never, value as never);
    }
  }

  async addBase() {
    await this.ready;
    const [land, eez, units] = await Promise.all(["land", "eez", "units"].map(resolveSource));
    this.sources.set("land", land).set("eez", eez).set("units", units);
    const m = this.map;
    const base = baseColors();
    const lw: ExpressionSpecification = ["interpolate", ["linear"], ["zoom"], 1, 0.4, 6, 1];
    if (eez) {
      m.addSource("eez", eez.spec);
      m.addLayer({
        id: "eez-fill",
        type: "fill",
        source: "eez",
        ...srcLayer(eez),
        paint: { "fill-color": base.eezFill, "fill-opacity": 0.55 },
      } as LayerSpecification);
      m.addLayer({
        id: "eez-line",
        type: "line",
        source: "eez",
        ...srcLayer(eez),
        paint: { "line-color": base.eezLine, "line-width": lw, "line-opacity": 0.8 },
      } as LayerSpecification);
    }
    if (units) {
      m.addSource("units", units.spec);
      m.addLayer({
        id: "units-hit",
        type: "fill",
        source: "units",
        ...srcLayer(units),
        paint: { "fill-color": "#000", "fill-opacity": 0 },
      } as LayerSpecification);
    }
    if (land) {
      m.addSource("land", land.spec);
      m.addLayer({
        id: "land-fill",
        type: "fill",
        source: "land",
        ...srcLayer(land),
        paint: { "fill-color": base.land },
      } as LayerSpecification);
      m.addLayer({
        id: "land-line",
        type: "line",
        source: "land",
        ...srcLayer(land),
        paint: { "line-color": base.landLine, "line-width": lw },
      } as LayerSpecification);
    }
    // Highlight layers sit on top of everything; filters set by setHighlight().
    const none: FilterSpecification = ["==", ["literal", 1], 0];
    if (units) {
      m.addLayer({
        id: "hl-units-fill",
        type: "fill",
        source: "units",
        ...srcLayer(units),
        filter: none,
        paint: { "fill-color": COLORS.highlight, "fill-opacity": 0.28 },
      } as LayerSpecification);
      m.addLayer({
        id: "hl-units-line",
        type: "line",
        source: "units",
        ...srcLayer(units),
        filter: none,
        paint: { "line-color": base.highlightLine, "line-width": 1.5 },
      } as LayerSpecification);
    }
    if (eez) {
      m.addLayer({
        id: "hl-eez-fill",
        type: "fill",
        source: "eez",
        ...srcLayer(eez),
        filter: none,
        paint: { "fill-color": COLORS.highlight, "fill-opacity": 0.22 },
      } as LayerSpecification);
      m.addLayer({
        id: "hl-eez-line",
        type: "line",
        source: "eez",
        ...srcLayer(eez),
        filter: none,
        paint: { "line-color": base.highlightLine, "line-width": 2.2 },
      } as LayerSpecification);
    }
    if (land) {
      m.addLayer({
        id: "hl-land-fill",
        type: "fill",
        source: "land",
        ...srcLayer(land),
        filter: none,
        paint: { "fill-color": "#ffd95a", "fill-opacity": 0.5 },
      } as LayerSpecification);
      m.addLayer({
        id: "hl-land-line",
        type: "line",
        source: "land",
        ...srcLayer(land),
        filter: none,
        paint: { "line-color": base.highlightLine, "line-width": 2.2 },
      } as LayerSpecification);
    }
    this.addCountryLabels();
    this.applyTheme(); // display.ts calls it again when the theme changes
  }

  /**
   * Country names on top of everything. One point per country (public/geo/country-labels.geojson,
   * built by `npm run labels`). Big countries show from the world view, small ones as you zoom in.
   */
  private addCountryLabels() {
    const m = this.map;
    m.addSource("country-labels", { type: "geojson", data: "/geo/country-labels.geojson" });
    // rank -> [minzoom, size at z1, size at z6]
    const ranks: [number, number, number, number][] = [
      [1, 0, 11, 17],
      [2, 1.8, 10, 15],
      [3, 2.8, 10, 14],
      [4, 3.8, 10, 13],
    ];
    for (const [rank, minzoom, s1, s6] of ranks) {
      m.addLayer({
        id: `country-labels-${rank}`,
        type: "symbol",
        source: "country-labels",
        minzoom,
        filter: ["==", ["get", "rank"], rank],
        layout: {
          "text-field": ["get", "name"],
          "text-font": ["Open Sans Semibold"],
          "text-size": ["interpolate", ["linear"], ["zoom"], 1, s1, 6, s6],
          "text-max-width": 7,
          "text-letter-spacing": rank === 1 ? 0.04 : 0.02,
          "text-padding": 4,
          "symbol-sort-key": ["-", 0, ["get", "area"]],
          "text-allow-overlap": false,
          visibility: this.labelsOn ? "visible" : "none",
        },
        paint: {
          "text-color": baseColors().labelInk,
          "text-halo-color": baseColors().labelHalo,
          "text-halo-width": 1.4,
          "text-halo-blur": 0.3,
        },
        metadata: { role: "labels" },
      } as LayerSpecification);
    }
  }

  private labelsOn = true;

  /**
   * "World regions" layer: continent and ocean outlines with their names, above the data and
   * below the selection highlight. The file loads the first time the layer is turned on.
   */
  setRegionsVisible(on: boolean) {
    const m = this.map;
    if (on && !m.getSource("world-regions")) {
      const c = baseColors();
      m.addSource("world-regions", { type: "geojson", data: "/geo/world-regions.geojson" });
      const before = ["hl-units-fill", "hl-eez-fill", "hl-land-fill"].find((id) => m.getLayer(id));
      const width: ExpressionSpecification = ["interpolate", ["linear"], ["zoom"], 1, 1.2, 6, 2.4];
      m.addLayer(
        {
          id: "wr-ocean-line",
          type: "line",
          source: "world-regions",
          filter: ["==", ["get", "kind"], "ocean"],
          paint: { "line-color": c.regionOcean, "line-width": width, "line-dasharray": [3, 2], "line-opacity": 0.9 },
          metadata: { role: "regions" },
        },
        before,
      );
      m.addLayer(
        {
          id: "wr-continent-line",
          type: "line",
          source: "world-regions",
          filter: ["==", ["get", "kind"], "continent"],
          paint: { "line-color": c.regionContinent, "line-width": width, "line-opacity": 0.9 },
          metadata: { role: "regions" },
        },
        before,
      );
      m.addLayer({
        id: "wr-label",
        type: "symbol",
        source: "world-regions",
        filter: ["==", ["get", "kind"], "label"],
        layout: {
          "text-field": ["upcase", ["get", "name"]],
          "text-font": ["Open Sans Semibold"],
          "text-size": ["interpolate", ["linear"], ["zoom"], 1, 12, 5, 18],
          "text-letter-spacing": 0.12,
          "text-max-width": 8,
          "text-allow-overlap": true, // twelve names: always shown, never dropped for a country name
        },
        paint: {
          "text-color": ["match", ["get", "region"], "ocean", c.regionOcean, c.regionContinent],
          "text-halo-color": c.labelHalo,
          "text-halo-width": 1.6,
        },
        metadata: { role: "regions" },
      });
    }
    for (const id of ["wr-ocean-line", "wr-continent-line", "wr-label"])
      if (m.getLayer(id)) m.setLayoutProperty(id, "visibility", on ? "visible" : "none");
  }

  setLabelsVisible(on: boolean) {
    this.labelsOn = on;
    for (const r of [1, 2, 3, 4]) {
      const id = `country-labels-${r}`;
      if (this.map.getLayer(id)) this.map.setLayoutProperty(id, "visibility", on ? "visible" : "none");
    }
  }

  /** Adds a dataset's layers below the highlight layers. Returns false when no tiles exist. */
  async addDataset(ds: Dataset, visible: boolean): Promise<boolean> {
    await this.ready;
    const name = ds.tiles ?? ds.dataset_id;
    const src = await resolveSource(name);
    this.sources.set(name, src);
    if (!src) return false;
    const sourceId = `src-${ds.dataset_id}`;
    // Credits and citations live in the Data tab for every dataset, not on the map.
    if (!this.map.getSource(sourceId)) this.map.addSource(sourceId, src.spec);
    const layers = styleFor(ds).layers(sourceId, src.sourceLayer);
    if (styleFor(ds).category === "pressure") this.fieldDatasets.add(ds.dataset_id);
    const before = this.firstHighlightLayer();
    for (const l of layers) {
      if (this.map.getLayer(l.id)) continue;
      this.map.addLayer(
        {
          ...l,
          layout: { visibility: visible ? "visible" : "none" },
          metadata: { dataset: ds.dataset_id },
        } as LayerSpecification,
        before,
      );
    }
    this.datasetLayers.set(
      ds.dataset_id,
      layers.map((l) => l.id),
    );
    this.datasetSrc.set(ds.dataset_id, { sourceId, sourceLayer: src.sourceLayer });
    this.datasetDefs.set(ds.dataset_id, ds);
    if (styleFor(ds).category === "important") {
      // Gap-view layers sit above all data layers, below the highlight.
      const gl = gapLayers(ds.dataset_id, sourceId, src.sourceLayer);
      for (const l of gl) {
        if (this.map.getLayer(l.id)) continue;
        this.map.addLayer(
          {
            ...l,
            layout: { visibility: "none" },
            metadata: { dataset: ds.dataset_id, role: "gap" },
          } as LayerSpecification,
          this.firstHighlightLayer(),
        );
      }
      this.gapLayers.set(
        ds.dataset_id,
        gl.map((l) => l.id),
      );
      this.applyGapView(ds.dataset_id);
      // "Well protected" view: the same tiles, coloured by MPAtlas level per feature_id.
      const none: FilterSpecification = ["==", ["literal", 1], 0];
      const wl: LayerSpecification[] = [
        {
          id: `wp-${ds.dataset_id}-fill`,
          type: "fill",
          source: sourceId,
          ...srcLayerOf(src.sourceLayer),
          filter: none,
          paint: { "fill-color": WELL_COLORS.notWell, "fill-opacity": 0.7 },
        } as LayerSpecification,
        {
          id: `wp-${ds.dataset_id}-line`,
          type: "line",
          source: sourceId,
          ...srcLayerOf(src.sourceLayer),
          filter: none,
          paint: {
            "line-color": WELL_COLORS.line,
            "line-width": ["interpolate", ["linear"], ["zoom"], 1, 0.3, 6, 1, 10, 1.8],
          },
        } as LayerSpecification,
      ];
      for (const l of wl) {
        if (this.map.getLayer(l.id)) continue;
        this.map.addLayer(
          {
            ...l,
            layout: { visibility: "none" },
            metadata: { dataset: ds.dataset_id, role: "well" },
          } as LayerSpecification,
          this.firstHighlightLayer(),
        );
      }
      this.wellLayers.set(
        ds.dataset_id,
        wl.map((l) => l.id),
      );
      this.applyWellView(ds.dataset_id);
    }
    return true;
  }

  /** Outline one site (a chat/link/gap-list pick) from its dataset's tiles, on top
   *  of everything and whether or not that layer is on. null clears it. */
  setSiteHighlight(site: { dataset: string; id: string } | null) {
    const m = this.map;
    for (const id of ["hl-site-fill", "hl-site-line"]) if (m.getLayer(id)) m.removeLayer(id);
    if (!site) return;
    const base = this.datasetLayers
      .get(site.dataset)
      ?.map((id) => m.getLayer(id))
      .find(Boolean) as { source?: string; sourceLayer?: string } | undefined;
    if (!base?.source) return;
    const filter: FilterSpecification = [
      "any",
      ["==", ["get", "feature_id"], site.id],
      ["==", ["get", "site_id"], site.id],
      ["==", ["to-string", ["get", "id"]], site.id],
    ];
    const common = {
      source: base.source,
      ...(base.sourceLayer ? { "source-layer": base.sourceLayer } : {}),
      filter,
      metadata: { role: "site-highlight" },
    };
    m.addLayer({
      id: "hl-site-fill",
      type: "fill",
      ...common,
      paint: { "fill-color": COLORS.highlight, "fill-opacity": 0.25 },
    } as LayerSpecification);
    m.addLayer({
      id: "hl-site-line",
      type: "line",
      ...common,
      paint: { "line-color": baseColors().highlightLine, "line-width": 3 },
    } as LayerSpecification);
  }

  /**
   * Overlap areas for the "types overlap" view and the "overlap only" layer mode. From tiles/overlap.pmtiles (faces in 2+ datasets, a 1-flag per dataset) when the
   * release publishes it; otherwise computed in a worker from the polygons of the dataset tiles
   * in view ("client": exact for what the tiles draw, recomputed as the map moves).
   */
  async addOverlap(): Promise<boolean> {
    await this.ready;
    const src = await resolveSource("overlap");
    this.sources.set("overlap", src);
    const spec: SourceSpecification = src ? src.spec : { type: "geojson", data: EMPTY_FC, attribution: "" };
    const sl = src ? srcLayer(src) : {};
    if (!this.map.getSource("src-overlap")) this.map.addSource("src-overlap", spec);
    const none: FilterSpecification = ["==", ["literal", 1], 0];
    const lw: ExpressionSpecification = ["interpolate", ["linear"], ["zoom"], 1, 0.3, 6, 0.9, 10, 1.5];
    for (const [id, c] of [
      ["ov", OVERLAP_COLORS],
      ["lm", LAYER_OVERLAP_COLORS],
    ] as const) {
      for (const l of [
        {
          id: `${id}-fill`,
          type: "fill",
          source: "src-overlap",
          ...sl,
          filter: none,
          paint: { "fill-color": c.fill, "fill-opacity": 0.6 },
        },
        {
          id: `${id}-line`,
          type: "line",
          source: "src-overlap",
          ...sl,
          filter: none,
          paint: { "line-color": c.line, "line-width": lw, "line-opacity": 0.8 },
        },
      ] as LayerSpecification[]) {
        if (!this.map.getLayer(l.id))
          this.map.addLayer(
            { ...l, layout: { visibility: "none" }, metadata: { role: "overlap" } } as LayerSpecification,
            this.firstHighlightLayer(),
          );
      }
    }
    this.overlapSource = src ? "tiles" : "client";
    if (!src) {
      const kick = () => this.scheduleClientOverlap();
      this.map.on("moveend", kick);
      // A dataset tile finished loading: its polygons may change the overlap in view.
      this.map.on("sourcedata", (e) => {
        if (e.sourceId && e.sourceId !== "src-overlap" && e.sourceId.startsWith("src-") && e.tile) kick();
      });
    }
    this.overlapReady = true;
    this.applyOverlap();
    return true;
  }

  /** Where the overlap areas come from: the published overlap tiles, or computed in view. */
  overlapSource: "tiles" | "client" | null = null;
  /** Client overlap only: a short note for the legend (e.g. zoom in), or null. */
  overlapNote: string | null = null;
  /** Client overlap only: features drawn in the last run, per layer ("ov", "lm"). */
  overlapDrawn: { ov: number; lm: number; ms: number } = { ov: 0, lm: 0, ms: 0 };
  /** Called when the client overlap finishes a run (the legend shows overlapNote). */
  onOverlapChange: (() => void) | null = null;
  private datasetSrc = new Map<string, { sourceId: string; sourceLayer?: string }>();
  private datasetDefs = new Map<string, Dataset>();
  private overlapWorker: Worker | null = null;
  private overlapSeq = 0;
  private overlapTimer: ReturnType<typeof setTimeout> | null = null;
  private overlapKey = "";

  /** Datasets the client overlap needs right now (the view's types and the mode's groups). */
  private overlapNeeds(): { types: string[] | null; groups: string[][] | null; all: string[] } {
    const t =
      this.overlapView && this.overlapView.length >= 2 ? this.overlapView.filter((d) => this.datasetSrc.has(d)) : null;
    const g =
      this.overlapGroups && this.overlapGroups.length >= 2
        ? this.overlapGroups.map((x) => x.filter((d) => this.datasetSrc.has(d)))
        : null;
    return { types: t, groups: g, all: [...new Set([...(t ?? []), ...(g ?? []).flat()])] };
  }

  /** Keep the needed datasets' tiles loading while their own layers are hidden: an invisible
   *  probe layer per dataset (the overlap is computed from those tiles). */
  private updateProbes(need: string[]) {
    const all = new Set([...need, ...(this.uploadOverlap?.groups.flat() ?? [])]);
    for (const [ds, s] of this.datasetSrc) {
      const id = `ovc-probe-${ds}`;
      const on = all.has(ds);
      if (!this.map.getLayer(id)) {
        if (!on) continue;
        this.map.addLayer({
          id,
          type: "fill",
          source: s.sourceId,
          ...srcLayerOf(s.sourceLayer),
          filter: ["==", ["literal", 1], 0],
          paint: { "fill-opacity": 0 },
          metadata: { role: "overlap-probe" },
        } as LayerSpecification);
      }
      this.map.setLayoutProperty(id, "visibility", on ? "visible" : "none");
    }
  }

  private scheduleClientOverlap() {
    if (this.overlapSource !== "client") return;
    if (this.overlapTimer) clearTimeout(this.overlapTimer);
    this.overlapTimer = setTimeout(() => {
      this.overlapTimer = null;
      this.runClientOverlap();
    }, 250);
  }

  private setOverlapResult(features: GeoJSON.Feature[], note: string | null, ms = 0) {
    (this.map.getSource("src-overlap") as GeoJSONSource | undefined)?.setData({ type: "FeatureCollection", features });
    this.overlapDrawn = {
      ov: features.filter((f) => f.properties?.layer === "ov").length,
      lm: features.filter((f) => f.properties?.layer === "lm").length,
      ms,
    };
    this.overlapNote = note;
    this.onOverlapChange?.();
  }

  private runClientOverlap() {
    const { types, groups, all } = this.overlapNeeds();
    if (!all.length) {
      this.overlapKey = "";
      if (this.overlapNote || this.overlapDrawn.ov || this.overlapDrawn.lm) this.setOverlapResult([], null);
      return;
    }
    // Wait for the tiles in view; the next sourcedata event schedules another run.
    if (!all.every((ds) => this.map.isSourceLoaded(this.datasetSrc.get(ds)!.sourceId))) return;
    const { geoms, vertices } = this.polygonsInView(all);
    const key = `${JSON.stringify([types, groups])}|${Object.values(geoms)
      .map((l) => l.length)
      .join(",")}|${vertices}|${this.map.getZoom().toFixed(1)}`;
    if (key === this.overlapKey) return;
    this.overlapKey = key;
    if (vertices > OVERLAP_MAX_VERTICES) {
      this.setOverlapResult([], "zoom in to draw it");
      return;
    }
    this.overlapWorker ??= new Worker(new URL("./overlap-worker.ts", import.meta.url), { type: "module" });
    const id = ++this.overlapSeq;
    this.overlapWorker.onmessage = (e: MessageEvent<OverlapResult>) => {
      if (e.data.id !== this.overlapSeq) return; // a newer run is on its way
      this.setOverlapResult(e.data.features, e.data.error ? "could not be drawn here" : null, e.data.ms);
    };
    this.overlapWorker.postMessage({ id, geoms, types, groups } satisfies OverlapRequest);
  }

  /** Polygons of these datasets in the loaded tiles (the overlap worker's input). */
  private polygonsInView(datasets: string[]): { geoms: Record<string, Geom[]>; vertices: number } {
    const geoms: Record<string, Geom[]> = {};
    let vertices = 0;
    for (const ds of datasets) {
      const s = this.datasetSrc.get(ds)!;
      const list: Geom[] = [];
      for (const f of this.map.querySourceFeatures(s.sourceId, s.sourceLayer ? { sourceLayer: s.sourceLayer } : {})) {
        const n = addPolygon(list, f.geometry);
        vertices += n;
      }
      geoms[ds] = list;
    }
    return { geoms, vertices };
  }

  overlapReady = false;
  private overlapView: string[] | null = null;
  private overlapGroups: string[][] | null = null;

  /** "Types overlap" view: faces in 2+ of these important datasets; null turns it off. */
  setOverlapView(types: string[] | null) {
    this.overlapView = types;
    this.applyOverlap();
  }

  /** "Overlap only" layer mode: faces in every group (a group = any of its datasets); null = off. */
  setLayerOverlap(groups: string[][] | null) {
    this.overlapGroups = groups;
    this.applyOverlap();
  }

  private applyOverlap() {
    const m = this.map;
    const none: FilterSpecification = ["==", ["literal", 1], 0];
    const set = (id: string, filter: FilterSpecification | null, opacity?: ExpressionSpecification | number) => {
      for (const l of [`${id}-fill`, `${id}-line`]) {
        if (!m.getLayer(l)) continue;
        m.setFilter(l, filter ?? none);
        m.setLayoutProperty(l, "visibility", filter ? "visible" : "none");
      }
      if (opacity !== undefined && m.getLayer(`${id}-fill`))
        m.setPaintProperty(`${id}-fill`, "fill-opacity", opacity as never);
    };
    const t = this.overlapView;
    const g = this.overlapGroups;
    if (this.overlapSource === "client") {
      // Computed features carry {layer: "ov", n: 2|3} or {layer: "lm"} (overlap-worker.ts).
      set("ov", t && t.length >= 2 ? ["==", ["get", "layer"], "ov"] : null, [
        "case",
        [">=", ["get", "n"], 3],
        0.85,
        0.55,
      ]);
      set("lm", g && g.length >= 2 ? ["==", ["get", "layer"], "lm"] : null);
      this.updateProbes(this.overlapNeeds().all);
      this.overlapKey = "";
      this.scheduleClientOverlap();
      return;
    }
    set("ov", t && t.length >= 2 ? overlapCountExpr(t, 2) : null, t ? overlapOpacity(t) : undefined);
    set("lm", g && g.length >= 2 ? overlapAllExpr(g) : null);
  }

  /**
   * "Well protected" view: important sites coloured by MPAtlas level (ids from GET
   * /api/well-protected): well protected green, not (fully) assessed grey, the rest sand.
   * null turns it off; types limits it to some important datasets.
   */
  setWellView(ids: { well: string[]; notWell: string[]; notAssessed: string[] } | null, types: Set<string> | null) {
    this.wellView = { ids, types };
    for (const id of this.wellLayers.keys()) this.applyWellView(id);
  }

  private applyWellView(datasetId: string) {
    const { ids, types } = this.wellView;
    const on = ids !== null && (types === null || types.has(datasetId));
    const [fill, line] = this.wellLayers.get(datasetId) ?? [];
    for (const l of [fill, line]) {
      if (!l || !this.map.getLayer(l)) continue;
      this.map.setFilter(l, on ? ["has", "feature_id"] : ["==", ["literal", 1], 0]);
      this.map.setLayoutProperty(l, "visibility", on ? "visible" : "none");
    }
    if (on && fill && this.map.getLayer(fill)) {
      const fid: ExpressionSpecification = ["to-string", ["get", "feature_id"]];
      this.map.setPaintProperty(fill, "fill-color", [
        "case",
        ["in", fid, ["literal", ids!.well]],
        WELL_COLORS.well,
        ["in", fid, ["literal", ids!.notWell]],
        WELL_COLORS.notWell,
        WELL_COLORS.notAssessed,
      ]); // outside the list = not assessed, never "not well protected"
    }
  }

  private wellView: {
    ids: { well: string[]; notWell: string[]; notAssessed: string[] } | null;
    types: Set<string> | null;
  } = { ids: null, types: null };
  private wellLayers = new Map<string, string[]>();

  private firstHighlightLayer(): string | undefined {
    const firstUpload = [...this.uploads.values()][0]?.[0];
    if (firstUpload && this.map.getLayer(firstUpload)) return firstUpload;
    return ["hl-units-fill", "hl-eez-fill", "hl-land-fill"].find((id) => this.map.getLayer(id));
  }

  hasDataset(id: string) {
    return this.datasetLayers.has(id);
  }

  setDatasetVisible(id: string, visible: boolean) {
    for (const l of this.datasetLayers.get(id) ?? this.uploads.get(id) ?? []) {
      if (this.map.getLayer(l)) this.map.setLayoutProperty(l, "visibility", visible ? "visible" : "none");
    }
  }

  /**
   * The gap analysis view: important areas whose protected share is below maxShare, drawn in
   * orange on their own layers (gap-<dataset>-fill/-line), whether or not the dataset's own data
   * layer is on. maxShare null turns the view off; types limits it to some important datasets.
   */
  setGapView(maxShare: number | null, types: Set<string> | null) {
    this.gapView = { maxShare, types };
    for (const id of this.gapLayers.keys()) this.applyGapView(id);
  }

  private applyGapView(datasetId: string) {
    const { maxShare, types } = this.gapView;
    const on = maxShare !== null && (types === null || types.has(datasetId));
    // Expression syntax throughout: a bare ["==", 1, 0] is parsed as a legacy filter and throws
    // "filter[1]: string expected, number found", leaving the layer unfiltered.
    const filter: FilterSpecification = on ? gapExpr(maxShare!) : ["==", ["literal", 1], 0];
    for (const l of this.gapLayers.get(datasetId) ?? []) {
      if (!this.map.getLayer(l)) continue;
      this.map.setFilter(l, filter);
      this.map.setLayoutProperty(l, "visibility", on ? "visible" : "none");
    }
  }

  private gapView: { maxShare: number | null; types: Set<string> | null } = { maxShare: null, types: null };
  private gapLayers = new Map<string, string[]>();

  setHighlight(hl: Highlight) {
    const m = this.map;
    const none: FilterSpecification = ["==", ["literal", 1], 0];
    const set = (ids: string[], filter: FilterSpecification) =>
      ids.forEach((id) => m.getLayer(id) && m.setFilter(id, filter));
    set(
      ["hl-land-fill", "hl-land-line"],
      hl.countryIso3.length ? ["in", ["get", "iso3"], ["literal", hl.countryIso3]] : none,
    );
    const countryIds = hl.countryIso3.map((i) => `country:${i}`);
    const eezFilter: FilterSpecification | null =
      countryIds.length || hl.eezIds.length
        ? [
            "any",
            ["in", ["get", "country_id"], ["literal", countryIds]],
            ["in", ["get", "place_id"], ["literal", hl.eezIds]],
          ]
        : null;
    set(["hl-eez-fill", "hl-eez-line"], eezFilter ?? none);
    const unitFilter: FilterSpecification | null =
      hl.unitIds.length || hl.seaNames.length
        ? [
            "any",
            ["in", ["get", "unit_id"], ["literal", hl.unitIds]],
            ["in", ["get", "iho_sea"], ["literal", hl.seaNames]],
          ]
        : null;
    set(["hl-units-fill", "hl-units-line"], unitFilter ?? none);
    // The selected country already gets a name badge (showLabel); drop its map label so the name shows once.
    for (const r of [1, 2, 3, 4]) {
      const id = `country-labels-${r}`;
      if (!m.getLayer(id)) continue;
      const byRank: FilterSpecification = ["==", ["get", "rank"], r];
      m.setFilter(
        id,
        hl.countryIso3.length
          ? ["all", byRank, ["!", ["in", ["coalesce", ["get", "iso3"], ""], ["literal", hl.countryIso3]]]]
          : byRank,
      );
    }
  }

  fitTo(b: BBox | null, rightPadding = 0) {
    if (!b) return;
    const [w, s, e, n] = unwrap(b);
    // More than half the globe cannot be framed on a sphere; fitBounds then zooms in oddly.
    // A polar cap (e.g. the Arctic, all longitudes) is looked at from above its pole instead of
    // falling back to the world view, where it hardly shows (eval 2026-12-06: "nothing changed").
    if (e - w > 180) {
      if (s >= 45 || n <= -45) return this.showPole(s >= 45 ? 1 : -1);
      return this.showWorld();
    }
    const pad = Math.min(60, this.map.getContainer().clientWidth / 10);
    const right = Math.min(rightPadding + pad, this.map.getContainer().clientWidth * 0.45);
    this.map.fitBounds(
      [
        [w, Math.max(s, -85)],
        [e, Math.min(n, 85)],
      ],
      {
        padding: { top: pad, bottom: pad, left: pad, right },
        maxZoom: 7,
        duration: easeMs(),
      },
    );
  }

  showLabel(text: string | null, b: BBox | null, labelPoint?: [number, number] | null) {
    this.marker?.remove();
    this.marker = null;
    if (!text || (!b && !labelPoint)) return;
    let lng: number, lat: number;
    if (labelPoint) {
      [lng, lat] = labelPoint;
    } else {
      const [w, s, e, n] = unwrap(b!);
      lng = (w + e) / 2;
      if (lng > 180) lng -= 360;
      lat = (s + n) / 2;
    }
    const el = document.createElement("div");
    el.className = "map-label";
    el.textContent = text;
    el.setAttribute("aria-hidden", "true");
    this.marker = new maplibregl.Marker({ element: el }).setLngLat([lng, lat]).addTo(this.map);
  }

  async addUpload(id: string, fc: GeoJSON.FeatureCollection) {
    await this.ready;
    const m = this.map;
    const sourceId = `src-${id}`;
    const existing = m.getSource(sourceId) as GeoJSONSource | undefined;
    if (existing) existing.setData(fc);
    else m.addSource(sourceId, { type: "geojson", data: fc });
    const before = ["hl-units-fill", "hl-eez-fill", "hl-land-fill"].find((l) => m.getLayer(l));
    const layers: LayerSpecification[] = [
      {
        id: `${id}-fill`,
        type: "fill",
        source: sourceId,
        filter: ["in", ["geometry-type"], ["literal", ["Polygon", "MultiPolygon"]]],
        paint: { "fill-color": COLORS.upload, "fill-opacity": 0.4 },
      },
      {
        id: `${id}-line`,
        type: "line",
        source: sourceId,
        filter: ["!=", ["geometry-type"], "Point"],
        paint: { "line-color": COLORS.upload, "line-width": 2 },
      },
      {
        id: `${id}-point`,
        type: "circle",
        source: sourceId,
        filter: ["==", ["geometry-type"], "Point"],
        paint: {
          "circle-color": COLORS.upload,
          "circle-radius": 6,
          "circle-stroke-color": baseColors().labelHalo,
          "circle-stroke-width": 1.5,
        },
      },
    ];
    for (const l of layers)
      if (!m.getLayer(l.id)) m.addLayer({ ...l, metadata: { dataset: id } } as LayerSpecification, before);
    this.uploads.set(
      id,
      layers.map((l) => l.id),
    );
    this.uploadData.set(id, fc);
  }

  /** Take an upload off the map (its layers and source). */
  removeUpload(id: string) {
    for (const l of this.uploads.get(id) ?? []) if (this.map.getLayer(l)) this.map.removeLayer(l);
    if (this.map.getSource(`src-${id}`)) this.map.removeSource(`src-${id}`);
    this.uploads.delete(id);
    this.uploadData.delete(id);
  }

  // ---------------------------------------------------------------- "overlap only" with uploads

  private uploadData = new Map<string, GeoJSON.FeatureCollection>();
  private uploadOverlap: { groups: string[][]; uploads: string[] } | null = null;
  private uploadWorker: Worker | null = null;
  private uploadSeq = 0;
  private uploadTimer: ReturnType<typeof setTimeout> | null = null;

  /**
   * "Overlap only" with uploads on: the uploads count as one more group, so only the part of
   * them inside every visible data group is filled (computed in the overlap worker from the
   * data tiles in view, recomputed as the map moves); the rest keeps its outline. groups are the
   * mode's data groups (layer-panel layerModeGroups); null turns it off.
   */
  setUploadOverlap(groups: string[][] | null, uploads: string[]) {
    this.uploadOverlap = groups && uploads.length ? { groups, uploads } : null;
    for (const id of this.uploads.keys())
      if (this.map.getLayer(`${id}-fill`))
        this.map.setPaintProperty(`${id}-fill`, "fill-opacity", this.uploadOverlap ? 0 : 0.4);
    if (this.uploadOverlap && !this.map.getSource("src-upload-overlap")) {
      this.map.addSource("src-upload-overlap", { type: "geojson", data: EMPTY_FC });
      for (const l of [
        { id: "ulm-fill", type: "fill", paint: { "fill-color": LAYER_OVERLAP_COLORS.fill, "fill-opacity": 0.6 } },
        { id: "ulm-line", type: "line", paint: { "line-color": LAYER_OVERLAP_COLORS.line, "line-width": 1.5 } },
      ])
        this.map.addLayer({ ...l, source: "src-upload-overlap", metadata: { role: "overlap" } } as LayerSpecification);
      const kick = () => this.scheduleUploadOverlap();
      this.map.on("moveend", kick);
      this.map.on("sourcedata", (e) => {
        if (e.sourceId?.startsWith("src-") && !e.sourceId.includes("overlap") && e.tile) kick();
      });
    }
    this.updateProbes(this.overlapSource === "client" ? this.overlapNeeds().all : []);
    if (!this.uploadOverlap) (this.map.getSource("src-upload-overlap") as GeoJSONSource | undefined)?.setData(EMPTY_FC);
    else this.scheduleUploadOverlap();
  }

  private scheduleUploadOverlap() {
    if (!this.uploadOverlap) return;
    if (this.uploadTimer) clearTimeout(this.uploadTimer);
    this.uploadTimer = setTimeout(() => {
      this.uploadTimer = null;
      this.runUploadOverlap();
    }, 250);
  }

  private runUploadOverlap() {
    const o = this.uploadOverlap;
    const out = this.map.getSource("src-upload-overlap") as GeoJSONSource | undefined;
    if (!o || !out) return;
    const ds = [...new Set(o.groups.flat())].filter((d) => this.datasetSrc.has(d));
    // Wait for the tiles in view: try again shortly (a sourcedata event may not come once the
    // last tile is in; the retry stops when the mode is turned off).
    if (!ds.every((d) => this.map.isSourceLoaded(this.datasetSrc.get(d)!.sourceId)))
      return this.scheduleUploadOverlap();
    const { geoms, vertices } = this.polygonsInView(ds);
    const mine: Geom[] = [];
    for (const id of o.uploads) for (const f of this.uploadData.get(id)?.features ?? []) addPolygon(mine, f.geometry);
    geoms[UPLOADS_GROUP] = mine;
    // shortcut: past the vertex cap the uploads keep only their outline; a "zoom in" note in the
    // legend (like the client overlap's) would say why.
    if (vertices > OVERLAP_MAX_VERTICES) return out.setData(EMPTY_FC);
    const groups = [...o.groups.map((g) => g.filter((d) => this.datasetSrc.has(d))), [UPLOADS_GROUP]];
    this.uploadWorker ??= new Worker(new URL("./overlap-worker.ts", import.meta.url), { type: "module" });
    const id = ++this.uploadSeq;
    this.uploadWorker.onmessage = (e: MessageEvent<OverlapResult>) => {
      if (e.data.id !== this.uploadSeq) return;
      out.setData({ type: "FeatureCollection", features: e.data.features });
    };
    this.uploadWorker.postMessage({ id, geoms, types: null, groups } satisfies OverlapRequest);
  }

  /**
   * The colour palette changed (Display menu): repaint the data layers, gap layers, uploads and
   * highlights from the current COLORS (layers.ts). Filters and visibility stay as they are.
   */
  applyPalette() {
    const m = this.map;
    const paint = (specs: LayerSpecification[]) => {
      for (const l of specs) {
        if (!m.getLayer(l.id) || !("paint" in l) || !l.paint) continue;
        for (const [prop, value] of Object.entries(l.paint))
          if (prop === "fill-color" || prop === "line-color") m.setPaintProperty(l.id, prop, value as never);
      }
    };
    for (const [id, ds] of this.datasetDefs) {
      const s = this.datasetSrc.get(id)!;
      paint(styleFor(ds).layers(s.sourceId, s.sourceLayer));
      if (this.gapLayers.has(id)) paint(gapLayers(id, s.sourceId, s.sourceLayer));
    }
    for (const ids of this.uploads.values())
      for (const id of ids) {
        if (!m.getLayer(id)) continue;
        const prop = id.endsWith("-fill") ? "fill-color" : id.endsWith("-line") ? "line-color" : "circle-color";
        m.setPaintProperty(id, prop, COLORS.upload);
      }
    for (const id of ["hl-units-fill", "hl-eez-fill", "hl-site-fill"])
      if (m.getLayer(id)) m.setPaintProperty(id, "fill-color", COLORS.highlight);
  }

  /** Data features (protected areas, important areas, uploads) under a point, top first. */
  dataFeaturesAt(point: maplibregl.PointLike): FeatureHit[] {
    const layerIds = [
      ...[...this.datasetLayers].filter(([id]) => !this.fieldDatasets.has(id)).map(([, ids]) => ids),
      ...this.gapLayers.values(),
      ...this.wellLayers.values(),
      ...this.uploads.values(),
    ]
      .flat()
      .filter(
        (id) =>
          !id.endsWith("-line") && this.map.getLayer(id) && this.map.getLayoutProperty(id, "visibility") !== "none",
      );
    if (!layerIds.length) return [];
    const seen = new Set<string>();
    const hits: FeatureHit[] = [];
    for (const f of this.map.queryRenderedFeatures(point, { layers: layerIds }) as MapGeoJSONFeature[]) {
      const dataset = (f.layer.metadata as { dataset?: string } | undefined)?.dataset ?? "";
      const key = `${dataset}:${f.properties?.feature_id ?? f.properties?.name ?? JSON.stringify(f.properties)}`;
      if (seen.has(key)) continue;
      seen.add(key);
      hits.push({ dataset, properties: f.properties ?? {} });
    }
    return hits;
  }

  /** All visible site/important-area features currently in the viewport, deduped. */
  sitesInView(cap = 50): FeatureHit[] {
    const layerIds = [
      ...[...this.datasetLayers].filter(([id]) => !this.fieldDatasets.has(id)).map(([, ids]) => ids),
      ...this.gapLayers.values(),
      ...this.wellLayers.values(),
      ...this.uploads.values(),
    ]
      .flat()
      .filter(
        (id) =>
          id.endsWith("-fill") && this.map.getLayer(id) && this.map.getLayoutProperty(id, "visibility") !== "none",
      );
    if (!layerIds.length) return [];
    const seen = new Set<string>();
    const hits: FeatureHit[] = [];
    for (const f of this.map.queryRenderedFeatures({ layers: layerIds }) as MapGeoJSONFeature[]) {
      const dataset = (f.layer.metadata as { dataset?: string } | undefined)?.dataset ?? "";
      const key = `${dataset}:${f.properties?.feature_id ?? f.properties?.name ?? ""}`;
      if (seen.has(key)) continue;
      seen.add(key);
      hits.push({ dataset, properties: f.properties ?? {} });
      if (hits.length >= cap) break;
    }
    return hits;
  }

  baseFeatureAt(point: maplibregl.PointLike): {
    eez?: Record<string, unknown>;
    land?: Record<string, unknown>;
    unit?: Record<string, unknown>;
  } {
    const pick = (layer: string) =>
      this.map.getLayer(layer)
        ? (this.map.queryRenderedFeatures(point, { layers: [layer] })[0]?.properties ?? undefined)
        : undefined;
    return { land: pick("land-fill"), eez: pick("eez-fill"), unit: pick("units-hit") };
  }
}

/** The uploads' key in an overlap worker request (never a dataset id). */
const UPLOADS_GROUP = "__uploads";
const EMPTY_FC: GeoJSON.FeatureCollection = { type: "FeatureCollection", features: [] };
/** Client overlap: above this many polygon vertices in view, ask to zoom in instead of computing. */
const OVERLAP_MAX_VERTICES = 400_000;
const ringCount = (rings: number[][][]) => rings.reduce((n, r) => n + r.length, 0);
/** Push a (Multi)Polygon's coordinates onto list; returns its vertex count (0 for other types). */
function addPolygon(list: Geom[], g: GeoJSON.Geometry | null): number {
  if (g?.type === "Polygon") {
    list.push(g.coordinates as Geom);
    return ringCount(g.coordinates);
  }
  if (g?.type === "MultiPolygon") {
    list.push(g.coordinates as Geom);
    return g.coordinates.reduce((n, p) => n + ringCount(p), 0);
  }
  return 0;
}

function srcLayer(s: ResolvedSource) {
  return s.sourceLayer ? { "source-layer": s.sourceLayer } : {};
}
const srcLayerOf = (sourceLayer?: string) => (sourceLayer ? { "source-layer": sourceLayer } : {});

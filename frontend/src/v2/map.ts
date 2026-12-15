// The v2 map: the v1 MapView (base map, v1 dataset tiles, highlight, overlap) plus the v2 tile
// layers, country shades on the EEZ tiles, per-layer opacity and drawing order.
import type { ExpressionSpecification, FilterSpecification, LayerSpecification, MapGeoJSONFeature } from "maplibre-gl";
import { getDatasets as getV1Datasets } from "../api";
import { GAP_MAX_SHARE, styleFor } from "../layers";
import { MapView, resolveSource } from "../mapview";
import type { Dataset } from "../types";
import { getChoropleth, type ChoroplethResponse } from "./api";
import { byLayerId, LAYERS, V2_COLORS, type LayerDef } from "./catalog";

export type Availability = "loading" | "on-map" | "no-tiles";

const OPACITY_PROPS = ["fill-opacity", "line-opacity", "circle-opacity", "circle-stroke-opacity"] as const;
/** Important wildlife areas: context under the gaps (their fill is multiplied by this). */
const WILDLIFE_AREA_IDS = new Set(["ebsa", "imma", "kba", "isra"]);
const GAPS_CONTEXT_FILL = 0.35;
/** Layers drawn in their v2 catalogue colour instead of the shared map's generic one. */
const V2_OWN_COLOUR = new Set(["isra"]);

let tileListP: Promise<Set<string> | null> | null = null;
/** Tilesets the release lists in /api/tiles.json, or null when it does not list them. */
function tileList(): Promise<Set<string> | null> {
  tileListP ??= fetch("/api/tiles.json")
    .then((r) => (r.ok ? (r.json() as Promise<{ layers?: string[] }>) : {}))
    .then((j: { layers?: string[] }) => (Array.isArray(j.layers) ? new Set(j.layers) : null))
    .catch(() => null);
  return tileListP;
}

export class V2Map {
  mv: MapView;
  /** Whether each catalogue layer can be drawn. */
  availability = new Map<string, Availability>();
  v1Datasets = new Map<string, Dataset>();
  /** MapLibre layer ids per catalogue layer. */
  private mlLayers = new Map<string, string[]>();
  /** Shared resolveSource promises per tileset name (e.g. isa-nodules/sulfides/crusts share "isa"). */
  private resolvedSources = new Map<string, ReturnType<typeof resolveSource>>();
  /** Base opacity of each MapLibre layer's paint props, before the user's slider. */
  private baseOpacity = new Map<string, Partial<Record<(typeof OPACITY_PROPS)[number], number>>>();
  private shade: { id: string; data: ChoroplethResponse } | null = null;
  shadeError: string | null = null;
  onChange: (() => void) | null = null;
  ready: Promise<void>;

  constructor(container: HTMLElement) {
    this.mv = new MapView(container, [-28, 15]);
    for (const l of LAYERS) this.availability.set(l.id, "loading");
    this.ready = this.init();
  }

  private async init() {
    await this.mv.addBase();
    const datasets = await getV1Datasets().catch(() => [] as Dataset[]);
    for (const d of datasets) this.v1Datasets.set(d.dataset_id, d);
    const jobs: Promise<unknown>[] = [];
    for (const l of LAYERS) jobs.push(this.addLayer(l).catch(() => this.availability.set(l.id, "no-tiles")));
    await Promise.all(jobs);
    await this.mv.addOverlap().catch(() => false);
    this.onChange?.();
  }

  private async addLayer(l: LayerDef) {
    const s = l.source;
    if (s.type === "dataset") {
      const ds = this.v1Datasets.get(s.dataset);
      const ok = !!ds && ds.status === "available" && (await this.mv.addDataset(ds, false));
      this.availability.set(l.id, ok ? "on-map" : "no-tiles");
      if (ok)
        this.mlLayers.set(
          l.id,
          this.layersWhere((m) => m.dataset === s.dataset && !m.role),
        );
    } else if (s.type === "gaps") {
      // Gap layers exist once the important datasets are added; collected on first use.
      this.availability.set(l.id, "on-map");
    } else if (s.type === "regions") {
      this.availability.set(l.id, "on-map");
    } else if (s.type === "shade") {
      this.availability.set(l.id, this.mv.map.getSource("eez") ? "on-map" : "no-tiles");
    } else if (s.type === "tiles") {
      await this.mv.ready;
      // A release that lists its tilesets and lacks this one: no probing (a dev server would
      // answer the /mock-geo fallback with its HTML page).
      const listed = await tileList();
      let srcP = this.resolvedSources.get(s.tiles);
      if (!srcP) {
        srcP = listed && !listed.has(s.tiles) ? Promise.resolve(null) : resolveSource(s.tiles);
        this.resolvedSources.set(s.tiles, srcP);
      }
      const src = await srcP;
      if (!src) {
        this.availability.set(l.id, "no-tiles");
        return;
      }
      const sourceId = `v2src-${s.tiles}`;
      if (!this.mv.map.getSource(sourceId)) this.mv.map.addSource(sourceId, src.spec);
      const specs = tileLayers(l, sourceId, src.sourceLayer);
      const before = this.firstOverlay();
      for (const spec of specs)
        this.mv.map.addLayer(
          {
            ...spec,
            layout: { ...(spec.layout ?? {}), visibility: "none" },
            metadata: { v2layer: l.id },
          } as LayerSpecification,
          before,
        );
      this.mlLayers.set(
        l.id,
        specs.map((x) => x.id),
      );
      this.availability.set(l.id, "on-map");
    }
  }

  private layersWhere(pred: (meta: { dataset?: string; role?: string; v2layer?: string }) => boolean): string[] {
    return (this.mv.map.getStyle().layers ?? [])
      .filter((x) => pred(((x as { metadata?: unknown }).metadata ?? {}) as { dataset?: string; role?: string }))
      .map((x) => x.id);
  }

  private firstOverlay(): string | undefined {
    return ["lm-fill", "ov-fill", "hl-units-fill", "hl-eez-fill", "hl-land-fill"].find((id) =>
      this.mv.map.getLayer(id),
    );
  }

  private idsOf(id: string): string[] {
    const l = byLayerId.get(id);
    if (l?.source.type === "gaps") return this.layersWhere((m) => m.role === "gap");
    if (l?.source.type === "regions")
      return ["wr-ocean-line", "wr-continent-line", "wr-label"].filter((x) => this.mv.map.getLayer(x));
    if (l?.source.type === "shade") return ["shade-fill", "shade-line"].filter((x) => this.mv.map.getLayer(x));
    return this.mlLayers.get(id) ?? [];
  }

  /** Colour of a layer's swatch (v1 datasets use their real style colour). */
  swatch(id: string): string {
    const l = byLayerId.get(id);
    if (l && V2_OWN_COLOUR.has(l.id)) return l.color();
    if (l?.source.type === "dataset") {
      const ds = this.v1Datasets.get(l.source.dataset);
      if (ds && l.id !== "gfw") return styleFor(ds).legend[0]?.color ?? l.color();
    }
    return l?.color() ?? "#888";
  }

  /**
   * Show exactly these layers (top of the stack first), in that order, with these opacities.
   * overlapOnly dims the layers and draws where the core polygon layers overlap.
   */
  async apply(order: string[], opacity: Record<string, number>, overlapOnly: boolean) {
    await this.ready;
    const m = this.mv.map;
    const on = new Set(order);
    // Gap view (fixed rule, under 0.1% protected) and world regions are MapView features.
    this.mv.setGapView(on.has("gaps") ? GAP_MAX_SHARE : null, null);
    this.mv.setRegionsVisible(on.has("world-regions"));
    const shadeId = order.find((id) => byLayerId.get(id)?.source.type === "shade") ?? null;
    await this.setShade(shadeId);
    for (const l of LAYERS) {
      const ids = this.idsOf(l.id);
      if (l.source.type === "dataset") this.mv.setDatasetVisible(l.source.dataset, on.has(l.id));
      else if (l.source.type === "tiles")
        for (const x of ids) if (m.getLayer(x)) m.setLayoutProperty(x, "visibility", on.has(l.id) ? "visible" : "none");
    }
    // All shade layers share one pair of MapLibre layers: visible when any shade is on.
    for (const x of ["shade-fill", "shade-line"])
      if (m.getLayer(x)) m.setLayoutProperty(x, "visibility", shadeId && this.shade ? "visible" : "none");
    // Drawing order: bottom of the stack first, each moved just under the overlays.
    const before = this.firstOverlay();
    for (const id of order.toReversed())
      for (const x of this.idsOf(id)) if (m.getLayer(x) && x !== before) m.moveLayer(x, before);
    // Opacity, dimmed in "overlaps only". With the gaps on, the important-area layers are
    // context: their fills fade to a tint and their outlines stay, so the orange gaps lead
    // (UX review 2026-12-14: "muted outlines for wildlife areas").
    const groups = overlapOnly ? this.overlapGroups(order) : null;
    const gapsLead = on.has("gaps") && !groups;
    for (const id of order) {
      const f = (opacity[id] ?? byLayerId.get(id)?.opacity ?? 80) / 100;
      const dim = groups && groups.flat().length && byLayerId.get(id)?.source.type !== "shade" ? 0.25 : 1;
      const fill = gapsLead && WILDLIFE_AREA_IDS.has(id) ? GAPS_CONTEXT_FILL : 1;
      for (const x of this.idsOf(id)) this.setOpacity(x, f * dim, f * dim * fill);
    }
    this.recolorOwn();
    this.mv.setLayerOverlap(groups && groups.length >= 2 ? groups : null);
  }

  /** v2 colours for datasets the shared map styles with a generic colour (ISRA). Run after
   *  every apply, so a palette switch (which restyles the shared layers) is followed too. */
  private recolorOwn() {
    const m = this.mv.map;
    for (const id of V2_OWN_COLOUR) {
      const c = byLayerId.get(id)?.color();
      if (!c) continue;
      for (const x of this.idsOf(id)) {
        const layer = m.getLayer(x);
        if (layer?.type === "fill") m.setPaintProperty(x, "fill-color", c);
        else if (layer?.type === "line") m.setPaintProperty(x, "line-color", c);
      }
    }
  }

  /** Core polygon datasets that can be overlapped (the overlap tiles carry v1 datasets only). */
  overlapGroups(order: string[]): string[][] {
    return order
      .map((id) => byLayerId.get(id))
      .filter((l): l is LayerDef => !!l && l.source.type === "dataset" && l.id !== "gfw")
      .filter((l) => this.availability.get(l.id) === "on-map")
      .map((l) => [(l.source as { dataset: string }).dataset]);
  }

  private setOpacity(layerId: string, f: number, fillF = f) {
    const m = this.mv.map;
    const layer = m.getLayer(layerId);
    if (!layer) return;
    let base = this.baseOpacity.get(layerId);
    if (!base) {
      base = {};
      for (const p of OPACITY_PROPS) {
        if (!p.startsWith(layer.type)) continue;
        const v = m.getPaintProperty(layerId, p);
        base[p] = typeof v === "number" ? v : v === undefined ? 1 : NaN;
      }
      this.baseOpacity.set(layerId, base);
    }
    for (const [p, b] of Object.entries(base)) {
      if (Number.isNaN(b)) continue;
      if (layer.type === "symbol") continue;
      const k = p === "fill-opacity" ? fillF : f;
      m.setPaintProperty(layerId, p as never, Math.max(0, Math.min(1, (b as number) * k)) as never);
    }
  }

  /** Country shade on the EEZ tiles from GET /api/v2/choropleth; null turns it off. */
  private async setShade(id: string | null) {
    const m = this.mv.map;
    if (!id) {
      for (const x of ["shade-fill", "shade-line"]) if (m.getLayer(x)) m.setLayoutProperty(x, "visibility", "none");
      this.shade = null;
      return;
    }
    const l = byLayerId.get(id)!;
    if (this.shade?.id === id) return;
    if (!m.getSource("eez")) return;
    let data: ChoroplethResponse;
    try {
      data = await getChoropleth((l.source as { metric: string }).metric);
      this.shadeError = null;
    } catch (e) {
      this.shadeError = (e as Error).message;
      this.onChange?.();
      return;
    }
    this.shade = { id, data };
    const ramp = data.direction === "higher_is_better" ? V2_COLORS.shadeBetter : V2_COLORS.shade;
    const classes: Record<string, number> = {};
    for (const [k, v] of Object.entries(data.values ?? {})) classes[k] = typeof v?.class === "number" ? v.class : -1;
    const cls: ExpressionSpecification = [
      "coalesce",
      ["get", ["to-string", ["get", "place_id"]], ["literal", classes]],
      ["get", ["to-string", ["get", "country_id"]], ["literal", classes]],
      -2,
    ];
    const color: ExpressionSpecification = [
      "match",
      cls,
      0,
      ramp[0],
      1,
      ramp[1],
      2,
      ramp[2],
      3,
      ramp[3],
      4,
      ramp[4],
      V2_COLORS.shadeMissing,
    ];
    const visible: FilterSpecification = [">=", cls, -1];
    const sl = (m.getLayer("eez-fill") as { sourceLayer?: string } | undefined)?.sourceLayer;
    const src = { source: "eez", ...(sl ? { "source-layer": sl } : {}) };
    if (!m.getLayer("shade-fill")) {
      const before = this.firstOverlay();
      m.addLayer(
        {
          id: "shade-fill",
          type: "fill",
          ...src,
          paint: { "fill-color": color, "fill-opacity": 0.75 },
        } as LayerSpecification,
        before,
      );
      m.addLayer(
        {
          id: "shade-line",
          type: "line",
          ...src,
          paint: { "line-color": "#ffffff", "line-width": 0.4, "line-opacity": 0.5 },
        } as LayerSpecification,
        before,
      );
    } else m.setPaintProperty("shade-fill", "fill-color", color);
    m.setFilter("shade-fill", visible);
    m.setFilter("shade-line", visible);
    this.baseOpacity.delete("shade-fill");
    this.onChange?.();
  }

  /** The current shade's legend: label, unit, breaks, direction. */
  shadeLegend(): { id: string; data: ChoroplethResponse } | null {
    return this.shade;
  }

  /** The topmost clickable v2 feature under a point (seamount, vent, claim...), for the popup.
   *  Gridded density fields (shipping) are excluded, matching v1 gfw, so clicks pick features/places underneath. */
  v2FeatureAt(point: [number, number]): { layer: LayerDef; props: Record<string, unknown> } | null {
    const ids = [...this.mlLayers.entries()]
      .filter(([id]) => {
        const l = byLayerId.get(id);
        return l?.source.type === "tiles" && l.shape !== "grid";
      })
      .flatMap(([, x]) => x)
      .filter((x) => this.mv.map.getLayer(x) && this.mv.map.getLayoutProperty(x, "visibility") !== "none");
    if (!ids.length) return null;
    const f = this.mv.map.queryRenderedFeatures(point, { layers: ids })[0] as MapGeoJSONFeature | undefined;
    if (!f) return null;
    const lid = (f.layer.metadata as { v2layer?: string } | undefined)?.v2layer;
    const layer = lid ? byLayerId.get(lid) : undefined;
    return layer ? { layer, props: f.properties ?? {} } : null;
  }

  /** Shade value of the EEZ under a point, for the popup. */
  shadeAt(placeId: string | undefined, countryId: string | undefined) {
    if (!this.shade) return null;
    const v = (placeId && this.shade.data.values[placeId]) || (countryId && this.shade.data.values[countryId]);
    return v ? { ...v, label: this.shade.data.label ?? this.shade.data.metric_id, unit: this.shade.data.unit } : null;
  }
}

/** MapLibre layers for a v2 tile layer. Polygon tilesets also carry low-zoom point markers. */
function tileLayers(l: LayerDef, source: string, sourceLayer?: string): LayerSpecification[] {
  const s = l.source as { tiles: string; filter?: { prop: string; value: string } };
  const base = { source, ...(sourceLayer ? { "source-layer": sourceLayer } : {}) };
  const only: ExpressionSpecification | null = s.filter ? ["==", ["get", s.filter.prop], s.filter.value] : null;
  const and = (f: ExpressionSpecification): FilterSpecification => (only ? ["all", only, f] : f) as FilterSpecification;
  const polys: ExpressionSpecification = ["in", ["geometry-type"], ["literal", ["Polygon", "MultiPolygon"]]];
  const points: ExpressionSpecification = ["in", ["geometry-type"], ["literal", ["Point", "MultiPoint"]]];
  const color = l.color();
  const id = `v2-${l.id}`;
  const lw: ExpressionSpecification = ["interpolate", ["linear"], ["zoom"], 1, 0.5, 6, 1.2, 10, 2];
  const marker = (radius: number, stroke = "#ffffff"): LayerSpecification =>
    ({
      id: `${id}-point`,
      type: "circle",
      ...base,
      filter: and(points),
      paint: {
        "circle-color": color,
        "circle-radius": ["interpolate", ["linear"], ["zoom"], 1, radius * 0.6, 6, radius, 10, radius * 1.4],
        "circle-stroke-color": stroke,
        "circle-stroke-width": 1,
        "circle-opacity": 1,
        "circle-stroke-opacity": 0.9,
      },
    }) as LayerSpecification;
  if (l.id === "shipping") {
    const ramp = V2_COLORS.shipping;
    return [
      {
        id: `${id}-fill`,
        type: "fill",
        ...base,
        paint: {
          "fill-color": [
            "match",
            ["to-number", ["get", "lv"], 0],
            1,
            ramp[1],
            2,
            ramp[2],
            3,
            ramp[3],
            4,
            ramp[4],
            ramp[0],
          ],
          "fill-opacity": 0.75,
          "fill-antialias": false,
        },
      } as LayerSpecification,
    ];
  }
  if (l.shape === "point")
    return [marker(l.id === "vents" ? 5 : 3.5, l.id === "vents" ? V2_COLORS.ventsLine : "#ffffff")];
  if (l.shape === "outline")
    return [
      {
        id: `${id}-fill`,
        type: "fill",
        ...base,
        filter: and(polys),
        paint: { "fill-color": color, "fill-opacity": 0.08 },
      } as LayerSpecification,
      {
        id: `${id}-line`,
        type: "line",
        ...base,
        filter: and(polys),
        paint: { "line-color": color, "line-width": lw, "line-dasharray": [3, 2], "line-opacity": 1 },
      } as LayerSpecification,
      marker(3),
    ];
  return [
    {
      id: `${id}-fill`,
      type: "fill",
      ...base,
      filter: and(polys),
      paint: { "fill-color": color, "fill-opacity": l.shape === "hatch" ? 0.4 : 0.5 },
    } as LayerSpecification,
    {
      id: `${id}-line`,
      type: "line",
      ...base,
      filter: and(polys),
      paint: { "line-color": color, "line-width": lw, "line-opacity": 1 },
    } as LayerSpecification,
    marker(3),
  ];
}

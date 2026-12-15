// Draw an area on the map. A small maplibre-native polygon tool, no dependency:
// click to add vertices (or Space for the map centre, so it works from the keyboard with the
// arrow keys panning), double-click or Enter to finish, Esc to cancel, Backspace undoes a point.
// The caller's banner has Finish and Cancel buttons too; starting again while drawing does nothing.
// The finished polygon is handed to the caller, which runs it through the GeoJSON upload path.
import type { GeoJSONSource, LayerSpecification, Map as MlMap, MapMouseEvent } from "maplibre-gl";

const SRC = "draw-src";

export interface DrawHooks {
  /** Called with the finished polygon (a FeatureCollection with one Polygon feature). */
  onFinish: (fc: GeoJSON.FeatureCollection) => void | Promise<void>;
  /** Short status for the user (also read by screen readers). null hides it. */
  onStatus: (text: string | null) => void;
  /** Drawing started (true) or ended (false): the caller shows its Finish/Cancel buttons. */
  onActive: (active: boolean) => void;
  color: string;
  lineColor: string;
}

const HINT =
  "Click the map to add points. Double-click or press Enter to finish, Esc to cancel (Space adds the map centre, Backspace undoes a point).";

export class AreaDrawer {
  active = false;
  private pts: [number, number][] = [];
  private hover: [number, number] | null = null;

  constructor(
    private map: MlMap,
    private hooks: DrawHooks,
  ) {
    this.onClick = this.onClick.bind(this);
    this.onDbl = this.onDbl.bind(this);
    this.onMove = this.onMove.bind(this);
    this.onKey = this.onKey.bind(this);
  }

  start() {
    if (this.active) return;
    this.active = true;
    this.pts = [];
    this.hover = null;
    this.ensureLayers();
    this.map.doubleClickZoom.disable();
    this.map.getCanvas().style.cursor = "crosshair";
    this.map.on("click", this.onClick);
    this.map.on("dblclick", this.onDbl);
    this.map.on("mousemove", this.onMove);
    document.addEventListener("keydown", this.onKey, true);
    this.hooks.onActive(true);
    this.hooks.onStatus(HINT);
    this.render();
  }

  cancel(status: string | null = "Drawing cancelled.") {
    if (!this.active) return;
    this.stop();
    this.hooks.onStatus(status);
  }

  async finish() {
    if (!this.active) return;
    const ring = this.dedupe(this.pts);
    if (ring.length < 3) {
      this.hooks.onStatus(`An area needs at least 3 points (${ring.length} so far). ${HINT}`);
      return;
    }
    // Keep the drawn polygon visible while onFinish uploads it so there is no blank transition frame.
    this.stop(true);
    const fc: GeoJSON.FeatureCollection = {
      type: "FeatureCollection",
      features: [
        {
          type: "Feature",
          properties: { name: "Drawn area" },
          geometry: { type: "Polygon", coordinates: [[...ring, ring[0]]] },
        },
      ],
    };
    try {
      await this.hooks.onFinish(fc);
    } finally {
      this.pts = [];
      this.hover = null;
      this.render();
    }
  }

  private stop(keepPreview = false) {
    this.active = false;
    this.map.off("click", this.onClick);
    this.map.off("dblclick", this.onDbl);
    this.map.off("mousemove", this.onMove);
    document.removeEventListener("keydown", this.onKey, true);
    this.map.doubleClickZoom.enable();
    this.map.getCanvas().style.cursor = "";
    this.hover = null;
    if (!keepPreview) this.pts = [];
    this.render();
    this.hooks.onActive(false);
  }

  /** Points closer than 3 px to the previous one (the two clicks of a double-click) count once. */
  private dedupe(pts: [number, number][]): [number, number][] {
    const out: [number, number][] = [];
    for (const p of pts) {
      const last = out[out.length - 1];
      if (last) {
        const a = this.map.project(last),
          b = this.map.project(p);
        if (Math.hypot(a.x - b.x, a.y - b.y) < 3) continue;
      }
      out.push(p);
    }
    return out;
  }

  private onClick(e: MapMouseEvent) {
    this.pts.push([e.lngLat.lng, e.lngLat.lat]);
    this.progress();
  }

  private onDbl(e: MapMouseEvent) {
    e.preventDefault();
    void this.finish();
  }

  private onMove(e: MapMouseEvent) {
    this.hover = [e.lngLat.lng, e.lngLat.lat];
    this.render();
  }

  private onKey(e: KeyboardEvent) {
    const t = e.target as HTMLElement | null;
    if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.isContentEditable)) return;
    // A focused panel control (button, link, select) keeps its own Enter/Backspace; Esc still cancels.
    const onControl =
      !!t && ["BUTTON", "A", "SELECT", "SUMMARY"].includes(t.tagName) && !this.map.getContainer().contains(t);
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      this.cancel();
    } else if (onControl) return;
    else if (e.key === "Enter") {
      e.preventDefault();
      e.stopPropagation();
      void this.finish();
    } else if (e.key === "Backspace") {
      e.preventDefault();
      this.pts.pop();
      this.progress();
    } else if (e.key === " " && (t === this.map.getCanvas() || this.map.getContainer().contains(t))) {
      e.preventDefault();
      const c = this.map.getCenter();
      this.pts.push([c.lng, c.lat]);
      this.progress();
    }
  }

  private progress() {
    const n = this.dedupe(this.pts).length;
    this.hooks.onStatus(
      `${n} point${n === 1 ? "" : "s"}. ${n >= 3 ? "Double-click, press Enter or Finish to end the area; " : "Add at least 3; "}Esc or Cancel stops.`,
    );
    this.render();
  }

  private ensureLayers() {
    const m = this.map;
    if (!m.getSource(SRC)) m.addSource(SRC, { type: "geojson", data: { type: "FeatureCollection", features: [] } });
    const { color, lineColor } = this.hooks;
    const specs: LayerSpecification[] = [
      {
        id: "draw-fill",
        type: "fill",
        source: SRC,
        filter: ["==", ["geometry-type"], "Polygon"],
        paint: { "fill-color": color, "fill-opacity": 0.25 },
      },
      {
        id: "draw-line",
        type: "line",
        source: SRC,
        filter: ["!=", ["geometry-type"], "Point"],
        paint: { "line-color": lineColor, "line-width": 2, "line-dasharray": [2, 1] },
      },
      {
        id: "draw-points",
        type: "circle",
        source: SRC,
        filter: ["==", ["geometry-type"], "Point"],
        paint: {
          "circle-radius": 4,
          "circle-color": lineColor,
          "circle-stroke-color": "#fff",
          "circle-stroke-width": 1.5,
        },
      },
    ];
    for (const l of specs) if (!m.getLayer(l.id)) m.addLayer(l);
  }

  private render() {
    const src = this.map.getSource(SRC) as GeoJSONSource | undefined;
    if (!src) return;
    const pts = this.pts;
    const line = this.hover && this.active ? [...pts, this.hover] : pts;
    const features: GeoJSON.Feature[] = pts.map((p) => ({
      type: "Feature",
      properties: {},
      geometry: { type: "Point", coordinates: p },
    }));
    if (line.length >= 3)
      features.push({
        type: "Feature",
        properties: {},
        geometry: { type: "Polygon", coordinates: [[...line, line[0]]] },
      });
    else if (line.length === 2)
      features.push({ type: "Feature", properties: {}, geometry: { type: "LineString", coordinates: line } });
    src.setData({ type: "FeatureCollection", features });
  }
}

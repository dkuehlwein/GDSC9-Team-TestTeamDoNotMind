// Draw or upload areas on the map, list them (with the selected place) under "Selected areas"
// in Layer Studio, POST /api/v2/analyze-area, and show a structured 3-column dossier in the
// details drawer.
import { citeAs } from "../cite";
import { tr } from "../i18n";
import { byId, clear } from "../dom";
import { AreaDrawer } from "../draw";
import { COLORS } from "../layers";
import { analyzeArea, getSpeciesForArea, type AreaResponse, type SpeciesResponse } from "./api";
import { V2_COLORS } from "./catalog";
import { openDetails } from "./details";
import { renderWildlifeSection } from "./species";
import { compact, isMissing, km2, ringAreaKm2, share, strictShares } from "./format";
import { confirmedUnresolved, protectionLadder, type StrictResultLike } from "./ladder";
import type { V2Map } from "./map";
import { DRAWN_ID, moveCamera, placeCache, placeDetail, plainKind, selectPlace } from "./places";
import { shortlistButton, siteKey } from "./shortlist";
import { noteRelease, toast, update, view } from "./state";
import { disclosure, download, emptyBox, errorBox, h, loading, statusPill, swatch } from "./ui";

export interface UserArea {
  id: string;
  name: string;
  fc: GeoJSON.FeatureCollection;
  bbox: [number, number, number, number] | null;
  visible: boolean;
  result: AreaResponse | null;
  error: string | null;
  busy: boolean;
  polygonKm2: number | null;
  species?: SpeciesResponse | null;
  speciesBusy?: boolean;
}

export const areaState: {
  areas: UserArea[];
  activeId: string | null;
  fc: GeoJSON.FeatureCollection | null;
  result: AreaResponse | null;
  error: string | null;
  busy: boolean;
  polygonKm2: number | null;
  species?: SpeciesResponse | null;
  speciesBusy?: boolean;
} = { areas: [], activeId: null, fc: null, result: null, error: null, busy: false, polygonKm2: null };

let drawer: AreaDrawer;
let map: V2Map;
let areaSeq = 0;

export function activeArea(): UserArea | null {
  return (
    areaState.areas.find((a) => a.id === areaState.activeId) ?? areaState.areas[areaState.areas.length - 1] ?? null
  );
}

export function isUserAreaId(id: string): boolean {
  return areaState.areas.some((a) => a.id === id);
}

function syncActiveMirror() {
  const cur = activeArea();
  areaState.activeId = cur?.id ?? null;
  areaState.fc = cur?.fc ?? null;
  areaState.result = cur?.result ?? null;
  areaState.error = cur?.error ?? null;
  areaState.busy = cur?.busy ?? false;
  areaState.polygonKm2 = cur?.polygonKm2 ?? null;
  syncClearBtn();
}

/** The selected place (country, EEZ, sea…) other than the whole ocean or a drawn area. */
const selectedPlaceId = () => (view.place && view.place !== DRAWN_ID ? view.place : null);

function syncClearBtn() {
  const b = document.getElementById("draw-clear-btn");
  if (b) b.hidden = areaState.areas.length === 0 && !selectedPlaceId() && !view.site;
}

function selectedPlaceRow(id: string): HTMLElement {
  const p = placeCache.get(id);
  if (!p?.name) {
    void placeDetail(id).then((d) => {
      if (d && view.place === id) renderMyAreas();
    });
  }
  const name = p?.name ?? "Selected place";
  return h(
    "li",
    { class: "stack-row is-on sel-place-row", "data-place-id": id },
    h(
      "div",
      { class: "stack-top" },
      swatch(COLORS.highlight, "poly"),
      h(
        "button",
        {
          type: "button",
          class: "my-area-pick",
          title: `Zoom to ${name}`,
          onclick: () => void moveCamera("view"),
        },
        h("span", { class: "stack-name", title: name }, name),
        h("span", { class: "cell-sub" }, p?.kind ? plainKind(p.kind) : "Selected place"),
      ),
      h(
        "span",
        { class: "stack-btns" },
        h(
          "button",
          {
            type: "button",
            class: "mini-btn",
            title: `Clear ${name} (back to whole ocean)`,
            "aria-label": `Clear ${name}`,
            onclick: () => selectPlace(null, { quiet: true }),
          },
          "×",
        ),
      ),
    ),
  );
}

function fcBBox(fc: GeoJSON.FeatureCollection): [number, number, number, number] | null {
  let w = 180,
    s = 90,
    e = -180,
    n = -90;
  const walk = (c: unknown): void => {
    if (Array.isArray(c) && typeof c[0] === "number" && typeof c[1] === "number") {
      w = Math.min(w, c[0]);
      e = Math.max(e, c[0]);
      s = Math.min(s, c[1]);
      n = Math.max(n, c[1]);
    } else if (Array.isArray(c)) c.forEach(walk);
  };
  for (const f of fc.features) if (f.geometry && "coordinates" in f.geometry) walk(f.geometry.coordinates);
  return w <= e && s <= n ? [w, s, e, n] : null;
}

export function renderMyAreas() {
  const sec = document.getElementById("my-areas-sec");
  const list = document.getElementById("my-areas-list");
  const count = document.getElementById("my-areas-count");
  if (!sec || !list || !count) return;
  const placeId = selectedPlaceId();
  const n = areaState.areas.length + (placeId ? 1 : 0);
  sec.hidden = n === 0;
  count.textContent = String(n);
  syncClearBtn();
  clear(list);
  if (placeId) list.append(selectedPlaceRow(placeId));
  for (const a of [...areaState.areas].reverse()) {
    const isSel = view.place === DRAWN_ID && areaState.activeId === a.id;
    const cb = h("input", {
      type: "checkbox",
      class: "cb",
      checked: a.visible,
      "aria-label": `Show ${a.name} on map`,
    }) as HTMLInputElement;
    cb.addEventListener("change", () => toggleUserAreaVisible(a.id, cb.checked));
    const subText = a.busy
      ? "Analysing…"
      : a.result?.sea_km2 != null
        ? km2(a.result.sea_km2)
        : a.polygonKm2
          ? km2(a.polygonKm2)
          : "GeoJSON area";
    list.append(
      h(
        "li",
        { class: `stack-row ${isSel ? "is-on" : ""}`, "data-area-id": a.id },
        h(
          "div",
          { class: "stack-top" },
          cb,
          swatch(V2_COLORS.drawn, "poly"),
          h(
            "button",
            {
              type: "button",
              class: "my-area-pick",
              onclick: () => selectUserArea(a.id, true),
            },
            h("span", { class: "stack-name", title: a.name }, a.name),
            h("span", { class: "cell-sub" }, subText),
          ),
          h(
            "span",
            { class: "stack-btns" },
            h(
              "button",
              {
                type: "button",
                class: "mini-btn",
                title: `Export ${a.name} as GeoJSON`,
                "aria-label": `Export ${a.name} as GeoJSON`,
                onclick: () => exportDrawnGeoJson(a.id),
              },
              "↓",
            ),
            h(
              "button",
              {
                type: "button",
                class: "mini-btn",
                title: `Remove ${a.name}`,
                "aria-label": `Remove ${a.name}`,
                onclick: () => removeUserArea(a.id),
              },
              "×",
            ),
          ),
        ),
      ),
    );
  }
}

export function selectUserArea(id: string, fit = true) {
  const entry = areaState.areas.find((a) => a.id === id);
  if (!entry) return;
  areaState.activeId = entry.id;
  if (!entry.visible) {
    entry.visible = true;
    map.mv.setDatasetVisible(entry.id, true);
  }
  syncActiveMirror();
  renderMyAreas();
  openDetails();
  if (view.place === DRAWN_ID) document.dispatchEvent(new CustomEvent("v2details"));
  else update({ place: DRAWN_ID, tab: "summary", site: null });
  if (fit && entry.bbox) void moveCamera({ box: entry.bbox });
}

export function toggleUserAreaVisible(id: string, visible: boolean) {
  const entry = areaState.areas.find((a) => a.id === id);
  if (!entry) return;
  entry.visible = visible;
  map.mv.setDatasetVisible(id, visible);
  renderMyAreas();
}

export function removeUserArea(id: string) {
  map.mv.removeUpload(id);
  const wasActive = areaState.activeId === id;
  areaState.areas = areaState.areas.filter((a) => a.id !== id);
  if (wasActive) areaState.activeId = areaState.areas[areaState.areas.length - 1]?.id ?? null;
  syncActiveMirror();
  renderMyAreas();
  if (view.place === DRAWN_ID && (wasActive || !areaState.areas.length)) {
    const banner = document.getElementById("draw-banner");
    if (banner) banner.hidden = true;
    update({ place: null });
    toast("Drawn area removed");
  }
}

export function clearAllUserAreas() {
  for (const a of areaState.areas) map.mv.removeUpload(a.id);
  areaState.areas = [];
  areaState.activeId = null;
  syncActiveMirror();
  renderMyAreas();
  const banner = document.getElementById("draw-banner");
  if (banner) banner.hidden = true;
  if (view.place === DRAWN_ID) update({ place: null });
  toast("Drawn areas cleared");
}

/** Clear everything selected on the map: the selected place and every drawn or uploaded area. */
export function clearSelection() {
  const had = areaState.areas.length > 0 || !!view.place || !!view.site;
  for (const a of areaState.areas) map.mv.removeUpload(a.id);
  areaState.areas = [];
  areaState.activeId = null;
  syncActiveMirror();
  const banner = document.getElementById("draw-banner");
  if (banner) banner.hidden = true;
  if (view.place || view.site) update({ place: null, site: null, at: null });
  else renderMyAreas();
  if (had) toast("Selection cleared");
}

export function setupArea(m: V2Map) {
  map = m;
  const btn = byId<HTMLButtonElement>("draw-btn");
  const banner = byId("draw-banner");
  const status = byId("draw-status");
  const actions = byId("draw-actions");
  drawer = new AreaDrawer(m.mv.map, {
    color: V2_COLORS.drawn,
    lineColor: V2_COLORS.drawn,
    onActive: (on) => {
      btn.classList.toggle("is-active", on);
      actions.hidden = !on;
    },
    onStatus: (text) => {
      banner.hidden = !text;
      status.textContent = text ?? "";
      if (text && !drawer.active)
        setTimeout(() => {
          if (!drawer.active && status.textContent === text) banner.hidden = true;
        }, 6000);
    },
    onFinish: async (fc) => {
      status.textContent = "Analysing your area…";
      await analyse(fc);
      const cur = activeArea();
      const msg =
        cur?.result?.status === "not_available_yet"
          ? "Area drawn — see details below."
          : cur?.error
            ? "Area drawn, but the analysis failed — see details below."
            : "Area analysed — details are open below.";
      status.textContent = msg;
      setTimeout(() => {
        if (!drawer.active && status.textContent === msg) banner.hidden = true;
      }, 4000);
    },
  });
  btn.addEventListener("click", () => {
    if (view.page !== "map") update({ page: "map" });
    drawer.start();
    m.mv.map.getCanvas().focus();
  });
  byId("draw-clear-btn").addEventListener("click", () => clearSelection());
  byId("clear-all-areas").addEventListener("click", () => clearSelection());
  byId("draw-finish").addEventListener("click", () => void drawer.finish());
  byId("draw-cancel").addEventListener("click", () => {
    drawer.cancel();
    btn.focus();
  });
}

export const isDrawing = () => !!drawer?.active;

export async function analyse(fc: GeoJSON.FeatureCollection, label?: string) {
  const seq = ++areaSeq;
  const ring = (fc.features[0]?.geometry as GeoJSON.Polygon | undefined)?.coordinates?.[0] as
    [number, number][] | undefined;
  const entry: UserArea = {
    id: `user-area-${seq}`,
    name: label?.trim() || `Drawn area ${seq}`,
    fc,
    bbox: fcBBox(fc),
    visible: true,
    result: null,
    error: null,
    busy: true,
    polygonKm2: ring ? ringAreaKm2(ring) : null,
  };
  areaState.areas.push(entry);
  areaState.activeId = entry.id;
  syncActiveMirror();
  renderMyAreas();
  await map.mv.addUpload(entry.id, fc);
  openDetails();
  update({ place: DRAWN_ID, tab: "summary", site: null });
  document.dispatchEvent(new CustomEvent("v2details"));
  const geo = fc.features[0] ?? fc;
  entry.speciesBusy = true;
  void getSpeciesForArea(geo, { limit: 24 })
    .then((sp) => {
      entry.species = sp;
    })
    .catch(() => {
      entry.species = null;
    })
    .finally(() => {
      entry.speciesBusy = false;
      if (view.place === DRAWN_ID && areaState.activeId === entry.id) {
        document.dispatchEvent(new CustomEvent("v2details"));
      }
    });
  try {
    entry.result = await analyzeArea(geo);
    noteRelease(entry.result);
  } catch (e) {
    entry.error = (e as Error).message;
  } finally {
    entry.busy = false;
  }
  if (areaState.activeId === entry.id) syncActiveMirror();
  renderMyAreas();
  if (view.place === DRAWN_ID && areaState.activeId === entry.id) {
    openDetails();
    document.dispatchEvent(new CustomEvent("v2details"));
  }
  toast(entry.error ? "Area analysis failed" : `${entry.name} is ready`);
}

export function clearArea() {
  for (const a of areaState.areas) map.mv.removeUpload(a.id);
  areaState.areas = [];
  areaState.activeId = null;
  syncActiveMirror();
  renderMyAreas();
}

export function clearDrawnAndReset() {
  const cur = activeArea();
  if (cur) removeUserArea(cur.id);
  else clearAllUserAreas();
}

export function exportDrawnGeoJson(id?: string) {
  const target = (id ? areaState.areas.find((a) => a.id === id) : null) ?? activeArea();
  if (!target) return;
  const a = target.result;
  const ind = a?.indicators ?? {};
  const extraProps = a
    ? {
        name: target.name,
        sea_km2: a.sea_km2 ?? null,
        land_km2: a.land_km2 ?? null,
        pct_protected: num(ind.pct_protected),
        pct_highly_protected: num(ind.pct_highly_protected),
        method: tr(a.method ?? "0.1° sea grid"),
        release: a.release ?? null,
        v2_release: a.v2_release ?? null,
        cite_as: citeAs(a.release, location.origin),
      }
    : { name: target.name };
  const enriched: GeoJSON.FeatureCollection = {
    ...target.fc,
    features: target.fc.features.map((f, idx) =>
      idx === 0 ? { ...f, properties: { ...(f.properties ?? {}), ...extraProps } } : f,
    ),
  };
  const slug = target.name
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "");
  download(`${slug || "drawn-area"}.geojson`, JSON.stringify(enriched, null, 2), "application/geo+json;charset=utf-8");
  toast(`${target.name} exported as GeoJSON`);
}

const num = (v: unknown): number | null => {
  if (typeof v === "number") return Number.isFinite(v) ? v : null;
  if (v && typeof v === "object") {
    const o = v as { value?: unknown; mean?: unknown };
    if (typeof o.value === "number" && Number.isFinite(o.value)) return o.value;
    if (typeof o.mean === "number" && Number.isFinite(o.mean)) return o.mean;
  }
  return null;
};
const pctOr = (v: unknown) => {
  const n = num(v);
  return isMissing(n) ? null : share(n as number);
};

export function renderAreaResult(body: HTMLElement) {
  clear(body);
  const cur = activeArea();
  syncActiveMirror();
  if (!cur) {
    body.append(emptyBox("Use “Draw area” on the map to outline a proposed zone, then press Finish."));
    return;
  }
  if (cur.busy) {
    body.append(loading("Analysing your area on the sea grid…"));
    return;
  }
  if (cur.error) {
    body.append(errorBox(`The analysis failed: ${cur.error}`));
    return;
  }
  const a = cur.result!;
  const polyKm2 = a.area_km2 ?? a.sea_km2 ?? cur.polygonKm2;
  const wrap = h("div", { class: "area", "data-status": a.status });
  if (a.status === "not_available_yet") {
    wrap.append(
      h(
        "div",
        { class: "callout callout-wait" },
        statusPill("not_available_yet"),
        h(
          "p",
          {},
          h("strong", {}, "Your area covers about "),
          polyKm2 ? h("strong", { class: "area-km2" }, km2(polyKm2)) : "an unknown area",
          ". The sea grid needed to analyse this area is missing.",
        ),
      ),
    );
    wrap.append(actions());
    body.append(wrap);
    return;
  }
  const ind = a.indicators ?? {};
  // Strict over the same denominator as the place figures (one strict_result on the server): say
  // what it is a share of, how much protection has a known level, and the unresolved area.
  const highRes =
    ind.pct_highly_protected && typeof ind.pct_highly_protected === "object"
      ? (ind.pct_highly_protected as StrictResultLike & {
          value: unknown;
          data_coverage?: number | null;
          numerator_km2?: number | null;
        })
      : undefined;
  const strict = strictShares(highRes, a.sea_km2);
  const strictSub =
    (strict.share === 0 ? confirmedUnresolved(0, strict.unresolvedKm2) : null) ??
    [
      strict.coverage !== null && strict.coverage < 0.999
        ? `Level known for ${share(strict.coverage)} of its protection`
        : "Share of all of your area",
      strict.unresolvedKm2 > 0 ? `${km2(strict.unresolvedKm2)} unresolved` : null,
    ]
      .filter(Boolean)
      .join(" · ");
  const tiles: [string, string | null, string][] = [
    [
      "Sea area",
      a.sea_km2 != null ? km2(a.sea_km2) : polyKm2 ? km2(polyKm2) : null,
      a.land_km2 ? `plus ${km2(a.land_km2)} of land, not counted` : "Sea only",
    ],
    ["Designated protection", pctOr(ind.pct_protected), "MPAs and OECMs inside your area"],
    ["Strictly protected", pctOr(ind.pct_highly_protected), highRes ? strictSub : "Fully or highly protected zones"],
    ["Key wildlife areas", pctOr(ind.pct_important), "Share of your area that is an important area"],
  ];
  const grid = h("div", { class: "stat-grid" });
  for (const [t, v, sub] of tiles)
    grid.append(
      h(
        "div",
        { class: "stat" },
        h("div", { class: "stat-title" }, t),
        h("div", { class: `stat-value ${v ? "" : "is-missing"}` }, v ?? "Not assessed"),
        h("div", { class: "stat-sub" }, sub),
      ),
    );
  wrap.append(grid);
  const ladder = protectionLadder(highRes, { where: "your area", id: "area-ladder" });
  if (ladder) wrap.append(ladder);
  const wi = a.what_if;
  if (wi && !isMissing(wi.gain_km2))
    wrap.append(
      h(
        "div",
        { class: "callout callout-good" },
        h("strong", {}, "What if it were protected? "),
        `It would add ${km2(wi.gain_km2 as number)} of new protection`,
        !isMissing(wi.scope_pct_before) && !isMissing(wi.scope_pct_after)
          ? `, taking ${wi.scope ?? wi.scope_names?.join(", ") ?? "the places it touches"} from ${share(wi.scope_pct_before as number)} to ${share(wi.scope_pct_after as number)} protected.`
          : ".",
      ),
    );

  // 3-column structured breakdown: Inside your area · Places it touches · Important wildlife areas
  const areaGrid = h("div", { class: "area-grid" });

  // Card 1: Inside your area
  const ctx = a.context;
  const metricRows: HTMLElement[] = [];
  const addMetricRow = (label: string, valNode: Node | string) => {
    metricRows.push(
      h(
        "li",
        { class: "metric" },
        h("div", { class: "metric-top" }, h("span", { class: "metric-label" }, label), valNode),
      ),
    );
  };
  if (ctx) {
    const sm = typeof ctx.seamounts === "number" ? ctx.seamounts : ctx.seamounts?.count;
    if (!isMissing(sm))
      addMetricRow(
        "Underwater mountains (seamounts)",
        h("span", { class: `metric-value ${sm === 0 ? "is-missing muted" : ""}` }, sm === 0 ? "None" : compact(sm!)),
      );
    const vn = typeof ctx.vents === "number" ? ctx.vents : (ctx.vents?.count ?? ctx.vents?.active);
    if (!isMissing(vn))
      addMetricRow(
        "Deep-sea vents",
        h("span", { class: `metric-value ${vn === 0 ? "is-missing muted" : ""}` }, vn === 0 ? "None" : compact(vn!)),
      );
    const coral = num(ctx.coral_km2);
    if (!isMissing(coral))
      addMetricRow(
        "Warm-water coral reefs",
        h(
          "span",
          { class: `metric-value ${coral === 0 ? "is-missing muted" : ""}` },
          coral === 0 ? "None" : km2(coral!),
        ),
      );
    const isa = num(ctx.isa_claims_km2);
    if (!isMissing(isa))
      addMetricRow(
        "Seabed mining claims (ISA)",
        isa! > 0 ? h("span", { class: "pill pill-mining" }, km2(isa!)) : h("span", { class: "pill pill-core" }, "None"),
      );
  }
  const fishHrs = num(ind.fishing_hours_per_year);
  const fishLvl = typeof ind.fishing_level === "string" ? ind.fishing_level : ind.fishing_level?.value;
  if (!isMissing(fishHrs)) {
    const lvlCls =
      fishLvl === "very_high" || fishLvl === "high" ? "pill-bad" : fishLvl === "medium" ? "pill-warn" : "pill-core";
    addMetricRow(
      "Tracked industrial fishing",
      h(
        "span",
        { class: "cell-pills" },
        h("span", { class: "metric-value" }, `${compact(fishHrs!)} h/yr`),
        fishLvl ? h("span", { class: `pill ${lvlCls}` }, fishLvl.replace(/_/g, " ")) : null,
      ),
    );
  }
  if (ctx) {
    const portDist = num(ctx.port_distance_km);
    if (!isMissing(portDist))
      addMetricRow("Nearest commercial port", h("span", { class: "metric-value" }, `${compact(portDist!)} km`));
  }
  if (metricRows.length) {
    areaGrid.append(
      h(
        "section",
        { class: "ctx-card", "aria-label": "Inside your area" },
        h("div", { class: "ctx-head" }, h("h3", {}, "Inside your area")),
        h("ul", { class: "metric-list" }, ...metricRows),
      ),
    );
  }

  // Card 2: Places it touches
  if (a.places?.length) {
    const placeItem = (p: NonNullable<AreaResponse["places"]>[number]) =>
      h(
        "li",
        {},
        h(
          "button",
          {
            type: "button",
            class: "area-place-btn",
            onclick: () => selectPlace(p.place_id),
          },
          h("span", {}, p.name),
          p.km2 ? h("span", { class: "muted small num" }, km2(p.km2)) : null,
        ),
      );
    const headPlaces = a.places.slice(0, 6);
    const restPlaces = a.places.slice(6);
    areaGrid.append(
      h(
        "section",
        { class: "ctx-card", "aria-label": "Places it touches" },
        h(
          "div",
          { class: "ctx-head" },
          h("h3", {}, "Places it touches"),
          h("span", { class: "muted small" }, `${a.places.length}`),
        ),
        h("ul", { class: "area-place-list" }, ...headPlaces.map(placeItem)),
        restPlaces.length
          ? disclosure(
              `Show ${restPlaces.length} more place${restPlaces.length === 1 ? "" : "s"}`,
              h("ul", { class: "area-place-list" }, ...restPlaces.map(placeItem)),
            )
          : null,
      ),
    );
  }

  // Card 3: Important wildlife areas
  if (a.sites?.length) {
    const gapSites = a.sites.filter((s) => s.is_gap);
    const siteCard = (s: NonNullable<AreaResponse["sites"]>[number]) => {
      const sk = siteKey(s.dataset, s.id);
      return h(
        "li",
        { class: "site" },
        h("div", { class: "site-name" }, s.name),
        h(
          "div",
          { class: "site-meta" },
          [s.dataset.toUpperCase(), s.km2_inside ? `${km2(s.km2_inside)} inside` : null].filter(Boolean).join(" · "),
        ),
        h(
          "div",
          { class: "row-actions", style: "justify-content:space-between;" },
          s.is_gap
            ? statusPill("gap", "Almost no protection")
            : h("span", { class: "pill pill-available" }, "Partially protected"),
          sk ? shortlistButton(sk, s.name) : null,
        ),
      );
    };
    const headSites = a.sites.slice(0, 6);
    const restSites = a.sites.slice(6);
    areaGrid.append(
      h(
        "section",
        { class: "ctx-card", "aria-label": "Important wildlife areas" },
        h(
          "div",
          { class: "ctx-head" },
          h("h3", {}, "Important wildlife areas"),
          gapSites.length
            ? h("span", { class: "pill pill-gap" }, `${gapSites.length} protection gaps`)
            : h("span", { class: "muted small" }, `${a.sites.length}`),
        ),
        h("ul", { class: "site-list" }, ...headSites.map(siteCard)),
        restSites.length
          ? disclosure(
              `Show ${restSites.length} more site${restSites.length === 1 ? "" : "s"}`,
              h("ul", { class: "site-list" }, ...restSites.map(siteCard)),
            )
          : null,
      ),
    );
  }

  if (areaGrid.childElementCount > 0) wrap.append(areaGrid);

  const curArea = activeArea();
  if (curArea?.species) {
    wrap.append(
      renderWildlifeSection(curArea.species, {
        isDrawn: true,
        fetchFiltered: (params) => getSpeciesForArea(curArea.fc.features[0] ?? curArea.fc, params),
      }),
    );
  } else if (curArea?.speciesBusy) {
    wrap.append(h("div", { class: "callout" }, "Checking OBIS for recorded marine species in your drawn area…"));
  }

  if (a.warnings?.length)
    wrap.append(
      h(
        "div",
        { class: "callout callout-warn" },
        h("strong", {}, "Please check: "),
        h("ul", {}, ...a.warnings.map((w) => h("li", {}, typeof w === "string" ? w : w.message))),
      ),
    );
  wrap.append(
    h(
      "p",
      { class: "muted small" },
      `Approximate: ${a.method ?? "0.1° sea grid"}. Cells at the edge count fully or not at all.`,
    ),
  );
  wrap.append(actions());
  body.append(wrap);
}

function actions() {
  return h(
    "div",
    { class: "area-actions" },
    h(
      "button",
      { type: "button", class: "btn btn-sm btn-primary", onclick: () => exportDrawnGeoJson() },
      "Export GeoJSON",
    ),
    h("button", { type: "button", class: "btn btn-sm", onclick: () => drawer.start() }, "Draw another area"),
    h("button", { type: "button", class: "btn btn-sm", onclick: () => clearDrawnAndReset() }, "Clear drawn area"),
  );
}

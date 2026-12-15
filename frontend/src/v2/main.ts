// App entry: wires real routes (/, /map, /plan, /research, /data, /play), the map,
// Layer Studio, the details drawer, GeoJSON upload, and URL + localStorage state.
import "maplibre-gl/dist/maplibre-gl.css";
import "./v2.css";
import "./details.css";
import * as api from "../api";
import { byId, clear } from "../dom";
import { PRESSURE_COLORS, PRESSURE_LABELS } from "../layers";
import { getBriefs, getDatasets } from "./api";
import {
  analyse,
  areaState,
  exportDrawnGeoJson,
  isDrawing,
  isUserAreaId,
  renderMyAreas,
  selectUserArea,
  setupArea,
} from "./area";
import { byLayerId, byLensId, V2_COLORS } from "./catalog";
import { closeChat, setupChat } from "./chat";
import { renderData } from "./datapage";
import { openDetails, renderDetails, setupDetails } from "./details";
import { setupV2Display } from "./display";
import { metricValue, share } from "./format";
import { renderHome } from "./home";
import { V2Map } from "./map";
import { formatLayerLabel } from "./pillars";
import { exitPresentation, setupPresentation } from "./present";
import { setupHeaderFit } from "./header";
import {
  DRAWN_ID,
  placeAt,
  selectPlace,
  setupPlaceSearch,
  cancelCamera,
  cameraBusy,
  moveCamera,
  showPlaceOnMap,
  showSiteOnMap,
  sitePreviewCache,
} from "./places";
import { renderPlay, setupPlay } from "./play";
import { renderPriorities } from "./priorities";
import { renderResearch } from "./research";
import { renderMethods, revealMethodsSection } from "./methods";
import { setupV2Resize } from "./resize";
import { shortlistButton, siteKey } from "./shortlist";
import {
  copyText,
  currentHash,
  onChange,
  releaseLine,
  releases,
  reloadFromUrl,
  toast,
  update,
  view,
  writeUrl,
} from "./state";
import { applyLens, renderCatalog, renderStudio, setStudioDatasets, setupStudio } from "./studio";
import { h } from "./ui";
import { swatch } from "./ui";
import type { Page } from "./urlstate";
import { setupLanguageMenu, translatePage } from "../i18n";

// The page language first (?lang= or the saved choice shared with the classic page; English
// does nothing), so every text written from here on is translated as it appears (PT-6).
setupLanguageMenu();
translatePage({ links: true });

// Redirect legacy Classic v1 deep links arriving at "/" directly to "/v1/".
const V1_ONLY_VIEWS = new Set(["gaps", "well-protected", "overlap", "off"]);
{
  const sp = new URLSearchParams(location.search);
  const v = sp.get("view") ?? "";
  const isV1Link =
    location.pathname === "/" &&
    !sp.has("page") &&
    (sp.has("cat") ||
      sp.has("gaptypes") ||
      sp.has("panel") ||
      sp.has("layermode") ||
      sp.has("terr") ||
      sp.has("group") ||
      V1_ONLY_VIEWS.has(v));
  if (isV1Link) location.replace(`/v1/${location.search}`);
}

const map = new V2Map(byId("map"));
// A WebGL buffer can be cleared before the print compositor reads it. Copy one
// synchronous frame at screen size, before print CSS resizes the map.
window.addEventListener("beforeprint", () => {
  if (view.page !== "map" || !document.querySelector("#details-body .brief-cite")) return;
  const canvas = map.mv.map.getCanvas();
  const copy = document.createElement("canvas");
  copy.className = "brief-map";
  copy.width = canvas.width;
  copy.height = canvas.height;
  const ctx = copy.getContext("2d");
  if (!ctx || !copy.width || !copy.height) return;
  map.mv.map.redraw();
  ctx.drawImage(canvas, 0, 0);
  byId("map").after(copy);
});
window.addEventListener("afterprint", () => document.querySelector(".brief-map")?.remove());
(window as unknown as { __v2: unknown }).__v2 = { map: map.mv.map, v2map: map, view };

// ---------------------------------------------------------------- pages

const ALL_PAGES: Page[] = ["home", "map", "plan", "play", "research", "data", "methods"];

function showPage() {
  for (const p of ALL_PAGES) {
    byId(`page-${p}`).hidden = p !== view.page;
  }
  for (const a of document.querySelectorAll<HTMLAnchorElement>(".nav-link[data-page]")) {
    // /methods is the Methodology section of Data & Methods, so that tab stays lit there.
    const navPage = view.page === "methods" ? "data" : view.page;
    if (a.dataset.page === navPage) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  }
  document.body.dataset.page = view.page;
  byId("site-footer").hidden = view.page === "map";
  if (view.page !== "map") {
    closeChat();
    exitPresentation();
  }

  const titles: Record<Page, string> = {
    home: "30×30 Global Ocean Tracker",
    map: "Explore Map",
    plan: "Plan 30×30",
    research: "Research & Field Evidence",
    data: "Data & Methods",
    play: "Play 30×30",
    methods: "Methodology · Data & Methods",
  };
  document.title = `Ocean Protection Gaps · ${titles[view.page]}`;

  if (view.page === "home") renderHome(byId("page-home"));
  else if (view.page === "plan") renderPriorities(byId("page-plan"));
  else if (view.page === "research") renderResearch(byId("page-research"));
  else if (view.page === "data") renderData(byId("page-data"));
  else if (view.page === "play") renderPlay(byId("page-play"));
  else if (view.page === "methods") {
    renderMethods(byId("page-methods"));
    // A figure's "How it's measured" link (/methods#m-strict) opens at that section (PT-4.1).
    revealMethodsSection(location.hash);
  } else requestAnimationFrame(() => map.mv.map.resize());

  byId<HTMLButtonElement>("nav-toggle").setAttribute("aria-expanded", "false");
  document.body.classList.remove("nav-open");
}

for (const el of document.querySelectorAll<HTMLElement>("[data-page]"))
  el.addEventListener("click", (e) => {
    if ((e as MouseEvent).ctrlKey || (e as MouseEvent).metaKey) return;
    e.preventDefault();
    const targetPage = el.dataset.page as Page;
    const hash = targetPage === "data" ? "" : undefined;
    if (targetPage === "research") update({ page: "research", place: null, view: null }, { hash });
    else update({ page: targetPage }, { hash });
    byId("main").focus({ preventScroll: true });
  });

byId("nav-toggle").addEventListener("click", () => {
  const open = !document.body.classList.contains("nav-open");
  document.body.classList.toggle("nav-open", open);
  byId("nav-toggle").setAttribute("aria-expanded", String(open));
});

// ---------------------------------------------------------------- header & footer

byId("share-btn").addEventListener("click", () => {
  writeUrl(false, currentHash());
  void copyText(location.href, "Link to this view copied");
});

const themeBtn = byId("theme-toggle");
const darkQuery = window.matchMedia("(prefers-color-scheme: dark)");
function storedTheme(): "light" | "dark" | null {
  try {
    const t = localStorage.getItem("gap-theme");
    return t === "light" || t === "dark" ? t : null;
  } catch {
    return null;
  }
}
function syncThemeBtn() {
  const dark = document.documentElement.dataset.theme === "dark";
  themeBtn.setAttribute("aria-label", dark ? "Switch to light theme" : "Switch to dark theme");
}
function applyV2Theme(choice: "light" | "dark" | null, updateMap = true) {
  const meta = document.querySelector<HTMLMetaElement>('meta[name="color-scheme"]');
  if (meta) meta.content = choice ?? "light dark";
  const resolved = choice ?? (darkQuery.matches ? "dark" : "light");
  document.documentElement.dataset.theme = resolved;
  syncThemeBtn();
  if (updateMap) {
    map.mv.applyTheme();
    renderLegend();
  }
}
themeBtn.addEventListener("click", () => {
  const target = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  const osTheme = darkQuery.matches ? "dark" : "light";
  const next = target === osTheme ? null : target;
  try {
    if (next === null) localStorage.removeItem("gap-theme");
    else localStorage.setItem("gap-theme", next);
  } catch {
    /* private mode */
  }
  applyV2Theme(next);
});
darkQuery.addEventListener("change", () => {
  if (storedTheme() === null) applyV2Theme(null);
});
window.addEventListener("storage", (e) => {
  if (e.key === "gap-theme") applyV2Theme(storedTheme());
});
applyV2Theme(storedTheme(), false);

function syncClassicLink() {
  const p = view.place && view.place !== DRAWN_ID ? `?place=${view.place}` : "";
  byId<HTMLAnchorElement>("classic-link").href = `/v1/${p}`;
}

function syncFooterRelease() {
  const el = byId("footer-release");
  el.textContent = releaseLine(releases) ?? "Live public release";
}
document.addEventListener("v2release", syncFooterRelease);

// ---------------------------------------------------------------- map controls & GeoJSON upload

byId("zoom-in").addEventListener("click", () => (cancelCamera(), map.mv.map.zoomIn()));
byId("zoom-out").addEventListener("click", () => (cancelCamera(), map.mv.map.zoomOut()));
byId("world-btn").addEventListener("click", () => {
  selectPlace(null, { quiet: true });
  void moveCamera("world");
});

const uploadBtn = byId<HTMLButtonElement>("map-upload-btn");
const uploadInput = byId<HTMLInputElement>("map-upload-input");
uploadBtn.addEventListener("click", () => uploadInput.click());
uploadInput.addEventListener("change", async () => {
  const file = uploadInput.files?.[0];
  uploadInput.value = "";
  if (!file) return;
  try {
    const res = await api.uploadGeoJson(file);
    const fc = res.geojson;
    const hasPoly = fc.features.some((f) => f.geometry?.type === "Polygon" || f.geometry?.type === "MultiPolygon");
    if (hasPoly) {
      await analyse(fc, file.name.replace(/\.(geo)?json$/i, ""));
    } else {
      await map.mv.addUpload(`upload-${Date.now()}`, fc);
      toast(`${file.name} added to the map`);
    }
    // Fit to uploaded features if bounds exist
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
    if (w <= e && s <= n) void moveCamera({ box: [w, s, e, n] });
  } catch (err) {
    toast((err as Error).message || "Could not upload GeoJSON");
  }
});

const studio = byId("studio");
const narrow = () => window.matchMedia("(max-width: 900px)").matches;
// UX review 2026-12-14 ("Layer Studio compact, expandable; remember the user's
// preference"): below 1440 px it starts folded so the map gets the room, unless the user opened
// it before; a choice made with its buttons is kept in this browser (phones never store one).
const STUDIO_KEY = "gap-v2-studio";
function storedStudio(): boolean | null {
  try {
    const v = localStorage.getItem(STUDIO_KEY);
    return v === "open" ? true : v === "closed" ? false : null;
  } catch {
    return null;
  }
}
function rememberStudio(open: boolean) {
  if (narrow()) return;
  try {
    localStorage.setItem(STUDIO_KEY, open ? "open" : "closed");
  } catch {
    /* private mode */
  }
}
function setStudio(open: boolean) {
  document.body.classList.toggle("studio-closed", !open);
  byId("studio-open").setAttribute("aria-expanded", String(open));
  if (open && narrow()) studio.querySelector<HTMLElement>("button, input")?.focus();
  setTimeout(() => map.mv.map.resize(), 220);
}
byId("studio-open").addEventListener("click", () => {
  const open = document.body.classList.contains("studio-closed");
  rememberStudio(open);
  setStudio(open);
});
byId("studio-close").addEventListener("click", () => {
  rememberStudio(false);
  setStudio(false);
});
if (narrow()) setStudio(false);
else if (!(storedStudio() ?? window.matchMedia("(min-width: 1440px)").matches)) setStudio(false);

new ResizeObserver(() => map.mv.map.resize()).observe(byId("map"));
// The place search sits right of the folded studio's button, however wide its label is.
new ResizeObserver(([e]) => {
  const w = (e.target as HTMLElement).offsetWidth;
  if (w) document.documentElement.style.setProperty("--studio-open-w", `${w}px`);
}).observe(byId("studio-open"));
document.addEventListener("v2resize", () => setTimeout(() => map.mv.map.resize(), 30));
document.addEventListener("v2zoom", (e) => {
  const b = (e as CustomEvent).detail?.bbox;
  if (view.page !== "map") update({ page: "map" });
  if (b) void moveCamera({ box: b });
});
document.addEventListener("v2lens", (e) => applyLens((e as CustomEvent).detail));
document.addEventListener("v2open", (e) => {
  const d = (e as CustomEvent).detail as {
    place: string | null;
    lens: string | null;
    bbox: [number, number, number, number] | null;
    site?: string;
  };
  openDetails();
  update({ page: "map", place: d.place ?? view.place, site: d.site ?? null, at: null });
  if (d.lens && byLensId.has(d.lens)) applyLens(d.lens);
  // Always frame, also when the place and site did not change (the camera may have moved since).
  // A box from the link beats the place's own box; either request is newer than the one the
  // place change above made, so it wins even if that lookup is slow.
  void moveCamera(d.bbox ? { box: d.bbox } : "view");
});
document.addEventListener("v2details", () => void renderDetails());

let moveTimer: ReturnType<typeof setTimeout> | undefined;
// While a camera request is still looking up its place, a moveend is the map's start view
// (Atlantic view) or the old camera, not where the user is looking: recording it as "at" put
// a wrong camera into the URL (a slow load left /map?place=country:FJI over the Sahara).
map.mv.map.on("moveend", () => {
  clearTimeout(moveTimer);
  moveTimer = setTimeout(() => {
    if (cameraBusy() || view.page !== "map") return;
    const c = map.mv.map.getCenter();
    update({ at: [c.lng, c.lat, map.mv.map.getZoom()] }, { silent: true });
  }, 200);
});

// ---------------------------------------------------------------- legend

type LegendGroup = "designated" | "wildlife";
const LEGEND_GROUP: Record<string, LegendGroup> = {
  "wdpa-mpa": "designated",
  "wdpa-oecm": "designated",
  ebsa: "wildlife",
  imma: "wildlife",
  kba: "wildlife",
  isra: "wildlife",
};
const LEGEND_GROUP_LABEL: Record<LegendGroup, string> = {
  designated: "Designated conservation areas",
  wildlife: "Important wildlife areas",
};

function renderLegend() {
  const box = byId("legend");
  clear(box);
  const items = view.layers.map((id) => byLayerId.get(id)).filter(Boolean);
  if (!items.length) {
    box.hidden = true;
    return;
  }
  box.hidden = false;
  box.append(
    h(
      "div",
      { class: "legend-head" },
      h("span", {}, "Legend"),
      view.mode === "overlap" ? h("span", { class: "pill pill-core" }, "Overlaps only") : null,
    ),
  );
  const ul = h("ul", { class: "legend-list" });
  const waiting: string[] = [];
  // Grouped (UX review 2026-12-14): two or more designated area types under "Designated
  // conservation areas" (never "protected": designation is not effective protection), and the
  // important wildlife areas folded under one line when three or more are on. MPAs and OECMs
  // keep their own rows, as WWF reports them apart.
  const lists: { group: LegendGroup | null; ul: HTMLElement }[] = [];
  const listFor = (g: LegendGroup | null) => {
    const last = lists[lists.length - 1];
    if (last && last.group === g) return last.ul;
    const list = lists.length === 0 && !g ? ul : h("ul", { class: "legend-list" });
    lists.push({ group: g, ul: list });
    return list;
  };
  const shown = (l: (typeof items)[number]) => map.availability.get(l!.id) !== "no-tiles";
  const groupSize = (g: LegendGroup) => items.filter((l) => LEGEND_GROUP[l!.id] === g && shown(l)).length;
  // Once one group has a heading, every grouped row sits under its own, so a lone wildlife row
  // never reads as part of the designated areas above it.
  const anyHeading = (["designated", "wildlife"] as const).some((g) => groupSize(g) >= 2);
  const grouped = (g: LegendGroup | undefined): g is LegendGroup => !!g && (anyHeading || groupSize(g) >= 2);
  // Each group gathers its rows where its first member stands in the stack.
  const ordered = [...items].sort((a, b) => {
    const first = (l: typeof a) => {
      const g = LEGEND_GROUP[l!.id];
      return grouped(g) ? items.findIndex((x) => LEGEND_GROUP[x!.id] === g) : items.indexOf(l);
    };
    return first(a) - first(b) || items.indexOf(a) - items.indexOf(b);
  });
  for (const l of ordered) {
    const label = formatLayerLabel(l!.name, l!.aka);
    const a = map.availability.get(l!.id);
    if (a === "no-tiles") {
      waiting.push(label);
      continue;
    }
    const g = LEGEND_GROUP[l!.id];
    const target = listFor(grouped(g) ? g : null);
    target.append(h("li", {}, swatch(map.swatch(l!.id), l!.shape), h("span", {}, label)));
    if (l!.id === "gfw" && a === "on-map")
      target.append(
        h(
          "li",
          { class: "legend-ramp" },
          ...PRESSURE_LABELS.map((t, i) => h("span", { class: "ramp-step", style: `--sw:${PRESSURE_COLORS[i]}` }, t)),
        ),
      );
    if (l!.id === "shipping" && a === "on-map")
      target.append(
        h(
          "li",
          { class: "legend-ramp" },
          h("span", { class: "muted" }, "less"),
          ...V2_COLORS.shipping.map((c) => h("span", { class: "ramp-cell", style: `--sw:${c}` })),
          h("span", { class: "muted" }, "more"),
        ),
      );
  }
  for (const { group, ul: list } of lists) {
    if (!list.childElementCount) continue;
    if (!group) box.append(list);
    else if (group === "wildlife" && list.childElementCount >= 3)
      box.append(
        h(
          "details",
          { class: "legend-fold" },
          h(
            "summary",
            {},
            h(
              "span",
              { class: "legend-fold-sw", "aria-hidden": "true" },
              ...[...list.querySelectorAll<HTMLElement>(".swatch")].map((s) => s.cloneNode(true)),
            ),
            h("span", {}, `${LEGEND_GROUP_LABEL[group]} (${list.childElementCount})`),
          ),
          list,
        ),
      );
    else box.append(h("p", { class: "legend-group-h" }, LEGEND_GROUP_LABEL[group]), list);
  }
  if (waiting.length) box.append(h("p", { class: "legend-wait" }, `No map tiles: ${waiting.join(", ")}.`));
  const sh = map.shadeLegend();
  if (sh) {
    const d = sh.data;
    const ramp = d.direction === "higher_is_better" ? V2_COLORS.shadeBetter : V2_COLORS.shade;
    const fmt = (v: number) => metricValue({ value: v, unit: d.unit ?? null, status: "available" });
    const b = d.breaks ?? [];
    const labels =
      b.length === 4
        ? [
            `< ${fmt(b[0])}`,
            `${fmt(b[0])} to ${fmt(b[1])}`,
            `${fmt(b[1])} to ${fmt(b[2])}`,
            `${fmt(b[2])} to ${fmt(b[3])}`,
            `> ${fmt(b[3])}`,
          ]
        : ["lowest", "", "", "", "highest"];
    box.append(
      h(
        "div",
        { class: "legend-shade" },
        h("div", { class: "legend-shade-title" }, `${d.label ?? d.metric_id}${d.year ? ` (${d.year})` : ""}`),
        h(
          "div",
          { class: "shade-ramp" },
          ...ramp.map((c, i) =>
            h(
              "span",
              { class: "shade-step", style: `--sw:${c}`, title: labels[i] },
              h("span", { class: i === 0 || i === 4 ? "shade-lab" : "sr-only" }, labels[i]),
            ),
          ),
        ),
        h(
          "div",
          { class: "legend-shade-foot" },
          swatch(V2_COLORS.shadeMissing),
          h(
            "span",
            {},
            "no value (never shown as 0)",
            d.direction === "higher_is_worse"
              ? " · darker = worse"
              : d.direction === "higher_is_better"
                ? " · darker = better"
                : "",
          ),
        ),
      ),
    );
  } else if (map.shadeError)
    box.append(h("p", { class: "legend-note" }, `Country shade unavailable: ${map.shadeError}`));
}

// ---------------------------------------------------------------- map clicks + popup

const popup = byId<HTMLDialogElement>("popup");
let popupOpener: HTMLElement | null = null;
function closePopup(restoreFocus = false) {
  if (popup.open) popup.close();
  if (restoreFocus && popupOpener?.isConnected) popupOpener.focus();
  popupOpener = null;
}
function openPopup(x: number, y: number, ...content: (Node | string | null)[]) {
  if (!popup.open && document.activeElement instanceof HTMLElement) popupOpener = document.activeElement;
  clear(popup);
  const closeBtn = h(
    "button",
    { type: "button", class: "icon-btn popup-close", "aria-label": "Close", onclick: () => closePopup(true) },
    "×",
  );
  popup.append(closeBtn, ...content.filter((c): c is Node | string => c !== null));
  if (!popup.open) popup.show();
  const W = byId("map").clientWidth;
  popup.style.left = `${Math.min(Math.max(8, x + 12), W - 300)}px`;
  popup.style.top = `${Math.max(8, y - 10)}px`;
  closeBtn.focus({ preventScroll: true });
}
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && popup.open) closePopup(true);
});

const PROP_LABELS: Record<string, string> = {
  peak_depth_m: "Peak depth (m)",
  height_m: "Height (m)",
  contractor: "Contractor",
  type: "Type",
  kind: "Kind",
  iso3: "Country",
  active: "Active",
};

const IMPORTANT_SITE_DATASETS = new Set(["ebsa", "imma", "kba", "isra"]);

map.mv.map.on("click", async (e) => {
  if (isDrawing()) return;
  const pt: [number, number] = [e.point.x, e.point.y];
  const v2hit = map.v2FeatureAt(pt);
  const allHits = map.mv.dataFeaturesAt(e.point);
  const userHit = allHits.find((f) => isUserAreaId(f.dataset));
  const v1hits = allHits.filter((f) => !isUserAreaId(f.dataset) && f.dataset !== "drawn-area");
  const target = await placeAt(pt);
  const base = map.mv.baseFeatureAt(e.point);
  const shade = map.shadeAt(base.eez?.place_id as string | undefined, base.eez?.country_id as string | undefined);
  if (!v2hit && !userHit && !v1hits.length && !shade) {
    closePopup();
    if (target) selectPlace(target.id);
    return;
  }
  const parts: (Node | null)[] = [];
  let clickedSiteKey: string | null = null;
  let inspectSiteKey: string | null = null;
  if (userHit) {
    const uArea = areaState.areas.find((a) => a.id === userHit.dataset);
    const uName = uArea?.name ?? "Your drawn area";
    parts.push(
      h("div", { class: "popup-kind" }, "Your area"),
      h("h3", { class: "popup-title" }, uName),
      h(
        "div",
        { class: "row-actions", style: "justify-content:flex-start;" },
        h(
          "button",
          {
            type: "button",
            class: "btn btn-sm btn-primary",
            onclick: () => (closePopup(), selectUserArea(userHit.dataset, false)),
          },
          "Inspect area details",
        ),
        h(
          "button",
          {
            type: "button",
            class: "btn btn-sm",
            onclick: () => exportDrawnGeoJson(userHit.dataset),
          },
          "Export GeoJSON",
        ),
      ),
    );
  }
  if (v2hit) {
    const p = v2hit.props;
    const v2Title = String(p.name ?? p.contractor ?? p.feature_id ?? "Unnamed");
    const v2Fid = String(p.feature_id ?? p.id ?? "");
    if ((v2hit.layer.id === "seamounts" || v2hit.layer.id === "vents") && v2Fid) {
      inspectSiteKey = siteKey(v2hit.layer.id, v2Fid);
      if (inspectSiteKey) {
        sitePreviewCache.set(inspectSiteKey, {
          key: inspectSiteKey,
          dataset: v2hit.layer.id,
          id: v2Fid,
          name: v2Title,
          kind: v2hit.layer.id === "vents" ? "vent" : "seamount",
          area_km2: typeof p.area_km2 === "number" ? p.area_km2 : null,
          peak_depth_m: typeof p.peak_depth_m === "number" ? p.peak_depth_m : null,
          depth_m: typeof p.depth_m === "number" ? p.depth_m : null,
          active: typeof p.active === "boolean" ? p.active : null,
        });
      }
    }
    parts.push(
      h("div", { class: "popup-kind" }, formatLayerLabel(v2hit.layer.name, v2hit.layer.aka)),
      h("h3", { class: "popup-title" }, v2Title),
      h(
        "dl",
        { class: "popup-props" },
        ...Object.entries(p)
          .filter(([k, v]) => PROP_LABELS[k] && v !== null && v !== "")
          .flatMap(([k, v]) => [
            h("dt", {}, PROP_LABELS[k]),
            h("dd", {}, typeof v === "boolean" ? (v ? "Yes" : "No") : String(v)),
          ]),
      ),
      inspectSiteKey
        ? h(
            "button",
            {
              type: "button",
              class: "btn btn-sm btn-primary",
              onclick: () => {
                closePopup();
                openDetails();
                update({ site: inspectSiteKey, place: target?.id ?? view.place, at: null });
              },
            },
            "Inspect site details",
          )
        : null,
    );
  } else if (v1hits.length) {
    const f = v1hits[0];
    const l = byLayerId.get(f.dataset);
    const title = String(f.properties.name ?? "Unnamed area");
    const fid = String(f.properties.feature_id ?? f.properties.site_id ?? f.properties.id ?? "");
    const isImp = IMPORTANT_SITE_DATASETS.has(f.dataset) && !!fid;
    const isProt = (f.dataset === "wdpa-mpa" || f.dataset === "wdpa-oecm") && !!fid;
    const slKey = isImp ? siteKey(f.dataset, fid) : null;
    clickedSiteKey = slKey;
    if (isImp || isProt) inspectSiteKey = siteKey(f.dataset, fid);
    // What the popup already knows, so the details header names the site even before (or
    // without) the site lookup, instead of falling back to the place around it.
    if (inspectSiteKey && !sitePreviewCache.has(inspectSiteKey))
      sitePreviewCache.set(inspectSiteKey, {
        key: inspectSiteKey,
        dataset: f.dataset,
        id: fid,
        name: title,
        kind: isProt ? "protected" : null,
        protected_share: typeof f.properties.protected_share === "number" ? f.properties.protected_share : null,
      });
    parts.push(
      h("div", { class: "popup-kind" }, l ? formatLayerLabel(l.name, l.aka) : f.dataset.toUpperCase()),
      h("h3", { class: "popup-title" }, title),
      typeof f.properties.protected_share === "number"
        ? h(
            "p",
            { class: "popup-line" },
            (f.properties.protected_share as number) < 0.001
              ? "Almost no protection"
              : `${share(f.properties.protected_share as number)} protected`,
          )
        : null,
      h(
        "div",
        { class: "row-actions", style: "justify-content:flex-start;flex-wrap:wrap;" },
        inspectSiteKey
          ? h(
              "button",
              {
                type: "button",
                class: "btn btn-sm btn-primary",
                onclick: () => {
                  closePopup();
                  openDetails();
                  update({ site: inspectSiteKey, place: target?.id ?? view.place, at: null });
                },
              },
              "Inspect site details",
            )
          : null,
        slKey ? shortlistButton(slKey, title) : null,
      ),
      v1hits.length > 1
        ? h("p", { class: "popup-line muted" }, `+ ${v1hits.length - 1} more layer${v1hits.length > 2 ? "s" : ""} here`)
        : null,
    );
  }
  if (shade)
    parts.push(
      h(
        "div",
        { class: "popup-shade" },
        h("span", {}, shade.label),
        h(
          "strong",
          {},
          shade.value === null
            ? "No value"
            : metricValue({ value: shade.value, unit: shade.unit ?? null, status: shade.status }),
        ),
      ),
    );
  if (target)
    parts.push(
      h(
        "button",
        {
          type: "button",
          class: inspectSiteKey ? "btn btn-sm" : "btn btn-sm btn-primary",
          onclick: () => (closePopup(), selectPlace(target.id)),
        },
        `Select ${target.name}`,
      ),
    );
  const briefs = await getBriefs().catch(() => []);
  const matchedBrief = briefs.find(
    (b) => (clickedSiteKey && b.site_ids?.includes(clickedSiteKey)) || (target && b.place_ids?.includes(target.id)),
  );
  if (matchedBrief)
    parts.push(
      h(
        "a",
        {
          href: `/research?brief=${encodeURIComponent(matchedBrief.id)}`,
          class: "btn btn-sm",
          onclick: (ev: Event) => {
            const me = ev as MouseEvent;
            if (me.ctrlKey || me.metaKey) return;
            ev.preventDefault();
            closePopup();
            update({ page: "research", place: null, view: `brief:${matchedBrief.id}` });
          },
        },
        "Read Field Brief →",
      ),
    );
  openPopup(e.point.x, e.point.y, ...parts);
});
map.mv.map.on("mousemove", (e) => {
  if (isDrawing()) return;
  const b = map.mv.baseFeatureAt(e.point);
  map.mv.map.getCanvas().style.cursor = b.eez || b.land || map.v2FeatureAt([e.point.x, e.point.y]) ? "pointer" : "";
});

// ---------------------------------------------------------------- state -> UI

function renderBadges() {
  const box = byId("map-badges");
  clear(box);
  const lens = view.lens ? byLensId.get(view.lens) : null;
  if (lens) box.append(h("span", { class: "badge" }, `View: ${lens.name}`));
  if (view.mode === "overlap") box.append(h("span", { class: "badge badge-accent" }, "Showing overlaps only"));
  const hint = byId("overlap-hint");
  if (view.mode === "overlap") {
    const groups = map.overlapGroups(view.layers);
    hint.hidden = false;
    hint.textContent =
      groups.length >= 2
        ? `Orange shows where ${groups.map((g) => byLayerId.get(g[0])?.name ?? g[0]).join(" + ")} all overlap. Overlaps use the main area layers; other layers stay faded.`
        : "Turn on at least two area layers (for example Marine protected areas and Ecologically significant areas) to see where they overlap.";
  } else hint.hidden = true;
}

async function applyMap() {
  await map.apply(view.layers, view.opacity, view.mode === "overlap");
  renderLegend();
  renderBadges();
}

onChange((changed, origin) => {
  if (changed.has("page")) showPage();
  if (changed.has("layers") || changed.has("lens") || changed.has("mode")) {
    renderStudio();
    void applyMap();
  } else if (changed.has("opacity")) void applyMap();
  if (changed.has("place")) {
    void showPlaceOnMap();
    syncClassicLink();
    renderMyAreas();
  }
  if (changed.has("site")) {
    void showSiteOnMap();
    renderMyAreas();
  }
  // Where the map points (rule in places.ts / v2-app.md): Back/Forward restores the entry's
  // exact camera when it has one; an in-app change of place or site frames site > place > ocean.
  if (origin === "history" && (changed.has("place") || changed.has("site") || changed.has("at")))
    void moveCamera(view.at ? { at: view.at } : "view");
  else if (origin === "app" && (changed.has("place") || changed.has("site"))) void moveCamera("view");
  if (changed.has("place") || changed.has("tab") || changed.has("site")) void renderDetails();
  if (
    (changed.has("view") || changed.has("place") || changed.has("plan")) &&
    view.page === "plan" &&
    !changed.has("page")
  )
    renderPriorities(byId("page-plan"));
  if (!changed.has("page") && changed.has("view") && view.page === "research") renderResearch(byId("page-research"));
  if (changed.has("short") && view.page === "home") renderHome(byId("page-home"));
});
window.addEventListener("popstate", () => reloadFromUrl());
window.addEventListener("hashchange", () => {
  if (view.page === "data") renderData(byId("page-data"));
});
map.onChange = () => {
  renderStudio();
  renderLegend();
};

// ---------------------------------------------------------------- boot

setupStudio(map);
setupDetails();
setupPlaceSearch(map);
setupArea(map);
setupChat(() => setTimeout(() => map.mv.map.resize(), 30));
setupPlay();
setupV2Resize(() => map.mv.map.resize());
setupV2Display(map, () => {
  renderStudio();
  renderLegend();
  void applyMap(); // a palette switch restyles the shared layers; v2's own colours follow
});
setupPresentation(map);
setupHeaderFit();

async function boot() {
  writeUrl(false, currentHash());
  if (view.lens && !view.layers.length && byLensId.has(view.lens)) applyLens(view.lens);
  showPage();
  renderStudio();
  syncClassicLink();
  if (view.place === DRAWN_ID) update({ place: null }, { silent: true });
  void renderDetails();
  getDatasets()
    .then((d) => setStudioDatasets(d.datasets))
    .catch(() => renderCatalog());
  // A full page load: the URL's exact camera if it has one, else site > place > whole ocean.
  // Asked before the map is ready so no start-view moveend is recorded as "at" meanwhile.
  const camera = moveCamera(view.at ? { at: view.at } : "view");
  await map.ready;
  await Promise.all([camera, showPlaceOnMap(), showSiteOnMap()]);
  await applyMap();
  document.body.dataset.ready = "true";
}
void boot();

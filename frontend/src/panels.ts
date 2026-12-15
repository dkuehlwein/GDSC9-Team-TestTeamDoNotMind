// Page layout: tabs (?panel=), the collapsible filters and details panels, info buttons, map toggles and navigation buttons.
import { byId } from "./dom";
import { setupDetailsResize, setupPanelResize } from "./resize";
import { mv, state, type Panel } from "./state";
import { copyLink, writeUrl } from "./url";

// ---------------------------------------------------------------- tabs (?panel=place|analysis|data, and results on phones)

const phoneQuery = window.matchMedia("(max-width: 899px)");
const isPhone = () => phoneQuery.matches;
const tabs = [...document.querySelectorAll<HTMLButtonElement>('[role="tab"]')];
const visibleTabs = () => tabs.filter((t) => isPhone() || t.dataset.panel !== "results");

export function setPanel(panel: Panel, opts: { focus?: boolean; write?: boolean } = {}) {
  if (panel === "results" && !isPhone()) panel = "place";
  state.panel = panel;
  document.body.dataset.panel = panel; // phones: no search row on Results (style.css)
  for (const t of tabs) {
    const on = t.dataset.panel === panel;
    t.setAttribute("aria-selected", String(on));
    t.tabIndex = on ? 0 : -1;
    if (on && opts.focus) t.focus();
    if (t.dataset.panel !== "results") byId(t.getAttribute("aria-controls")!).hidden = !on;
  }
  syncDetailsVisibility();
  document.dispatchEvent(new CustomEvent("panelchange"));
  if (opts.write !== false) writeUrl();
}

// ---------------------------------------------------------------- collapsible panels

const filtersPanel = byId("filters-panel");
const detailsPanel = byId("details");
let detailsWanted = false; // desktop: the user's open/closed choice for the results strip

export function syncDetailsVisibility() {
  const open = isPhone() ? state.panel === "results" : detailsWanted && hasDetails();
  detailsPanel.hidden = !open;
  byId("show-details").hidden = isPhone() || open || !hasDetails();
  byId("show-details-label").textContent = state.places.length ? "Show details" : "Show area details";
  byId("hide-details").setAttribute("aria-expanded", String(open));
  byId("show-details").setAttribute("aria-expanded", String(open));
  mv.map.resize();
}

function setFiltersOpen(open: boolean, focus = false) {
  filtersPanel.hidden = !open;
  byId("show-filters").hidden = open;
  byId("hide-filters").setAttribute("aria-expanded", String(open));
  byId("show-filters").setAttribute("aria-expanded", String(open));
  document.body.classList.toggle("filters-hidden", !open);
  mv.map.resize();
  if (focus) (open ? byId("hide-filters") : byId("show-filters")).focus();
}

/** Laptops (under 1400 px): the chat column would leave the map a quarter of the screen, so
 *  opening the chat folds the side panel, and closing it brings the panel back. A panel the
 *  user folded themselves stays folded. */
let foldedForChat = false;
export function fitPanelsForChat(chatOpen: boolean) {
  if (isPhone()) return;
  if (chatOpen && !filtersPanel.hidden && window.innerWidth < 1400) {
    foldedForChat = true;
    setFiltersOpen(false);
  } else if (!chatOpen && foldedForChat) {
    foldedForChat = false;
    if (filtersPanel.hidden) setFiltersOpen(true);
  }
}

/** Something to show in the details panel: a selection, a clicked area or a clicked site. */
const hasDetails = () => state.places.length > 0 || !byId("site-details").hidden;

export function setDetailsOpen(open: boolean, focus = false) {
  detailsWanted = open && hasDetails();
  // Phones: a new selection opens the sheet on Results; closing goes back to Place.
  if (isPhone()) {
    if (detailsWanted) setPanel("results");
    else if (state.panel === "results" && !hasDetails()) setPanel("place");
  }
  syncDetailsVisibility();
  if (focus && !isPhone()) (detailsWanted ? byId("hide-details") : byId("show-details")).focus();
}

export function setupPanels() {
  for (const t of tabs) {
    t.addEventListener("click", () => setPanel(t.dataset.panel as Panel));
    t.addEventListener("keydown", (e) => {
      const vt = visibleTabs();
      const i = vt.indexOf(t);
      let next: HTMLButtonElement | undefined;
      if (e.key === "ArrowRight") next = vt[(i + 1) % vt.length];
      else if (e.key === "ArrowLeft") next = vt[(i - 1 + vt.length) % vt.length];
      else if (e.key === "Home") next = vt[0];
      else if (e.key === "End") next = vt[vt.length - 1];
      if (!next) return;
      e.preventDefault();
      setPanel(next.dataset.panel as Panel, { focus: true });
    });
  }
  phoneQuery.addEventListener("change", () => {
    setPanel(state.panel);
    mv.map.resize();
  });

  // Info buttons: a short help text stays in the DOM, shown on demand.
  document.querySelectorAll<HTMLButtonElement>("[data-info]").forEach((b) => {
    const target = byId(b.dataset.info!);
    b.setAttribute("aria-controls", target.id);
    b.addEventListener("click", () => {
      target.hidden = !target.hidden;
      b.setAttribute("aria-expanded", String(!target.hidden));
    });
  });
  byId("hide-filters").addEventListener("click", () => {
    foldedForChat = false;
    setFiltersOpen(false, true);
  });
  byId("show-filters").addEventListener("click", () => {
    foldedForChat = false;
    setFiltersOpen(true, true);
  });
  byId("hide-details").addEventListener("click", () => setDetailsOpen(false, true));
  byId("show-details").addEventListener("click", () => setDetailsOpen(true, true));

  const mapArea = document.querySelector<HTMLElement>(".map-area")!;
  setupPanelResize(
    mapArea,
    // 320 px keeps the map >= 75% of a 1440 px window; users can widen either side panel.
    [
      {
        panel: filtersPanel,
        cssVar: "--sidebar-w",
        side: "left",
        label: "Resize filters panel",
        min: 260,
        max: 560,
        fallback: 320,
      },
      {
        panel: byId("chat-panel"),
        cssVar: "--chat-w",
        side: "right",
        label: "Resize chat panel",
        min: 300,
        max: 560,
        fallback: Math.min(420, Math.max(320, Math.round(window.innerWidth * 0.28))),
      },
    ],
    () => mv.map.resize(),
  );
  setupDetailsResize(mapArea, detailsPanel, () => mv.map.resize());

  // Phones: the on-map legend starts folded so it does not cover the small map.
  if (isPhone()) byId("map-legend").removeAttribute("open");

  const LABELS_KEY = "gap-country-labels-off";
  const labelsToggle = byId("labels-toggle") as HTMLInputElement;
  try {
    if (localStorage.getItem(LABELS_KEY)) labelsToggle.checked = false;
  } catch {
    /* private mode */
  }
  mv.setLabelsVisible(labelsToggle.checked);
  labelsToggle.addEventListener("change", () => {
    mv.setLabelsVisible(labelsToggle.checked);
    try {
      if (labelsToggle.checked) localStorage.removeItem(LABELS_KEY);
      else localStorage.setItem(LABELS_KEY, "1");
    } catch {
      /* private mode */
    }
  });

  const HELP_KEY = "gap-map-help-dismissed";
  try {
    if (localStorage.getItem(HELP_KEY)) byId("map-help").hidden = true;
  } catch {
    /* private mode */
  }
  byId("dismiss-help").addEventListener("click", () => {
    byId("map-help").hidden = true;
    try {
      localStorage.setItem(HELP_KEY, "1");
    } catch {
      /* private mode */
    }
  });
}

export function setupMapControls() {
  // ---------------------------------------------------------------- map navigation controls

  // Accumulate rapid + / − clicks while an easeTo animation is in flight so two quick clicks zoom by 2.
  let zoomTarget: number | null = null;
  const stepZoom = (delta: number) => {
    const base = zoomTarget !== null && mv.map.isZooming() ? zoomTarget : mv.map.getZoom();
    zoomTarget = Math.max(mv.map.getMinZoom(), Math.min(mv.map.getMaxZoom(), base + delta));
    mv.map.zoomTo(zoomTarget);
  };
  mv.map.on("zoomend", () => {
    if (!mv.map.isZooming()) zoomTarget = null;
  });
  byId("zoom-in").addEventListener("click", () => stepZoom(1));
  byId("zoom-out").addEventListener("click", () => stepZoom(-1));
  // "World" (Reset to world view) is wired in main.ts: it also clears the selection.
  byId("map-copy-link").addEventListener("click", () => void copyLink("#map-copy-link .ctrl-label"));
  // Pan by an angle on the globe, not by pixels: on the globe, map.panBy(offset) is a silent no-op
  // whenever centre+offset falls off the sphere (zoomed out on a wide screen, so ← / → often
  // did nothing while ↑ / ↓ still worked).
  document.querySelectorAll<HTMLButtonElement>("[data-pan]").forEach((b) =>
    b.addEventListener("click", () => {
      const [x, y] = (b.dataset.pan ?? "0,0").split(",").map(Number);
      const map = mv.map;
      const c = map.getContainer();
      const center = map.getCenter();
      const latRad = (center.lat * Math.PI) / 180;
      // Globe radius in px (MapLibre scales the globe by 1/cos(lat) to match Mercator zoom).
      const radiusPx = (512 * 2 ** map.getZoom()) / (2 * Math.PI) / Math.max(Math.cos(latRad), 0.01);
      // Arc for 30% of the viewport, capped so a zoomed-out globe still turns a sensible step.
      const arc = (px: number) => Math.min((px / radiusPx) * (180 / Math.PI), 45);
      const dx = x * arc(c.clientWidth * 0.3); // screen-right, degrees of arc
      const dy = y * arc(c.clientHeight * 0.3); // screen-down, degrees of arc
      const bear = (map.getBearing() * Math.PI) / 180;
      const east = dx * Math.cos(bear) - dy * Math.sin(bear);
      const north = -dx * Math.sin(bear) - dy * Math.cos(bear);
      const dLng = Math.max(-90, Math.min(90, east / Math.max(Math.cos(latRad), 0.05)));
      const lat = Math.max(-85, Math.min(85, center.lat + north));
      map.easeTo({ center: [center.lng + dLng, lat] });
    }),
  );
}

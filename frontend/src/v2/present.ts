// Stories, saved views (bookmarks) and full-screen Presentation mode for /map (PT-1.1, PT-1.2).
import { byId, clear } from "../dom";
import { getIndicators } from "../api";
import { getSiteCounts } from "./api";
import { share } from "./format";
import type { V2Map } from "./map";
import { closeChat } from "./chat";
import { moveCamera, placeCache } from "./places";
import { copyText, releaseLine, releases, toast, update, view } from "./state";
import { h } from "./ui";
import { serializeUrl, type ViewState } from "./urlstate";

const STORAGE_KEY = "gdsc-saved-views";
const MAX_SAVED = 20;

export interface SavedView {
  id: string;
  title: string;
  note: string;
  place: string | null;
  layers: string[];
  lens: string | null;
  opacity: Record<string, number>;
  mode: "stack" | "overlap";
  at: [number, number, number] | null;
  site: string | null;
}

/** Curated 5-stop 30×30 board story matching the Home story teasers and Field Briefs. */
export const CURATED_STORY: SavedView[] = [
  {
    id: "story-global",
    title: "The 30×30 Reality Check",
    note: "Nearly 200 countries promised 30% ocean protection by 2030. On paper part of the ocean is designated, far less is confirmed strongly protected, and many key wildlife areas have almost no recorded protection.",
    place: null,
    layers: ["wdpa-mpa", "wdpa-oecm", "gaps"],
    lens: "gaps",
    opacity: {},
    mode: "stack",
    at: null,
    site: null,
  },
  {
    id: "story-dogger",
    title: "Dogger Bank · North Sea",
    note: "A flagship designated marine park where intensive bottom trawling still overlaps protected seabeds across four countries.",
    place: "iho:north-sea",
    layers: ["wdpa-mpa", "gfw", "ebsa"],
    lens: null,
    opacity: {},
    mode: "stack",
    at: null,
    site: null,
  },
  {
    id: "story-seychelles",
    title: "Seychelles · Blue Bond & 30%",
    note: "A debt-for-nature swap financed a national marine spatial plan covering 30% of waters — including large strictly protected zones.",
    place: "country:SYC",
    layers: ["wdpa-mpa", "mpatlas", "kba"],
    lens: null,
    opacity: {},
    mode: "stack",
    at: null,
    site: null,
  },
  {
    id: "story-sargasso",
    title: "Sargasso Sea · High Seas",
    note: "An ecologically unique floating rainforest in international waters — outside any single nation's jurisdiction, testing the new UN High Seas Treaty.",
    place: "iho:sargasso-sea",
    layers: ["ebsa", "wdpa-mpa", "gfw"],
    lens: null,
    opacity: {},
    mode: "stack",
    at: null,
    site: null,
  },
  {
    id: "story-torres",
    title: "Torres Strait · Shared Corridor",
    note: "A cross-border haven for dugongs and green turtles where Indigenous ranger co-management bridges national boundaries.",
    place: "country:AUS",
    layers: ["wdpa-mpa", "imma", "kba"],
    lens: null,
    opacity: {},
    mode: "stack",
    at: null,
    site: null,
  },
];

export function loadSavedViews(): SavedView[] {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw) as unknown;
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter((x): x is SavedView => !!x && typeof x === "object" && typeof (x as SavedView).title === "string")
      .slice(0, MAX_SAVED);
  } catch {
    return [];
  }
}

export function persistSavedViews(items: SavedView[]) {
  try {
    if (!items.length) localStorage.removeItem(STORAGE_KEY);
    else localStorage.setItem(STORAGE_KEY, JSON.stringify(items.slice(0, MAX_SAVED)));
  } catch {
    /* private mode */
  }
}

export function snapshotCurrentView(
  title: string,
  note: string,
  s: ViewState = view,
  camera?: [number, number, number] | null,
): SavedView {
  return {
    id: `sv-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 6)}`,
    title: title.trim() || "Saved map view",
    note: note.trim(),
    place: s.place,
    layers: [...s.layers],
    lens: s.lens,
    opacity: { ...s.opacity },
    mode: s.mode,
    at: camera ?? (s.at ? [...s.at] : null),
    site: s.site,
  };
}

export function viewUrlFor(v: SavedView): string {
  const s: ViewState = {
    page: "map",
    place: v.place,
    layers: v.layers,
    lens: v.lens,
    tab: "summary",
    at: v.at,
    site: v.site,
    opacity: v.opacity,
    mode: v.mode,
    view: null,
    plan: null,
    short: [],
    scope: null,
    case: null,
  };
  return `${location.origin}${serializeUrl(s)}`;
}

let mapRef: V2Map | null = null;
let saveFormOpen = false;
let presenting = false;
let activeDeck: { name: string; stops: SavedView[]; index: number } | null = null;

export function isPresenting(): boolean {
  return presenting;
}

function applySavedView(v: SavedView) {
  update({
    page: "map",
    place: v.place,
    layers: [...v.layers],
    lens: v.lens,
    opacity: { ...v.opacity },
    mode: v.mode,
    at: v.at ? [...v.at] : null,
    site: v.site,
  });
  // A saved view restores its exact camera, like Back/Forward (rule in places.ts / v2-app.md).
  // update() only re-frames on a place/site change and never reads `at`, so two views of the
  // same place (e.g. both "Whole ocean" at different zooms) left the map still on Next.
  // Called after update() so this request is the newest and wins over its "view" framing.
  if (v.at) void moveCamera({ at: v.at });
}

/** The first story stop's note with the live figures (GET /api/indicators, GET /api/gaps), never
 *  typed ones; until they load the stop shows its number-free note. */
let globalNote: string | null = null;
let globalNoteLoading = false;
function loadGlobalNote() {
  if (globalNote !== null || globalNoteLoading) return;
  globalNoteLoading = true;
  void Promise.all([getIndicators(["world"]).catch(() => null), getSiteCounts("world").catch(() => null)]).then(
    ([ind, counts]) => {
      globalNoteLoading = false;
      const des = ind?.indicators.find((x) => x.indicator === "pct_protected")?.value;
      const high = ind?.indicators.find((x) => x.indicator === "pct_highly_protected")?.value;
      const gaps = counts?.gap_count;
      if (typeof des !== "number" || typeof gaps !== "number") return;
      globalNote =
        `Nearly 200 countries promised 30% ocean protection by 2030. On paper ${share(des)} of the ocean is designated` +
        (typeof high === "number" ? `, ${share(high)} is confirmed fully or highly protected` : "") +
        `, and ${gaps.toLocaleString("en-GB")} key wildlife areas have almost no recorded protection.`;
      syncPresentHud();
    },
  );
}

function syncPresentHud() {
  const hud = document.getElementById("present-hud");
  if (!hud) return;
  hud.hidden = !presenting;
  if (!presenting) return;

  const eyebrow = byId("present-eyebrow");
  const titleEl = byId("present-title");
  const noteEl = byId("present-note");
  const metaEl = byId("present-meta");
  const prevBtn = byId<HTMLButtonElement>("present-prev");
  const nextBtn = byId<HTMLButtonElement>("present-next");
  const stepEl = byId("present-step");

  const rel = releaseLine(releases) ?? "Live public release";
  metaEl.textContent = `${rel} · Indicative global data only`;

  if (activeDeck && activeDeck.stops.length > 0) {
    const stop = activeDeck.stops[activeDeck.index];
    eyebrow.textContent = activeDeck.name;
    titleEl.textContent = stop.title;
    noteEl.textContent = stop.id === "story-global" ? (globalNote ?? stop.note) : stop.note;
    if (stop.id === "story-global") loadGlobalNote();
    noteEl.hidden = !stop.note;
    const multi = activeDeck.stops.length > 1;
    prevBtn.hidden = !multi;
    nextBtn.hidden = !multi;
    stepEl.hidden = !multi;
    if (multi) {
      stepEl.textContent = `${activeDeck.index + 1} / ${activeDeck.stops.length}`;
      prevBtn.disabled = activeDeck.index === 0;
      nextBtn.disabled = activeDeck.index === activeDeck.stops.length - 1;
    }
  } else {
    eyebrow.textContent = "Presentation view";
    const placeLabel = view.place ? (placeCache.get(view.place)?.name ?? view.place) : "Whole ocean";
    titleEl.textContent = placeLabel;
    noteEl.textContent = "";
    noteEl.hidden = true;
    prevBtn.hidden = true;
    nextBtn.hidden = true;
    stepEl.hidden = true;
  }
}

export function enterPresentation(deck?: { name: string; stops: SavedView[]; index?: number }) {
  if (view.page !== "map") update({ page: "map" });
  closeChat();
  presenting = true;
  if (deck && deck.stops.length > 0) {
    activeDeck = { name: deck.name, stops: deck.stops, index: deck.index ?? 0 };
    applySavedView(activeDeck.stops[activeDeck.index]);
  } else {
    activeDeck = null;
  }
  document.body.classList.add("is-presenting");
  document.getElementById("present-btn")?.setAttribute("aria-pressed", "true");
  syncPresentHud();
  requestAnimationFrame(() => mapRef?.mv.map.resize());
  setTimeout(() => mapRef?.mv.map.resize(), 220);
}

export function exitPresentation(focusTrigger = false) {
  if (!presenting) return;
  presenting = false;
  activeDeck = null;
  document.body.classList.remove("is-presenting");
  const btn = document.getElementById("present-btn");
  btn?.setAttribute("aria-pressed", "false");
  syncPresentHud();
  if (focusTrigger) btn?.focus();
  requestAnimationFrame(() => mapRef?.mv.map.resize());
  setTimeout(() => mapRef?.mv.map.resize(), 220);
}

export function stepPresentation(delta: number) {
  if (!presenting || !activeDeck) return;
  const next = activeDeck.index + delta;
  if (next < 0 || next >= activeDeck.stops.length) return;
  activeDeck.index = next;
  applySavedView(activeDeck.stops[activeDeck.index]);
  syncPresentHud();
}

export function renderViewsPanel() {
  const box = document.getElementById("views-body");
  if (!box) return;
  clear(box);

  // Curated 30x30 board story
  box.append(
    h(
      "div",
      { class: "story-row" },
      h(
        "div",
        { class: "story-row-info" },
        h("strong", { class: "story-row-title" }, "30×30 Story"),
        h("span", { class: "muted" }, `${CURATED_STORY.length} stops · board walkthrough`),
      ),
      h(
        "button",
        {
          type: "button",
          class: "btn btn-sm btn-soft",
          id: "present-story-btn",
          onclick: () => enterPresentation({ name: "30×30 Story", stops: CURATED_STORY, index: 0 }),
        },
        "Present",
      ),
    ),
  );

  // Inline save-current-view form
  if (saveFormOpen) {
    const defaultTitle = view.place ? (placeCache.get(view.place)?.name ?? view.place) : "Whole ocean";
    const titleInput = h("input", {
      type: "text",
      id: "save-view-title",
      class: "input input-sm",
      placeholder: "View title…",
      value: defaultTitle,
      maxlength: 80,
      required: true,
    }) as HTMLInputElement;
    const noteInput = h("input", {
      type: "text",
      id: "save-view-note",
      class: "input input-sm",
      placeholder: "Optional short note for presenters…",
      maxlength: 200,
    }) as HTMLInputElement;
    const form = h(
      "form",
      {
        class: "save-view-form",
        onsubmit: (e: Event) => {
          e.preventDefault();
          const c = mapRef?.mv.map.getCenter();
          const z = mapRef?.mv.map.getZoom();
          const cam: [number, number, number] | null =
            c && typeof z === "number"
              ? [Number(c.lng.toFixed(3)), Number(c.lat.toFixed(3)), Number(z.toFixed(2))]
              : null;
          const item = snapshotCurrentView(titleInput.value, noteInput.value, view, cam);
          const all = [item, ...loadSavedViews()];
          persistSavedViews(all);
          saveFormOpen = false;
          renderViewsPanel();
          toast(`Saved view "${item.title}"`);
        },
      },
      h("label", { class: "sr-only", for: "save-view-title" }, "View title"),
      titleInput,
      h("label", { class: "sr-only", for: "save-view-note" }, "Presenter note"),
      noteInput,
      h(
        "div",
        { class: "save-view-actions" },
        h("button", { type: "submit", class: "btn btn-sm btn-primary" }, "Save"),
        h(
          "button",
          {
            type: "button",
            class: "btn btn-sm",
            onclick: () => {
              saveFormOpen = false;
              renderViewsPanel();
            },
          },
          "Cancel",
        ),
      ),
    );
    box.append(form);
    requestAnimationFrame(() => titleInput.select());
  }

  // User's saved views
  const saved = loadSavedViews();
  if (saved.length > 0) {
    const list = h("ul", { class: "saved-views-list", "aria-label": "Your saved views" });
    for (const item of saved) {
      list.append(
        h(
          "li",
          { class: "saved-view-row" },
          h(
            "button",
            {
              type: "button",
              class: "saved-view-go",
              title: item.note || `Open ${item.title}`,
              onclick: () => {
                applySavedView(item);
                toast(`Opened "${item.title}"`);
              },
            },
            h("span", { class: "saved-view-title" }, item.title),
            item.note ? h("span", { class: "saved-view-note muted" }, item.note) : null,
          ),
          h(
            "span",
            { class: "saved-view-btns" },
            h(
              "button",
              {
                type: "button",
                class: "ico-btn",
                "aria-label": `Copy link to ${item.title}`,
                title: "Copy link",
                onclick: () => void copyText(viewUrlFor(item), `Link to "${item.title}" copied`),
              },
              "↗",
            ),
            h(
              "button",
              {
                type: "button",
                class: "ico-btn",
                "aria-label": `Remove ${item.title}`,
                title: "Remove",
                onclick: () => {
                  persistSavedViews(loadSavedViews().filter((x) => x.id !== item.id));
                  renderViewsPanel();
                  toast(`Removed "${item.title}"`);
                },
              },
              "×",
            ),
          ),
        ),
      );
    }
    box.append(list);
    box.append(
      h(
        "div",
        { class: "saved-views-foot" },
        h(
          "button",
          {
            type: "button",
            class: "btn btn-sm",
            id: "present-saved-btn",
            onclick: () => enterPresentation({ name: "Saved views", stops: loadSavedViews(), index: 0 }),
          },
          `Present ${saved.length} saved view${saved.length === 1 ? "" : "s"}`,
        ),
      ),
    );
  }
}

export function setupPresentation(map: V2Map) {
  mapRef = map;
  document.getElementById("present-btn")?.addEventListener("click", () => {
    if (presenting) exitPresentation(true);
    else enterPresentation();
  });
  document.getElementById("present-exit")?.addEventListener("click", () => exitPresentation(true));
  document.getElementById("present-prev")?.addEventListener("click", () => stepPresentation(-1));
  document.getElementById("present-next")?.addEventListener("click", () => stepPresentation(1));
  document.getElementById("present-print")?.addEventListener("click", () => window.print());
  document.getElementById("save-view-btn")?.addEventListener("click", () => {
    saveFormOpen = !saveFormOpen;
    renderViewsPanel();
  });

  document.addEventListener("keydown", (e) => {
    if (!presenting) return;
    const tag = (e.target as HTMLElement | null)?.tagName;
    if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;
    if (e.key === "Escape") {
      e.preventDefault();
      exitPresentation(true);
    } else if (e.key === "ArrowRight" || e.key === "PageDown") {
      e.preventDefault();
      stepPresentation(1);
    } else if (e.key === "ArrowLeft" || e.key === "PageUp") {
      e.preventDefault();
      stepPresentation(-1);
    }
  });

  document.addEventListener("v2release", () => {
    if (presenting) syncPresentHud();
  });

  renderViewsPanel();
}

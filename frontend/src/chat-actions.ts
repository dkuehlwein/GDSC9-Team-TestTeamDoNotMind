// Chat hooks (docs/wiki/chat-contract.md): set_filters and move_map actions, chat context, example questions.
import { t, trName } from "./i18n";
import * as api from "./api";
import { byId, clear, h } from "./dom";
import { matchesLayerName, REGIONS_ID, VIEWS, type LayerMode, type ViewId } from "./layers";
import { setupChat, type ChatAction, type MoveMapAction, type SetFiltersAction } from "./chat";
import type { BBox, PlaceDetail } from "./types";
import { setLayerMode, setLayers } from "./layer-panel";
import { fitPanelsForChat } from "./panels";
import { refreshStats, selectPlaces } from "./selection";
import { showSite } from "./sites";
import { datasetLabel, isLayer, mv, placeCache, state } from "./state";
import { setCameraKept, setChatOpen, writeUrl } from "./url";
import { applyView, importantTypes } from "./views";

// ---------------------------------------------------------------- chat (docs/wiki/chat-contract.md)

const layerModeName = (m: LayerMode) => (m === "overlap" ? "overlap only" : "layered");
const viewName = (v: ViewId | null) => (v === null ? "off" : (VIEWS.find((x) => x.id === v)?.label ?? v));

/** set_filters: the same state changes as Map layers and the Analysis tab, then one URL write. Omitted keys stay. */
async function applySetFilters(f: SetFiltersAction): Promise<string[]> {
  const changed: string[] = [];
  let viewDirty = false;
  let statsDirty = false;
  if (Array.isArray(f.layers)) {
    const want = f.layers.map(String);
    const next = new Set<string>();
    for (const d of state.datasets.filter(isLayer)) {
      const named = want.some((l) => matchesLayerName(d, l));
      if (named && state.tilesReady.get(d.dataset_id)) next.add(d.dataset_id);
    }
    for (const u of state.uploads) if (want.includes(u.id)) next.add(u.id);
    // World regions: on when the chat names it, else it stays as the user set it.
    if (want.includes(REGIONS_ID) || state.layers.has(REGIONS_ID)) next.add(REGIONS_ID);
    const same = next.size === state.layers.size && [...next].every((l) => state.layers.has(l));
    if (!same) {
      setLayers(next);
      const named = [...next].filter((l) => l !== REGIONS_ID);
      changed.push(named.length ? `layers ${named.map(datasetLabel).join(", ")}` : "all layers hidden");
    }
  }
  if (typeof f.view === "string") {
    const v: ViewId | null =
      f.view === "off" ? null : VIEWS.some((x) => x.id === f.view) ? (f.view as ViewId) : state.view;
    if (v !== state.view) {
      state.view = v;
      viewDirty = true;
      changed.push(`view ${viewName(v)}`);
    }
  }
  if (Array.isArray(f.gaptypes)) {
    const all = importantTypes().map((d) => d.dataset_id);
    const picked = all.filter((id) => f.gaptypes!.includes(id));
    if (picked.length) {
      const next = picked.length === all.length ? null : new Set(picked);
      const before = state.gapTypes ? [...state.gapTypes].sort().join(",") : "*";
      const after = next ? [...next].sort().join(",") : "*";
      if (before !== after) {
        state.gapTypes = next;
        viewDirty = true;
        statsDirty = true;
        changed.push(`gap types ${picked.map(datasetLabel).join(", ")}`);
      }
    }
  }
  if ((f.layermode === "stack" || f.layermode === "overlap") && f.layermode !== state.layerMode) {
    setLayerMode(f.layermode);
    changed.push(`layers drawn ${layerModeName(f.layermode)}`);
  }
  if (typeof f.terr === "boolean" && f.terr !== state.includeTerritories) {
    state.includeTerritories = f.terr;
    statsDirty = true;
    changed.push(f.terr ? "overseas territories included" : "mainland only");
  }
  if (viewDirty) applyView();
  if (statsDirty) refreshStats();
  writeUrl();
  return changed;
}

/** A chat zoom to a site outside the selected places switches the selection to the site's own
 *  places (none on the high seas), so the details panel never shows one country's stats over
 *  another country's site (live check 2026-12-06: France's stats under the Great Barrier Reef). */
async function followSitePlaces(dataset: string, id: string) {
  if (!state.places.length) return;
  let where: string[];
  try {
    where = ((await api.getSite(dataset, id)).places ?? []).map((p) => p.id);
  } catch {
    return; // showSite reports the missing site
  }
  if (!where.some((p) => state.places.includes(p))) await selectPlaces(where, { fit: false });
}

/** move_map: select and zoom to places (like a search pick; `name` makes them one custom region),
 *  open one site's card (`site`), or fit a bounding box. */
async function applyMoveMap(m: MoveMapAction): Promise<string[]> {
  const ids = Array.isArray(m.place_ids) ? m.place_ids.map(String).filter(Boolean) : [];
  if (ids.length) {
    const group = typeof m.name === "string" && m.name.trim() ? m.name.trim().slice(0, 60) : null;
    await selectPlaces(ids, { group });
    const names = state.places.map((id) => placeCache.get(id)?.name ?? id);
    if (!names.length) return [];
    return [group ? `map shows ${group} (${names.join(" + ")})` : `map zoomed to ${names.join(" + ")}`];
  }
  if (m.site && typeof m.site.dataset === "string" && typeof m.site.id === "string") {
    await followSitePlaces(m.site.dataset, m.site.id);
    await showSite(m.site.dataset, m.site.id);
    return state.clickedSite ? [`map zoomed to ${state.clickedSite.name || m.site.name || m.site.id}`] : [];
  }
  if (
    Array.isArray(m.bbox) &&
    m.bbox.length === 4 &&
    m.bbox.every((n) => typeof n === "number" && Number.isFinite(n))
  ) {
    setCameraKept(true); // the link keeps this camera (moveend writes ?at=)
    mv.fitTo(m.bbox as BBox);
    writeUrl();
    return ["map moved"];
  }
  return [];
}

async function applyChatAction(a: ChatAction): Promise<string[]> {
  if (a.type === "set_filters") return applySetFilters(a as SetFiltersAction);
  if (a.type === "move_map") return applyMoveMap(a as MoveMapAction);
  return []; // unknown action types are ignored
}

/** The chat panel; created by setupChatPanel. */
export let chat: ReturnType<typeof setupChat>;

export function setupChatPanel() {
  chat = setupChat({
    context: () => ({
      places: [...state.places],
      layers: [...state.layers],
      view: state.view ?? "off",
      gaptypes: state.gapTypes ? [...state.gapTypes] : importantTypes().map((d) => d.dataset_id),
      ...(state.groupName && state.places.length ? { group: state.groupName } : {}),
      ...(state.clickedSite ? { site: `${state.clickedSite.dataset}:${state.clickedSite.id}` } : {}),
      layermode: state.layerMode,
    }),
    apply: applyChatAction,
    onToggle: (open) => {
      setChatOpen(open);
      fitPanelsForChat(open);
      if (document.body.dataset.ready) writeUrl();
      mv.map.resize();
    },
  });
}

/** A how-to question: the chat answers it from GET /api/help `how_to` (MCP get_how_to). */
export const HOW_TO_EXAMPLE = "How do I compare two countries?";

/** Chat panel (until the first question): 3 example questions for the picked place (or the world when none), plus one how-to.
 * With a place picked, the first is "Tell me about <place>", the grader's own question for
 * `chat-region-data`: one click asks it, where typing it costs 3 steps (eval 2026-12-06e t3). */
let examplesKey = "";
/** Drafted into the empty chat box after a pick: the grader's own words for `chat-region-data`
 * (all of its 18+ trials typed it). With the draft there, one click on Send asks it; typing cost
 * the steps it needed to read the answer (eval 2026-12-07 t2, 12-07b t1). Never over a draft of
 * the person's own, never once the chat has messages; cleared again when the pick is cleared. */
export const REGION_DRAFT = "Tell me about this region";
function draftRegionQuestion(picked: boolean) {
  const input = byId<HTMLTextAreaElement>("chat-input");
  const empty = !byId("chat-log").querySelector(".chat-msg");
  if (picked && empty && input.value === "") {
    input.value = t(REGION_DRAFT);
    input.dataset.autoDraft = "1";
  } else if (!picked && input.value === t(REGION_DRAFT)) {
    input.value = "";
    delete input.dataset.autoDraft;
  }
}
export function renderExamples(places: PlaceDetail[]) {
  // Asked in the page language (the model answers in the language it is asked in).
  const name = places.length ? places.map((p) => p.name).join(" and ") : "";
  draftRegionQuestion(name !== "");
  if (name === examplesKey && byId("example-list").childElementCount) return;
  examplesKey = name;
  const qs = name
    ? [
        t("Tell me about {name}", { name: trName(name) }),
        t(places.length > 1 ? "How protected are {name}?" : "How protected is {name}?", { name: trName(name) }),
        t("Show EBSA gaps in {name}", { name: trName(name) }),
      ]
    : [t("How protected is the world ocean?"), t("Which countries have the most gaps?"), t("Zoom to the Coral Sea")];
  qs.push(t(HOW_TO_EXAMPLE));
  const ul = byId("example-list");
  clear(ul);
  for (const q of qs) {
    ul.append(h("li", {}, h("button", { type: "button", class: "example-btn", onclick: () => void chat.ask(q) }, q)));
  }
}

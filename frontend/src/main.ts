import "maplibre-gl/dist/maplibre-gl.css";
import "./style.css";
import "./details.css";
import * as api from "./api";
import { byId, h } from "./dom";
import { isRegionsName, matchesLayerName, REGIONS_ID, VIEWS, type ViewId } from "./layers";
import type { Dataset } from "./types";
import { chat, setupChatPanel } from "./chat-actions";
import { showWorldHeadline } from "./headline";
import { renderLayerList, setLayers, setupLayerPanel } from "./layer-panel";
import { renderLegend, renderMapLegend } from "./legend";
import { setPanel, setupMapControls, setupPanels } from "./panels";
import { setupSearch } from "./search";
import { selectPlaces } from "./selection";
import { clearSite, setupMapInteraction, showSite } from "./sites";
import { applyHelp, renderSources } from "./sources";
import { catOf, isLayer, listParam, mv, panelFrom, params, state } from "./state";
import { renderSelection } from "./stats";
import { setupDisplayMenu } from "./display";
import { setupDrawTool, setupUpload } from "./upload";
import { cameraFromUrl, chatOpenOnLoad, setCameraKept, setupUrlSync, writeUrl } from "./url";
import { drawViewOnMap, renderViews } from "./views";
import { setupLanguageMenu, translatePage } from "./i18n";

// ---------------------------------------------------------------- setup (same order as before the split, so listeners register in the same order)

// The page language first (?lang= or the saved choice; English does nothing), so every text
// written from here on is translated as it appears.
setupLanguageMenu();
translatePage();
setupUrlSync();
setupPanels();
setupMapControls();
setupSearch();
setupMapInteraction();
setupLayerPanel();
setupUpload();
setupDrawTool();
setupChatPanel();
setupDisplayMenu();
// Reset to world view: the world, with nothing picked. Before eval 12-06d it only moved the
// camera, so the header and search box still named the old place over a world map.
byId("zoom-world").addEventListener("click", () => {
  clearSite();
  if (state.places.length) void selectPlaces([]);
  else mv.showWorld();
});

// ---------------------------------------------------------------- boot

let lastRelease: string | undefined;
const panelParam = panelFrom(params.get("panel"));

async function boot() {
  if (chatOpenOnLoad()) chat.setOpen(true, { focus: false });
  const healthP = api.getHealth();
  const datasetsP = api.getDatasets().catch(() => [] as Dataset[]);
  void api
    .getCaveats()
    .then((c) => {
      state.caveatTexts = c;
      if (state.datasets.length) renderSources(lastRelease);
    })
    .catch(() => undefined);
  void api
    .getHelp()
    .then((hlp) => {
      state.help = hlp;
      applyHelp();
    })
    .catch(() => undefined);
  await mv.addBase();
  state.datasets = await datasetsP;
  if (!state.datasets.length)
    byId("sources-list").append(h("p", { class: "error" }, "Dataset information is unavailable right now."));

  // A calm first load. With no URL state at all, show only protected areas + gaps on,
  // not all five layers. An explicit ?layers= / ?cat= still wins.
  const freshStart =
    !params.has("place") && !params.has("layers") && !params.has("cat") && !params.has("panel") && !params.has("site");
  // Initial layers from the URL: ?layers= (dataset ids, layer ids or short names, any case), filtered by ?cat=.
  const layerParam = params.has("layers") ? listParam("layers") : null;
  const catParam = params.has("cat")
    ? listParam("cat").map((c) => (c === "should" ? "important" : c === "already" ? "protected" : c))
    : null;
  const wanted = new Set<string>();
  for (const d of state.datasets.filter(isLayer)) {
    const named = layerParam ? layerParam.some((l) => matchesLayerName(d, l)) : true;
    // Pressure (the fishing heatmap) covers the ocean, so it is on only when a link asks for it.
    const catOk = catParam
      ? catParam.includes(catOf(d))
      : freshStart
        ? catOf(d) === "protected"
        : catOf(d) !== "pressure" || layerParam !== null;
    if (named && catOk) wanted.add(d.dataset_id);
  }
  if (layerParam?.some(isRegionsName)) wanted.add(REGIONS_ID); // ?layers=world-regions
  state.layers = wanted;
  // Analysis view: ?view=gaps|well-protected|overlap|off. Default (also the old ?gaps=1 and the
  // retired ?view=gaps-share&gapshare=): the official gap view.
  const viewParam = params.get("view");
  state.view = viewParam === "off" ? null : VIEWS.some((v) => v.id === viewParam) ? (viewParam as ViewId) : "gaps";
  state.includeTerritories = params.get("terr") !== "0";
  state.includeDisputed = params.get("disp") === "1";
  api.setIncludeDisputed(state.includeDisputed);
  state.gapTypes = params.has("gaptypes") ? new Set(listParam("gaptypes")) : null;
  state.layerMode = params.get("layermode") === "overlap" ? "overlap" : "stack";
  state.openSources = new Set(listParam("source"));
  setPanel(panelParam ?? "place", { write: false });
  renderLayerList();
  renderViews();
  renderLegend();
  lastRelease = (await healthP)?.release;
  renderSources(lastRelease);
  // Dev/test mock (frontend/mock): synthetic data, so a screenshot can't pass for the real release.
  if (lastRelease?.startsWith("mock-"))
    document
      .querySelector(".brand")
      ?.append(h("span", { class: "mock-badge", title: `Mock data release ${lastRelease}` }, "Mock data"));

  await Promise.all(
    state.datasets.filter(isLayer).map(async (d) => {
      const ok = await mv.addDataset(d, wanted.has(d.dataset_id)).catch(() => false);
      state.tilesReady.set(d.dataset_id, ok);
    }),
  );
  // Overlap faces: above the data layers. Missing tiles leave both off.
  await mv.addOverlap().catch(() => false);
  mv.onOverlapChange = () => renderMapLegend();
  drawViewOnMap();
  renderViews();
  setLayers(new Set([...state.layers].filter((l) => state.tilesReady.get(l) || l === REGIONS_ID)));

  const initial = listParam("place");
  const siteParam = params.get("site");
  const headlineP = showWorldHeadline(); // on every load, not only the bare URL
  if (initial.length) await selectPlaces(initial, { group: params.get("group")?.trim().slice(0, 60) || null });
  else renderSelection(false);
  await headlineP;
  // Restore a clicked site from the URL (site=dataset:id).
  if (siteParam) {
    const i = siteParam.indexOf(":");
    if (i > 0) await showSite(siteParam.slice(0, i), siteParam.slice(i + 1));
  }
  // A shared camera (?at=lon,lat,zoom) wins over the place/site fit.
  const cam = cameraFromUrl();
  if (cam) {
    setCameraKept(!!(state.places.length || state.clickedSite));
    mv.map.jumpTo(cam);
  }
  if (panelParam) setPanel(panelParam, { write: false }); // an explicit ?panel= wins
  document.body.dataset.ready = "true";
  document.dispatchEvent(new CustomEvent("appready"));
  if (cam) writeUrl();
}

boot().catch((e) => {
  console.error(e);
  document.body.dataset.ready = "error";
});

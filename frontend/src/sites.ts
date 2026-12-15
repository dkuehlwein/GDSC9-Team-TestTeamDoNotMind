// Selected site card, map clicks and the Sites in view list.
import * as api from "./api";
import { append, byId, clear, h } from "./dom";
import { km2, pct } from "./format";
import { COLORS, GAP_LABEL, isGapShare, shortName, styleFor, WELL_PROTECTED_MIN_SHARE } from "./layers";
import { MapView, type FeatureHit } from "./mapview";
import { setDetailsOpen, syncDetailsVisibility } from "./panels";
import { findRegions } from "./search";
import type { SiteDetail } from "./types";
import { selectPlaces } from "./selection";
import { catOf, datasetById, datasetLabel, mv, pctLabel, placeCache, state } from "./state";
import { toast } from "./toast";
import { drawer } from "./upload";
import { setCameraKept, writeUrl } from "./url";

// ---------------------------------------------------------------- selected site(s): one card, however it was opened

/** One site on the card: from map-tile properties, enriched by GET /api/sites when it exists. */
interface SiteItem {
  dataset: string;
  id: string | null;
  name: string;
  props: Record<string, unknown>;
  detail?: SiteDetail;
}
/** The place under a map click (country, EEZ or sea), offered next to the card, never inside it. */
type ClickTarget = { place_id: string; name: string } | null;

let siteSeq = 0;

const siteIdOf = (p: Record<string, unknown>) => {
  const v = p.feature_id ?? p.site_id ?? p.id;
  return v === undefined || v === null || v === "" ? null : String(v);
};
const isUpload = (dataset: string) => state.uploads.some((u) => u.id === dataset);
const isImportant = (dataset: string) => {
  const d = datasetById(dataset);
  return !!d && catOf(d) === "important";
};

/** Open a site by dataset + id (gap list, ?site= link). Same card as a map click. */
export async function showSite(dataset: string, id: string) {
  const seq = ++siteSeq;
  try {
    const site = await api.getSite(dataset, id);
    if (seq !== siteSeq) return;
    setCameraKept(false); // the site sets the camera
    state.clickedSite = { dataset, id, name: site.name };
    mv.setSiteHighlight({ dataset, id });
    writeUrl();
    renderSiteCard(
      [{ dataset: site.dataset || dataset, id: site.id ?? id, name: site.name, props: {}, detail: site }],
      null,
    );
    if (site.bbox) mv.fitTo(site.bbox);
  } catch {
    if (seq === siteSeq) clearSite();
  }
}

/** Map click on one or more overlapping areas. */
function showFeatures(hits: FeatureHit[], target: ClickTarget) {
  const seq = ++siteSeq;
  const items: SiteItem[] = hits.slice(0, 6).map((hit) => ({
    dataset: hit.dataset,
    id: siteIdOf(hit.properties),
    name: String(hit.properties.name ?? "(unnamed area)"),
    props: hit.properties,
  }));
  const top = items[0];
  state.clickedSite =
    top && top.id && !isUpload(top.dataset) ? { dataset: top.dataset, id: top.id, name: top.name } : null;
  mv.setSiteHighlight(state.clickedSite);
  writeUrl();
  renderSiteCard(items, target);
  // Important sites have a server record (places, area, protected share): fetch and merge it.
  void Promise.all(
    items.map(async (it) => {
      if (!it.id || !isImportant(it.dataset)) return;
      try {
        it.detail = await api.getSite(it.dataset, it.id);
      } catch {
        /* tile properties only */
      }
    }),
  ).then(() => {
    if (seq === siteSeq) renderSiteCard(items, target);
  });
}

export function clearSite() {
  siteSeq++;
  if (state.clickedSite) {
    state.clickedSite = null;
    writeUrl();
  }
  mv.setSiteHighlight(null);
  byId("site-details").hidden = true;
  clear(byId("site-body"));
  if (!state.places.length) setDetailsOpen(false);
  else syncDetailsVisibility();
}

const FIELD_LABELS: [string, string][] = [
  ["designation", "Designation"],
  ["iucn_cat", "IUCN category"],
  ["status", "Status"],
  ["protection_level", "Protection level"],
  ["category", "Category"],
  ["valid_from", "Valid from"],
];

function protectionText(share: unknown, isGap: unknown): { text: string; gap: boolean } | null {
  const n = typeof share === "number" ? share : typeof share === "string" && share !== "" ? Number(share) : NaN;
  if (!Number.isFinite(n) && (isGap === undefined || isGap === null)) return null;
  const label = GAP_LABEL;
  const gap = isGapShare(share, isGap);
  if (!Number.isFinite(n)) return { text: gap ? label : "Some protection", gap };
  // GAP_LABEL already says "no overlap": add the share only when there is some (it once read
  // "Gap: no overlap (under 0.1% protected) (no overlap)").
  if (gap) return { text: n > 0 ? `${label}, ${pct(n)} covered` : label, gap };
  return { text: `${pct(n)} covered by protected areas`, gap };
}

/** Site card text for the MPAtlas level. Never "0%" or "not well protected" for a
 *  site MPAtlas has not assessed. */
function mpatlasText(d: SiteDetail): string {
  const share = d.highly_protected_share;
  const sh = typeof share === "number" ? pct(share) : null;
  switch (d.mpatlas_level) {
    case "well_protected":
      return `Well protected: ${sh} of the site fully or highly protected`;
    case "not_well_protected":
      return `Not well protected: ${sh} of the site fully or highly protected (under ${pctLabel(WELL_PROTECTED_MIN_SHARE)})`;
    case "partly_assessed":
      return `Partly assessed: ${sh} fully or highly protected; level known for ${pct(d.mpatlas_coverage ?? 0)} of the site`;
    default:
      return "Not assessed by MPAtlas";
  }
}

function siteArticle(it: SiteItem): HTMLElement {
  const p = it.props;
  const d = it.detail;
  const ds = datasetById(it.dataset);
  const up = state.uploads.find((u) => u.id === it.dataset);
  const facts = h("dl", { class: "fact-grid" });
  const fact = (label: string, v: unknown, cls = "") => {
    if (v === undefined || v === null || v === "") return;
    facts.append(h("div", { class: `fact${cls ? ` ${cls}` : ""}` }, h("dt", {}, label), h("dd", {}, String(v))));
  };
  fact("Dataset", ds ? `${shortName(ds)}: ${ds.title}` : up ? `Your upload: ${up.name}` : it.dataset, "fact-wide");
  for (const [k, label] of FIELD_LABELS) fact(label, (d as Record<string, unknown> | undefined)?.[k] ?? p[k]);
  const area = d?.area_km2 ?? (typeof p.area_km2 === "number" ? p.area_km2 : undefined);
  if (typeof area === "number") fact("Area", km2(area));
  const prot = protectionText(d?.protected_share ?? p.protected_share, d?.is_gap ?? p.is_gap);
  if (prot) fact("Protection", prot.text, prot.gap ? "gap-text" : "");
  else if (d?.kind === "protected")
    fact("Protection", "Is itself a protected area (gap check does not apply)", "fact-wide");
  if (d && isImportant(it.dataset) && "mpatlas_level" in d) fact("MPAtlas level", mpatlasText(d), "fact-wide");
  if (up) {
    for (const [k, v] of Object.entries(p).slice(0, 10)) {
      if (["name", "dataset"].includes(k) || typeof v === "object") continue;
      fact(k, v);
    }
  }
  const places = d?.places ?? [];
  // "In": the places the site lies in, as one more field of the grid (it was an orphan line under it).
  if (places.length)
    facts.append(
      h(
        "div",
        { class: "fact fact-wide site-places" },
        h("dt", {}, "In"),
        h(
          "dd",
          {},
          ...places.flatMap((pl, i) => [
            i ? ", " : "",
            h(
              "button",
              {
                type: "button",
                class: "link-btn",
                onclick: () => {
                  clearSite();
                  void selectPlaces([pl.id]);
                },
              },
              pl.name,
            ),
          ]),
        ),
      ),
    );
  return h(
    "article",
    { class: "site-card", "data-dataset": it.dataset },
    h("h4", {}, it.name || "(unnamed area)"),
    facts,
  );
}

function renderSiteCard(items: SiteItem[], target: ClickTarget) {
  const box = byId("site-body");
  clear(box);
  byId("site-heading").textContent = items.length > 1 ? `${items.length} overlapping areas here` : "Selected area";
  const targetAlreadyListed =
    !!target && items.some((it) => it.detail?.places?.some((pl) => pl.id === target.place_id));
  append(
    box,
    h("div", { class: "site-cards" }, ...items.map(siteArticle)),
    h(
      "div",
      { class: "site-actions" },
      target && !targetAlreadyListed
        ? h(
            "button",
            {
              type: "button",
              class: "btn btn-small",
              onclick: () => {
                clearSite();
                const ids = state.multi ? [...state.places, target.place_id] : [target.place_id];
                void selectPlaces(ids, { fit: !state.multi });
              },
            },
            `Show stats for ${target.name}`,
          )
        : null,
      h("button", { type: "button", class: "btn btn-small", onclick: clearSite }, "Close"),
    ),
  );
  byId("site-details").hidden = false;
  setDetailsOpen(true);
  byId("site-details").scrollIntoView({ block: "nearest", behavior: "smooth" });
}

async function clickTarget(
  base: ReturnType<MapView["baseFeatureAt"]>,
): Promise<{ place_id: string; name: string; land?: boolean; eez?: { place_id: string; name: string } } | null> {
  if (base.land?.iso3)
    return { place_id: `country:${base.land.iso3}`, name: String(base.land.name ?? base.land.iso3), land: true };
  if (base.eez?.country_id) {
    const cid = String(base.eez.country_id);
    return {
      place_id: cid,
      name: placeCache.get(cid)?.name ?? cid,
      eez: { place_id: String(base.eez.place_id), name: String(base.eez.name) },
    };
  }
  if (base.unit?.iho_sea) {
    const sea = String(base.unit.iho_sea);
    const r = await findRegions(sea, 3).catch(() => []);
    const hit = r.find((p) => p.name === sea) ?? r[0];
    if (hit) {
      placeCache.set(hit.place_id, { ...hit });
      return { place_id: hit.place_id, name: hit.name };
    }
  }
  return null;
}

// A "Sites in view" list that updates as the map moves.
function sivSwatch(datasetId: string): HTMLElement {
  const ds = datasetById(datasetId);
  const color = ds ? (styleFor(ds).legend[0]?.color ?? COLORS.importantProtected) : COLORS.upload;
  return h("span", { class: "swatch row-swatch", style: `background:${color}`, "aria-hidden": "true" });
}

function renderSitesInView() {
  const box = byId("sites-in-view-block");
  const wasOpen = (document.getElementById("sites-in-view") as HTMLDetailsElement | null)?.open ?? false;
  clear(box);
  const hits = mv.sitesInView(50);
  if (!hits.length) return;
  const list = h("ul", { class: "siv-list row-grid", "aria-label": "Sites in view" });
  for (const hit of hits) {
    const name = String(hit.properties.name ?? "(unnamed area)");
    const id = siteIdOf(hit.properties);
    list.append(
      h(
        "li",
        { class: "siv-row", "data-dataset": hit.dataset },
        h(
          "button",
          {
            type: "button",
            class: "siv-btn",
            onclick: () => {
              if (id && isImportant(hit.dataset)) void showSite(hit.dataset, id);
              else showFeatures([hit], null);
            },
          },
          h(
            "span",
            { class: "siv-name", title: name },
            sivSwatch(hit.dataset),
            h("span", { class: "siv-title" }, name),
          ),
          h("span", { class: "siv-meta" }, datasetLabel(hit.dataset)),
        ),
      ),
    );
  }
  const det = h(
    "details",
    { class: "siv-section", id: "sites-in-view", name: "details-sub", open: wasOpen ? "" : undefined },
    h("summary", {}, h("span", {}, `Sites in view (${hits.length}${hits.length >= 50 ? "+" : ""})`)),
    list,
  );
  box.append(det);
}
let sivTimer: ReturnType<typeof setTimeout> | undefined;
/** Layers or gap filters changed: rebuild the list once the map has drawn the new state, so it
 *  only ever names sites that are actually on the map. */
export function refreshSitesInView() {
  clearTimeout(sivTimer);
  if (!byId("sites-in-view-block").childElementCount && !state.layers.size) return;
  mv.map.once("idle", renderSitesInView);
  mv.map.triggerRepaint();
}

export function setupMapInteraction() {
  // ---------------------------------------------------------------- map clicks

  mv.map.on("click", async (e) => {
    if (drawer.active) return; // the draw tool owns map clicks while drawing
    const additive = state.multi || (e.originalEvent as MouseEvent).shiftKey;
    const hits = mv.dataFeaturesAt(e.point);
    const base = mv.baseFeatureAt(e.point);
    const target = await clickTarget(base);
    if (hits.length && (!additive || !target)) {
      showFeatures(hits, target);
      return;
    }
    clearSite();
    if (!target) return;
    if (additive && state.places.includes(target.place_id)) {
      toast(`${target.name} is already selected`);
      return;
    }
    if (target.eez) state.clickedEez = target.eez;
    const ids = additive ? [...state.places, target.place_id] : [target.place_id];
    selectPlaces(ids, { keepClicked: !!target.eez, fit: !additive, landName: target.land ? target.name : undefined });
  });
  mv.map.on("mousemove", (e) => {
    const hit = mv.dataFeaturesAt(e.point).length || mv.baseFeatureAt(e.point).eez || mv.baseFeatureAt(e.point).land;
    mv.map.getCanvas().style.cursor = hit ? "pointer" : "";
  });
  mv.map.on("moveend", () => {
    clearTimeout(sivTimer);
    sivTimer = setTimeout(renderSitesInView, 120);
  });
}

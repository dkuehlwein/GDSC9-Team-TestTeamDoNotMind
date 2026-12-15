// Details drawer under the map: Summary (v1 headline numbers from /api/indicators, same as v1),
// Full context (three cards from /api/v2/context, no composite score) and Key habitats & sites
// (v1 gap sites + seamounts and vents from /api/v2/deep-sea). Also the drawn-area result.
import * as api from "../api";
import { citeAs } from "../cite";
import { tr } from "../i18n";
import { byId, clear } from "../dom";
import {
  disputedNote,
  INDICATOR_HELP,
  indicatorValue,
  mpaOecmSub,
  mpatlasGroupsSub,
  pressureLevel,
  pressureSub,
} from "../format";
import type { GapsResponse, IndicatorResult, PlaceDetail, SiteLevels } from "../types";
import {
  getBriefs,
  getContext,
  getCompare,
  getDeepSea,
  getDrivers,
  getEvidenceFindings,
  getProgress,
  getSpecies,
  type BriefRef,
  type Card,
  type ContextResponse,
  type DeepSeaResponse,
  type DeepSeaRow,
  type DriversResponse,
  type Metric,
  type Target30,
  type SpeciesResponse,
} from "./api";
import { progressChart } from "./progress-chart";
import { confirmedUnresolved, protectionLadder } from "./ladder";
import { activeArea, areaState, clearDrawnAndReset, exportDrawnGeoJson, renderAreaResult } from "./area";
import { renderKnownForLine, renderWildlifeSection, renderWildlifeSummaryCard } from "./species";
import {
  compact,
  statusLabel,
  csvRow,
  fishingRate,
  isEstimate,
  isMissing,
  km2,
  metricParts,
  metricValue,
  plainUnit,
  percentileText,
  plainMetric,
  share,
  splitFeatured,
  statusHelp,
  strictSentences,
  strictShares,
  wgiPos,
} from "./format";
import { HIGH_SEAS_GOVERNANCE, PILLAR_NAMES } from "./pillars";
import {
  DRAWN_ID,
  fetchSiteDetail,
  placeCache,
  placeDetail,
  plainKind,
  sitePreviewCache,
  type SitePreview,
} from "./places";
import { clueButton } from "./caseslot";
import { shortlistButton, siteKey } from "./shortlist";
import { noteRelease, releases, update, view } from "./state";
import { bar, disclosure, download, emptyBox, errorBox, h, loading, methodsButton, statusPill } from "./ui";
import {
  cardList,
  LIST_FIRST,
  foldSection,
  metricRow,
  section,
  setFootNotes,
  showOnMapButton,
  siteCard,
  statCard,
  statGrid,
} from "./panel";
import type { Tab } from "./urlstate";

let seq = 0;
const placeName = () => (view.place ? placeCache.get(view.place)?.name : null);

export function setupDetails() {
  for (const t of document.querySelectorAll<HTMLButtonElement>("[data-tab]"))
    t.addEventListener("click", () => update({ tab: t.dataset.tab as Tab }));
  // Arrow keys move between tabs (WAI-ARIA tabs pattern).
  byId("details").addEventListener("keydown", (e) => {
    const t = e.target as HTMLElement;
    if (t.getAttribute("role") !== "tab" || !["ArrowLeft", "ArrowRight"].includes(e.key)) return;
    const tabs = [...document.querySelectorAll<HTMLButtonElement>("[data-tab]")];
    const i = tabs.indexOf(t as HTMLButtonElement);
    const next = tabs[(i + (e.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length];
    next.focus();
    update({ tab: next.dataset.tab as Tab });
  });
  byId("csv-btn").addEventListener("click", () => void downloadCsv());
  document.getElementById("print-btn")?.addEventListener("click", () => window.print());
  byId("place-clear-btn").addEventListener("click", () => update({ place: null, site: null, at: null }));
  byId("details-toggle").addEventListener("click", () => {
    const d = byId("details");
    // On the whole ocean the open panel folds back to its one-line strip (UX review 2026-12-14).
    if (!d.hidden && isWorldView() && worldDetailsOpen()) {
      setWorldDetailsOpen(false);
      syncDetailsMode();
      return;
    }
    d.hidden = !d.hidden;
    byId("details-toggle").textContent = d.hidden
      ? `Show ${byId("place-name").textContent} details`
      : "Hide area details";
    byId("details-toggle").setAttribute("aria-expanded", String(!d.hidden));
    document.dispatchEvent(new CustomEvent("v2resize"));
  });
  byId("details-expand").addEventListener("click", () => {
    setWorldDetailsOpen(true);
    syncDetailsMode();
    byId("details-body").focus({ preventScroll: true });
  });
}

// ---------------------------------------------------------------- strip vs open panel
// UX review 2026-12-14 ("the map dominates the screen; details are a single summary
// strip until you pick a place"): with nothing selected the panel is one header row; a place,
// site or drawn area opens it. Opening it on the whole ocean is remembered in this browser.
const WORLD_DETAILS_KEY = "gap-v2-world-details";

const isWorldView = () => !view.place && !view.site;

function worldDetailsOpen(): boolean {
  try {
    return localStorage.getItem(WORLD_DETAILS_KEY) === "open";
  } catch {
    return false;
  }
}

function setWorldDetailsOpen(open: boolean) {
  try {
    if (open) localStorage.setItem(WORLD_DETAILS_KEY, "open");
    else localStorage.removeItem(WORLD_DETAILS_KEY);
  } catch {
    /* private mode */
  }
}

/** Strip on the whole ocean (unless the user opened it), the full panel otherwise. */
export function syncDetailsMode() {
  const d = byId("details");
  const strip = isWorldView() && !worldDetailsOpen();
  const was = d.classList.contains("is-strip");
  d.classList.toggle("is-strip", strip);
  byId("details-expand").hidden = !strip;
  byId("details-expand").setAttribute("aria-expanded", String(!strip));
  byId("details-strip-hint").hidden = !strip;
  const toggle = byId("details-toggle");
  if (!d.hidden) {
    toggle.textContent = isWorldView() && !strip ? "Fold area details" : "Hide area details";
    toggle.setAttribute("aria-expanded", "true");
  }
  if (was !== strip) document.dispatchEvent(new CustomEvent("v2resize"));
}

export function openDetails() {
  syncDetailsMode();
  const d = byId("details");
  if (d.hidden) {
    d.hidden = false;
    byId("details-toggle").textContent = "Hide area details";
    byId("details-toggle").setAttribute("aria-expanded", "true");
    document.dispatchEvent(new CustomEvent("v2resize"));
  }
  const scroller = d.querySelector<HTMLElement>(".details-scroll");
  if (scroller) scroller.scrollTop = 0;
}

function renderBreadcrumb(
  place: PlaceDetail | null,
  placeId: string,
  site: { name: string } | null,
  isDrawn: boolean,
  drawnName?: string,
  parentPlace?: PlaceDetail | null,
) {
  const nav = document.getElementById("place-breadcrumb");
  if (!nav) return;
  clear(nav);
  if (!isDrawn && placeId === "world" && !site) {
    nav.hidden = true;
    return;
  }
  nav.hidden = false;
  const list = h("ol", { class: "breadcrumb-list" });
  const sep = () => h("span", { class: "breadcrumb-sep", "aria-hidden": "true" }, "›");
  list.append(
    h(
      "li",
      {},
      h(
        "button",
        {
          type: "button",
          class: "breadcrumb-link",
          onclick: () => update({ place: null, site: null, at: null }),
        },
        "World",
      ),
    ),
  );
  if (isDrawn) {
    list.append(
      h(
        "li",
        {},
        sep(),
        h("span", { class: "breadcrumb-cur", "aria-current": "location" }, drawnName ?? "Your drawn area"),
      ),
    );
  } else {
    if (parentPlace && parentPlace.place_id !== placeId) {
      list.append(
        h(
          "li",
          {},
          sep(),
          h(
            "button",
            {
              type: "button",
              class: "breadcrumb-link",
              onclick: () => update({ place: parentPlace.place_id, site: null, at: null }),
            },
            parentPlace.name,
          ),
        ),
      );
    }
    if (placeId !== "world") {
      const label = place?.name ?? placeId;
      list.append(
        h(
          "li",
          {},
          sep(),
          site
            ? h(
                "button",
                {
                  type: "button",
                  class: "breadcrumb-link",
                  onclick: () => update({ site: null, at: null }),
                },
                label,
              )
            : h("span", { class: "breadcrumb-cur", "aria-current": "location" }, label),
        ),
      );
    }
    if (site) {
      list.append(h("li", {}, sep(), h("span", { class: "breadcrumb-cur", "aria-current": "location" }, site.name)));
    }
  }
  nav.append(list);
}

export async function renderDetails() {
  const my = ++seq;
  syncDetailsMode();
  for (const t of document.querySelectorAll<HTMLButtonElement>("[data-tab]")) {
    const on = t.dataset.tab === view.tab;
    t.setAttribute("aria-selected", String(on));
    t.tabIndex = on ? 0 : -1;
  }
  const body = byId("details-body");
  body.setAttribute("aria-labelledby", `tab-${view.tab}`);
  const nameEl = byId("place-name");
  const meta = byId("place-meta");
  const placeClearBtn = document.getElementById("place-clear-btn");
  const tabsEl = document.querySelector<HTMLElement>("#details .tabs");
  const drawnActionsEl = document.getElementById("drawn-head-actions");
  clear(meta);
  setFootNotes([]);
  if (placeClearBtn) placeClearBtn.hidden = !view.place || view.place === DRAWN_ID;
  if (view.place === DRAWN_ID) {
    if (tabsEl) tabsEl.hidden = true;
    if (drawnActionsEl) {
      clear(drawnActionsEl);
      drawnActionsEl.hidden = !areaState.fc;
      if (areaState.fc) {
        drawnActionsEl.append(
          h(
            "button",
            {
              type: "button",
              class: "btn btn-sm btn-primary",
              id: "drawn-export-btn",
              onclick: () => exportDrawnGeoJson(),
            },
            "Export GeoJSON",
          ),
          h(
            "button",
            {
              type: "button",
              class: "btn btn-sm",
              id: "drawn-clear-head-btn",
              onclick: () => clearDrawnAndReset(),
            },
            "Clear drawn area",
          ),
        );
      }
    }
    openDetails();
    const drawnName = activeArea()?.name ?? "Your drawn area";
    nameEl.textContent = drawnName;
    renderBreadcrumb(null, DRAWN_ID, null, true, drawnName);
    meta.append(
      h("span", { class: "pill pill-approx" }, "Approximate"),
      " Drawn on the map, analysed on a 0.1° sea grid",
    );
    clear(body);
    renderAreaResult(body);
    return;
  }
  if (tabsEl) tabsEl.hidden = false;
  if (drawnActionsEl) {
    drawnActionsEl.hidden = true;
    clear(drawnActionsEl);
  }
  const id = view.place ?? "world";
  const siteParam = view.site;
  const [p, apiSite] = await Promise.all([
    placeDetail(id),
    siteParam ? fetchSiteDetail(siteParam) : Promise.resolve(null),
  ]);
  if (my !== seq) return;
  const resolvedSite = mergeSiteInfo(siteParam, apiSite, siteParam ? sitePreviewCache.get(siteParam) : undefined);
  const parentId = p?.parent_ids?.find((pid) => pid && pid !== "world" && pid !== id) ?? null;
  const parentPlace = parentId ? await placeDetail(parentId).catch(() => null) : null;
  if (my !== seq) return;
  renderBreadcrumb(p, id, resolvedSite, false, undefined, parentPlace);

  if (resolvedSite) {
    nameEl.textContent = resolvedSite.name;
    meta.append(
      [
        SITE_KIND_LABELS[resolvedSite.dataset] ?? resolvedSite.dataset.toUpperCase(),
        resolvedSite.area_km2 ? km2(resolvedSite.area_km2) : null,
        p && id !== "world" ? `in ${p.name}` : null,
      ]
        .filter(Boolean)
        .join(" · "),
    );
    if (drawnActionsEl) {
      clear(drawnActionsEl);
      drawnActionsEl.hidden = false;
      if (SHORTLIST_SITE_DATASETS.has(resolvedSite.dataset)) {
        const sk = siteKey(resolvedSite.dataset, resolvedSite.id);
        if (sk) drawnActionsEl.append(shortlistButton(sk, resolvedSite.name));
      }
      drawnActionsEl.append(
        h(
          "button",
          {
            type: "button",
            class: "btn btn-sm",
            id: "site-view-place-btn",
            onclick: () => update({ site: null, at: null }),
          },
          p && id !== "world" ? `View all of ${p.name} →` : "Back to whole ocean →",
        ),
      );
    }
  } else {
    nameEl.textContent = p?.name ?? (id === "world" ? "Whole ocean" : id);
    meta.append(
      [plainKind(p?.kind ?? id.split(":")[0]), p?.area_km2 ? km2(p.area_km2) : null].filter(Boolean).join(" · "),
    );
    if (!p && view.place) meta.append(h("span", { class: "pill pill-not-assessed" }, "Place not found"));
  }
  clear(body);
  body.append(loading());
  const evPromise = loadEvidenceBanner(id, p);
  // A Field Brief or local findings lead the panel; "global data only" is a muted line at the end.
  const placeBanner = (b: HTMLElement | null) => {
    if (!b) return;
    if (b.classList.contains("is-quiet")) body.append(b);
    else body.prepend(b);
  };
  try {
    // One scope rule for every panel (docs/wiki/architecture.md "Scope rule"): with a site
    // selected, site figures are the site's own and the place sits in a folded section
    // "<place> as a whole"; without one, everything is the place.
    if (view.tab === "summary") await renderSummary(body, id, p, () => my === seq, resolvedSite);
    else if (view.tab === "context") await renderContext(body, id, () => my === seq, resolvedSite, p);
    else await renderSites(body, id, p, () => my === seq, resolvedSite);
    if (my !== seq) return;
    const banner = await evPromise;
    if (my === seq) placeBanner(banner);
  } catch (e) {
    if (my !== seq) return;
    clear(body);
    if (resolvedSite && view.tab === "summary") body.append(siteFigures(resolvedSite, id));
    body.append(errorBox(`Could not load this: ${(e as Error).message}`));
    const banner = await evPromise.catch(() => null);
    if (my === seq) placeBanner(banner);
  }
}

const SHORTLIST_SITE_DATASETS = new Set(["ebsa", "imma", "kba", "isra"]);
const SITE_KIND_LABELS: Record<string, string> = {
  kba: "Key Biodiversity Area (KBA)",
  ebsa: "Ecologically Significant Area (EBSA)",
  imma: "Marine Mammal Habitat (IMMA)",
  isra: "Shark & Ray Area (ISRA)",
  "wdpa-mpa": "Marine Protected Area (WDPA)",
  "wdpa-oecm": "Other Conserved Area (OECM)",
  seamounts: "Underwater mountain (seamount)",
  vents: "Deep-sea hot spring (vent)",
};

function mergeSiteInfo(
  siteParam: string | null,
  apiSite: Awaited<ReturnType<typeof fetchSiteDetail>>,
  preview?: SitePreview,
): SitePreview | null {
  if (!siteParam) return null;
  if (!apiSite && !preview) return null;
  return {
    key: siteParam,
    dataset: apiSite?.dataset ?? preview?.dataset ?? "",
    id: apiSite?.id ?? preview?.id ?? siteParam,
    name: apiSite?.name ?? preview?.name ?? siteParam,
    kind: apiSite?.kind ?? preview?.kind ?? null,
    area_km2: apiSite?.area_km2 ?? preview?.area_km2 ?? null,
    protected_share: apiSite?.protected_share ?? preview?.protected_share ?? null,
    is_gap: apiSite?.is_gap ?? preview?.is_gap ?? null,
    highly_protected_share: apiSite?.highly_protected_share ?? preview?.highly_protected_share ?? null,
    mpatlas_level: apiSite?.mpatlas_level ?? preview?.mpatlas_level ?? null,
    fishing_intensity: apiSite?.fishing_intensity ?? preview?.fishing_intensity ?? null,
    fishing_hours: apiSite?.fishing_hours ?? preview?.fishing_hours ?? null,
    in_mining_claim: apiSite?.in_mining_claim ?? preview?.in_mining_claim ?? null,
    mining_types: apiSite?.mining_types ?? preview?.mining_types ?? null,
    depth_m: apiSite?.depth_m ?? preview?.depth_m ?? null,
    peak_depth_m: apiSite?.peak_depth_m ?? preview?.peak_depth_m ?? null,
    active: apiSite?.active ?? preview?.active ?? null,
    bbox: apiSite?.bbox ?? preview?.bbox ?? null,
    places: apiSite?.places?.length ? apiSite.places : (preview?.places ?? []),
    governanceNote: preview?.governanceNote ?? null,
  };
}

function mpatlasSiteText(s: SitePreview): { val: string; sub: string; pill?: HTMLElement } {
  const hp = typeof s.highly_protected_share === "number" ? share(s.highly_protected_share) : null;
  switch (s.mpatlas_level) {
    case "well_protected":
      return { val: hp ?? "Well protected", sub: "Confirmed fully or highly protected (MPAtlas)" };
    case "not_well_protected":
      return { val: hp ?? "Low", sub: "Under 30% confirmed fully or highly protected (MPAtlas)" };
    case "partly_assessed":
      return { val: hp ?? "Partly assessed", sub: "Partially assessed by MPAtlas" };
    default:
      return {
        val: "Not assessed",
        pill: statusPill("not_assessed"),
        sub: "MPAtlas has no protection level for this site",
      };
  }
}

/** The plain name of the place around a selected site, never a raw id. */
function regionName(place: PlaceDetail | null, placeId: string): string {
  if (placeId === "world") return "Whole ocean";
  return place?.name ?? "Surrounding area";
}

/** The place around a selected site, folded under "<place> as a whole". The only spot that says
 *  "surrounding region", so a site figure and a place figure are never mixed up. */
function placeFold(
  site: SitePreview,
  place: PlaceDetail | null,
  placeId: string,
  open: boolean,
  note: string,
  ...children: (Node | null)[]
): HTMLElement {
  const name = regionName(place, placeId);
  return foldSection(
    placeId === "world" ? "The whole ocean" : `${name} as a whole`,
    {
      open,
      note: `The surrounding region of ${site.name}. ${note}`,
      attrs: { "data-scope": "region", id: "place-fold" },
    },
    ...children,
  );
}

const meters = (m: number) => `${Math.round(m).toLocaleString("en-GB")} m`;

/** A selected site's own key figures, in the same cards as a place's. */
function siteFigures(s: SitePreview, placeId: string): HTMLElement {
  const isProtected = s.kind === "protected" || s.dataset === "wdpa-mpa" || s.dataset === "wdpa-oecm";
  const protCard = (() => {
    if (isProtected)
      return statCard({
        title: "Site protection",
        value: "Designated",
        extra: [statusPill("available", "Protected / conserved area")],
        sub: "This site is itself a designated MPA or OECM.",
      });
    const ps = s.protected_share;
    if (isMissing(ps))
      return statCard({
        title: "Site protection",
        value: "Not measured",
        missing: true,
        extra: [statusPill("not_assessed")],
        sub: "Share inside designated MPAs and OECMs",
      });
    const isGap = (ps as number) < 0.001 || s.is_gap === true;
    return statCard({
      title: "Site protection",
      value: share(ps as number),
      level: isGap ? "Gap" : null,
      levelTone: isGap ? "bad" : null,
      extra: isGap
        ? []
        : [bar((ps as number) * 100, { label: `${share(ps as number)} of this site protected`, tone: "goal" })],
      sub: isGap ? "Under 0.1% inside designated MPAs or OECMs" : "Share inside designated MPAs and OECMs",
    });
  })();

  const strict = mpatlasSiteText(s);
  const strictCard = statCard({
    title: "Strictly protected",
    value: strict.val,
    missing: !!strict.pill,
    extra: strict.pill ? [strict.pill] : [],
    sub: strict.sub,
  });

  const sizeCard = statCard({
    title: "Size & type",
    value: s.area_km2 ? km2(s.area_km2) : "Not measured",
    missing: !s.area_km2,
    level: s.in_mining_claim === true ? "Mining claim" : null,
    levelTone: s.in_mining_claim === true ? "warn" : null,
    sub: SITE_KIND_LABELS[s.dataset] ?? s.dataset.toUpperCase(),
  });

  const isDeepNoFish = (s.dataset === "seamounts" || s.dataset === "vents") && isMissing(s.fishing_intensity);
  const depth = s.peak_depth_m || s.depth_m;
  const fourthCard = isDeepNoFish
    ? statCard({
        title: "Depth & activity",
        value: depth ? meters(depth) : "Not measured",
        missing: !depth,
        sub:
          s.dataset === "vents" && s.active !== null && s.active !== undefined
            ? s.active
              ? "Active hydrothermal vent field"
              : "Inactive hydrothermal vent field"
            : "Depth below sea surface",
      })
    : statCard({
        title: "Tracked fishing",
        value: !isMissing(s.fishing_intensity) ? fishingRate(Number(s.fishing_intensity)) : "Not measured",
        missing: isMissing(s.fishing_intensity),
        sub: !isMissing(s.fishing_hours)
          ? `${compact(Number(s.fishing_hours))} AIS fishing hours a year in the site, 2020–2024`
          : "AIS-tracked industrial fishing, 2020–2024",
        help: INDICATOR_HELP.pressure_level,
      });

  // The site's own wildlife (site_id), never the surrounding place's (2026-12-13: an MPA's
  // Summary showed the whole Canadian EEZ's 10,908 kinds while its Wildlife tab showed none).
  const wildlifeSlot = statCard({
    title: "Wildlife at this site",
    value: "…",
    missing: true,
    attrs: { "data-field": "site-wildlife" },
  });
  const knownForSlot = h("div", { class: "site-known-for-slot", hidden: true });
  void getSpecies({ site_id: s.key, limit: 12 })
    .then((sp) => {
      if (s.dataset === "imma" || s.dataset === "isra") {
        const line = renderKnownForLine(sp.known_for, 12);
        if (line) {
          knownForSlot.hidden = false;
          knownForSlot.append(line);
        }
      }
      wildlifeSlot.replaceWith(
        renderWildlifeSummaryCard(sp, () => update({ tab: "sites" }), { title: "Wildlife at this site" }),
      );
    })
    .catch(() =>
      wildlifeSlot.replaceWith(
        statCard({
          title: "Wildlife at this site",
          value: "Not measured",
          missing: true,
          extra: [statusPill("not_assessed")],
        }),
      ),
    );

  const otherPlaces = (s.places ?? []).filter((pl) => pl.id !== placeId);
  return section(
    "Key figures",
    {
      id: "site-dossier",
      note: `For ${s.name} itself.`,
      aside: methodsLink(),
      attrs: { "aria-label": `Selected site: ${s.name}` },
    },
    statGrid(protCard, strictCard, sizeCard, fourthCard, wildlifeSlot),
    knownForSlot,
    otherPlaces.length
      ? h(
          "p",
          { class: "panel-line" },
          h("strong", {}, "Also overlaps: "),
          ...otherPlaces.flatMap((pl, i) => [
            i ? ", " : null,
            h(
              "button",
              { type: "button", class: "link-btn", onclick: () => update({ place: pl.id, at: null }) },
              pl.name,
            ),
          ]),
        )
      : null,
  );
}

// ---------------------------------------------------------------- Summary (v1 numbers)

const SUMMARY_CARDS: { id: string; title: string; sub: string }[] = [
  { id: "pct_protected", title: "Ocean area protected", sub: "Designated MPAs and OECMs · 30% goal by 2030" },
  {
    id: "pct_highly_protected",
    title: "Strictly protected",
    sub: "Confirmed fully or highly protected (MPAtlas)",
  },
  {
    id: "pct_important_protected",
    title: "Wildlife areas covered",
    sub: "Share of important habitats inside designated protection",
  },
  { id: "pressure_level", title: "Tracked fishing", sub: "AIS hours per km² per year, 2020–2024" },
];

/** The Methodology button, high in the details (2026-12-13: not hidden at the bottom). */
const methodsLink = () => methodsButton("Methodology", () => update({ page: "methods" }, { hash: "" }), true);

/** The four place figures, the same in every view (visual-identity.md "Detail panel" 2). */
function placeCards(ind: Awaited<ReturnType<typeof api.getIndicators>>, id: string): HTMLElement[] {
  const area = ind.indicators.find((x) => x.indicator === "pct_protected")?.denominator_km2;
  return SUMMARY_CARDS.map((c) => {
    const r = ind.indicators.find((x) => x.indicator === c.id);
    let sub = c.sub;
    let help = INDICATOR_HELP[c.id];
    if (c.id === "pressure_level" && r) sub = pressureSub(r) || c.sub;
    if (c.id === "pct_protected" && mpaOecmSub(r)) sub = `${mpaOecmSub(r)} · 30% goal by 2030`;
    if (c.id === "pct_highly_protected" && r) {
      // One denominator (the place's sea area). Short on the card; the full sentences (the same as
      // the home page) are the tooltip, each translated on its own (PT-6; English: unchanged).
      const strict = strictShares(r, area);
      const where = id === "world" ? "the ocean" : "this area";
      const parts = strictSentences(strict, where).map((x) => tr(x));
      if (mpatlasGroupsSub(r)) parts.push(`${tr(mpatlasGroupsSub(r))}.`);
      help = parts.join(" ");
      // Two lines at most: what it is a share of, or how much of the protection has a known level,
      // and the unresolved area when there is one.
      const known =
        strict.coverage !== null && strict.coverage < 0.999
          ? `Level known for ${share(strict.coverage)} of its protection`
          : `Share of all of ${where}`;
      // Never a bare 0% where area is unresolved: "0.0% confirmed · 4,316 km² unresolved".
      const unresolved = strict.share === 0 ? confirmedUnresolved(strict.share, strict.unresolvedKm2) : null;
      if (!isMissing(r.value) || strict.unresolvedKm2 > 0)
        sub = unresolved ?? (strict.unresolvedKm2 > 0 ? `${known} · ${km2(strict.unresolvedKm2)} unresolved` : known);
    }
    return indicatorCard(c.title, r, sub && tr(sub), c.id, help, id);
  });
}

function gapsCallout(gaps: GapsResponse | null, levels: SiteLevels | null): HTMLElement {
  const total = levels?.total ?? null;
  const gapCount = gaps?.total ?? null;
  const line = h("div", { class: "callout" });
  if (gapCount === null) line.append("Protection gaps could not be counted here.");
  else if (gapCount === 0)
    line.append(
      h("strong", {}, "No protection gaps here: "),
      "every important wildlife area has at least some protection.",
    );
  else
    line.append(
      h("strong", {}, "Protection gaps here: "),
      `${gapCount.toLocaleString("en-GB")}${total ? ` of ${total.toLocaleString("en-GB")}` : ""} wildlife sites have almost no protection on paper (under 0.1% covered).`,
    );
  line.append(
    h(
      "button",
      { type: "button", class: "link-btn", onclick: () => update({ tab: "context" }) },
      "See habitats, pressure and governance →",
    ),
  );
  return line;
}

async function renderSummary(
  body: HTMLElement,
  id: string,
  p: PlaceDetail | null,
  live: () => boolean,
  site: SitePreview | null = null,
) {
  const [ind, gaps, levels, sp] = await Promise.all([
    api.getIndicators([id]),
    api.getGaps([id]).catch(() => null as GapsResponse | null),
    api.getSiteLevels([id]).catch(() => null as SiteLevels | null),
    // With a site selected its own wildlife card is among the site figures, so the place
    // figures carry no wildlife card of their own.
    site ? Promise.resolve(null) : getSpecies({ place_id: id, limit: 12 }).catch(() => null as SpeciesResponse | null),
  ]);
  if (!live()) return;
  noteRelease(ind);
  clear(body);
  const cards = placeCards(ind, id);
  if (site) {
    // The site's figures lead; the place folds away under "<place> as a whole".
    body.append(
      siteFigures(site, id),
      placeFold(
        site,
        p,
        id,
        false,
        "These figures are for the whole place, not only the site.",
        statGrid(...cards),
        gapsCallout(gaps, levels),
      ),
    );
  } else {
    if (sp) cards.push(renderWildlifeSummaryCard(sp, () => update({ tab: "sites" })));
    // The protection ladder (scientific remediation 2026-12-15): the whole sea area split by its
    // best recorded protection, from the strict indicator's own breakdown (sums to 100%).
    const high = ind.indicators.find((x) => x.indicator === "pct_highly_protected");
    const paper = ind.indicators.find((x) => x.indicator === "pct_protected")?.value;
    const sourceNote =
      typeof paper === "number" && typeof high?.value === "number" && high.value > paper
        ? h(
            "p",
            { class: "callout" },
            "Strong protection is higher here because MPAtlas includes areas missing from the official protection database. ",
            h("a", { href: "/methods#m-strict" }, "Why these figures differ →"),
          )
        : null;
    const ladder = protectionLadder(high, {
      where: id === "world" ? "the ocean" : "this area",
      id: "protection-ladder",
    });
    body.append(
      section("Key figures", { aside: methodsLink() }, statGrid(...cards), sourceNote, ladder),
      gapsCallout(gaps, levels),
    );
    // Partner theme 3: distance to 30%, what holds this place back, compare with neighbours.
    if (p && DRIVER_KINDS.has(p.kind)) {
      const drivers = driversSection(id, p, high);
      body.append(drivers);
      if (p.kind === "country") {
        const peers = h("div", { class: "brief-only brief-peers" });
        drivers.before(peers);
        void fillBriefPeers(peers, id);
        body.append(h("p", { class: "brief-only brief-cite" }, citeAs(releases.release, location.origin)));
      }
    }
  }
  const notes: (string | HTMLElement)[] = [];
  if (p?.kind === "country") notes.push("Country figures include overseas waters, as in the classic view.");
  const disputed = disputedNote(
    ind.scope?.disputed_excluded,
    ind.scope?.disputed_included,
    ind.scope?.include_disputed,
  );
  if (disputed) notes.push(h("p", { "data-field": "disputed" }, disputed));
  setFootNotes(notes);
}

// ---------------------------------------------------------------- Against the 30% goal (PT-3.3, PT-3.4)

/** Compact comparison for the printed country Summary. Show a bounded, named sample. */
async function fillBriefPeers(box: HTMLElement, id: string) {
  try {
    const result = await getCompare([id], "pct_protected", true);
    const peers = result.rows.filter((r) => r.place_id !== id).sort((a, b) => a.name.localeCompare(b.name));
    if (!peers.length) return;
    box.append(
      h("h3", { class: "psec-title" }, "Protection on paper in neighbouring waters"),
      h(
        "div",
        { class: "brief-grid" },
        ...peers
          .slice(0, 4)
          .map((r) =>
            h(
              "div",
              {},
              h("strong", {}, r.name),
              " · ",
              typeof r.value === "number" ? share(r.value) : statusLabel(r.status),
            ),
          ),
      ),
    );
    if (peers.length > 4)
      box.append(
        h("p", { class: "muted small" }, "First four neighbours alphabetically. See Plan for the full comparison."),
      );
  } catch {
    box.textContent = "Neighbour comparison unavailable.";
  }
}

const DRIVER_KINDS = new Set(["country", "territory", "eez"]);

/** "Against the 30% goal" and "What holds <place> back" (GET /api/v2/drivers). Loads on its own so
 *  the key figures above never wait for it. Each check says its rule; no score, no ranking. */
function driversSection(id: string, p: PlaceDetail, high?: IndicatorResult): HTMLElement {
  const sec = section(
    "Against the 30% goal",
    { id: "country-drivers", headingId: "drivers-h", cls: "drivers" },
    loading(),
  );
  const goPlan = (patch: { view: string }) => (e: Event) => {
    const me = e as MouseEvent;
    if (me.ctrlKey || me.metaKey || me.shiftKey || me.button === 1) return;
    e.preventDefault();
    update({ page: "plan", place: id, site: null, ...patch });
  };
  const enc = encodeURIComponent(id);
  const actions = h(
    "div",
    { class: "row-actions" },
    p.kind !== "eez"
      ? h(
          "a",
          {
            href: `/plan?view=compare&place=${enc}`,
            class: "btn btn-sm btn-soft",
            id: "compare-neighbours-btn",
            onclick: goPlan({ view: "compare" }),
          },
          "Compare with neighbours",
        )
      : null,
    h(
      "a",
      {
        href: `/plan?view=sites&place=${enc}`,
        class: "btn btn-sm",
        id: "focus-plan-btn",
        onclick: goPlan({ view: "sites" }),
      },
      // Says what it opens: the Plan list of unprotected sites in this place (it read like a repeat
      // of "What holds … back", 2026-12-14).
      `Rank protection gaps in ${p.name}`,
    ),
  );
  // Protection over the years (package 5, PT-2): fetched on its own, beside the drivers, so neither
  // waits for the other and the key figures above never wait for either.
  const chartSlot = h("div", { class: "place-progress-slot" });
  sec.append(chartSlot);
  void getProgress(id)
    .then((pr) => {
      const chart = progressChart(pr, { scope: "place", strictUnresolvedKm2: high?.unresolved_km2 ?? 0 });
      if (chart) chartSlot.append(chart);
    })
    .catch((e: Error) => {
      chartSlot.append(h("p", { class: "muted small" }, `Could not load protection over the years: ${e.message}`));
    });
  void getDrivers(id)
    .then((d) => {
      sec.querySelector(".loading")?.remove();
      chartSlot.before(targetRows(d, high));
      const checks = driverList(d);
      sec.append(checks, actions);
      if (p.kind === "country") {
        const takeaway = checks.querySelector(".driver-summary")!;
        sec.before(h("div", { class: "brief-only brief-takeaway" }, takeaway.cloneNode(true)));
      }
    })
    .catch((e: Error) => {
      sec.querySelector(".loading")?.remove();
      sec.append(errorBox(`Could not load the 30% check: ${e.message}`), actions);
    });
  return sec;
}

function targetRow(label: string, t: Target30, note: string, unresolvedKm2 = 0): HTMLElement {
  let text: string;
  if (t.value === null || t.gap_share === null) text = "";
  else if (t.met) text = `${share(t.value)} · goal met`;
  else text = `${share(t.value)} · ${(t.gap_share * 100).toFixed(1)} points to go (${km2(t.gap_km2 ?? 0)} more)`;
  // Never a bare 0% strict where area is unresolved (Germany): say what is unresolved beside it.
  const unresolved = t.value !== null ? confirmedUnresolved(t.value, unresolvedKm2) : null;
  return h(
    "li",
    { class: "target-row", "data-target": label },
    h("span", { class: "target-label" }, label),
    text ? h("span", { class: "target-value" }, text) : statusPill(t.status === "ok" ? "not_assessed" : t.status),
    unresolved ? h("span", { class: "muted small", "data-field": "unresolved" }, unresolved) : null,
    h("span", { class: "muted small" }, note),
  );
}

function targetRows(d: DriversResponse, high?: IndicatorResult): HTMLElement {
  const cov = d.target.highly_protected.data_coverage;
  return h(
    "ul",
    { class: "target-list", "aria-label": "Distance to the 30% goal" },
    targetRow(
      "All protection (MPAs + OECMs)",
      d.target.protected,
      "Share of its waters; 30% by 2030 is the global goal.",
    ),
    targetRow(
      "Strict protection (fully or highly)",
      d.target.highly_protected,
      cov !== null && cov !== undefined && cov < 0.999
        ? `Share of all its waters; MPAtlas gives a level for ${share(cov)} of its recorded protection.`
        : "MPAtlas fully or highly protected zones.",
      high?.unresolved_km2 ?? 0,
    ),
  );
}

// Use neutral subjects so a passing check never reads like an allegation.
const checkSubjects: Record<string, string> = {
  protection_below_30: "Protection on paper",
  little_strict_protection: "Strong protection",
  wildlife_areas_unprotected: "Wildlife habitat coverage",
  weak_rule_of_law: "Rule of law",
  fishing_pressure: "Fishing pressure",
  illegal_fishing_risk: "Illegal fishing risk",
};

function driverList(d: DriversResponse): HTMLElement {
  const flagged = d.factors.filter((f) => f.holds_back === true).map((f) => f.label.toLowerCase());
  const measured = d.factors.some((f) => f.holds_back !== null);
  const note = Object.values(d.caveat_texts ?? {}).join(" ");
  const box = h(
    "div",
    { class: "driver-box" },
    h("h4", { class: "driver-head", id: "screening-h" }, "Screening checks (our thresholds)"),
    // 'Not an official assessment' sits by the heading, not only at the bottom (2026-12-15).
    note ? h("p", { class: "muted small drivers-note", "data-field": "drivers-note" }, note) : null,
    h(
      "p",
      { class: "driver-summary" },
      flagged.length
        ? `Flagged by our thresholds: ${flagged.join(", ")}.`
        : measured
          ? "None of these checks is flagged by our thresholds."
          : `These checks are not measured for ${d.name}.`,
    ),
  );
  const ul = h("ul", { class: "driver-list", "aria-labelledby": "screening-h" });
  for (const f of d.factors) {
    const word = f.holds_back === null ? null : f.holds_back ? "Flagged" : "Not flagged";
    const pill = word
      ? h("span", { class: "pill pill-check" }, word)
      : statusPill(f.status === "ok" || f.status === "available" ? "not_assessed" : f.status, "Not measured");
    ul.append(
      h(
        "li",
        { class: "driver", "data-factor": f.id, "data-holds": String(f.holds_back) },
        h("div", { class: "driver-top" }, pill, h("strong", {}, checkSubjects[f.id] ?? f.label)),
        f.sentence ? h("div", { class: "driver-text" }, f.sentence) : null,
        h("div", { class: "muted small" }, `Rule: ${f.rule}.`),
      ),
    );
  }
  box.append(ul);
  return box;
}

/** A Summary figure from /api/indicators. Tracked fishing shows its level word as a pill beside
 *  the number ("0.16 h/km²/yr" + "High"), never inside it. */
function indicatorCard(
  title: string,
  r: IndicatorResult | undefined,
  sub: string,
  id: string,
  help?: string,
  place?: string,
) {
  const missing = !r || r.value === null || r.value === undefined;
  const pct = !missing && typeof r!.value === "number" && id !== "pressure_level" ? (r!.value as number) * 100 : null;
  const isPressure = id === "pressure_level" && !missing && typeof r!.value === "number";
  const level = isPressure ? pressureLevel(r!.level) : "";
  return statCard({
    title,
    value: !r
      ? "No data"
      : missing
        ? statusLabel(r.status === "ok" ? "not_assessed" : r.status)
        : isPressure
          ? fishingRate(Number(r.value))
          : indicatorValue(r),
    missing,
    level: level || null,
    levelTone: /high/i.test(level) ? "bad" : /medium/i.test(level) ? "warn" : null,
    extra: [
      // The world strict figure is provisional while the API says "partial" (scientific remediation).
      !missing && id === "pct_highly_protected" && place === "world" && r!.status === "partial"
        ? statusPill("partial", "Provisional")
        : null,
      pct !== null && id === "pct_protected"
        ? bar((pct / 30) * 100, { label: `${pct.toFixed(1)}% of the 30% goal`, tone: "goal" })
        : null,
    ],
    sub,
    help: help ?? INDICATOR_HELP[id],
    attrs: { "data-indicator": id },
  });
}

// ---------------------------------------------------------------- Full context (v2 cards)

const CARD_ORDER: (keyof ContextResponse["cards"])[] = ["ecological_value", "use_pressure", "governance"];
const CARD_TITLES: Record<string, string> = {
  ecological_value: PILLAR_NAMES.wildlife,
  use_pressure: PILLAR_NAMES.human,
  governance: PILLAR_NAMES.governance,
};

let lastContext: ContextResponse | null = null;

async function renderContext(
  body: HTMLElement,
  id: string,
  live: () => boolean,
  site: SitePreview | null = null,
  p: PlaceDetail | null = null,
) {
  const ctx = await getContext(id);
  if (!live()) return;
  lastContext = ctx;
  noteRelease(ctx);
  clear(body);
  const grid = h("div", { class: "ctx-grid" });
  CARD_ORDER.forEach((key, i) => {
    const card = ctx.cards?.[key];
    if (card) grid.append(contextCard(`${i + 1}. ${CARD_TITLES[key]}`, key, card, id));
  });
  // Habitat, pressure and governance measures exist per place, not per site.
  body.append(
    site
      ? placeFold(site, p, id, true, "Habitat, pressure and governance are measured per place, not per site.", grid)
      : grid,
  );
  const notes: string[] = [];
  if (ctx.countries && ctx.countries.length > 1)
    notes.push(
      `This area touches ${ctx.countries.length} countries: ${ctx.countries.map((c) => c.name ?? c.iso3).join(", ")}. Country measures are shown per country.`,
    );
  notes.push(
    "Each measure is shown in its own unit with its source year. We never combine them into a single arbitrary score.",
  );
  setFootNotes(notes);
}

function contextCard(title: string, key: string, card: Card, placeId: string) {
  const isHighSeasGov = key === "governance" && (placeId.startsWith("highseas:") || card.status === "not_applicable");
  const el = h("section", { class: "ctx-card", "data-card": key, "aria-label": title });
  const head = h("div", { class: "ctx-head" }, h("h3", {}, title));
  if (isHighSeasGov) head.append(h("span", { class: "pill pill-accent" }, "International waters"));
  else if (card.status && card.status !== "available") head.append(statusPill(card.status));
  el.append(head);
  if (isHighSeasGov) {
    el.append(
      h("p", { class: "ctx-note" }, HIGH_SEAS_GOVERNANCE),
      h(
        "p",
        { class: "ctx-note" },
        "No single country's laws apply beyond national waters. Conservation relies on international agreements and regional bodies.",
      ),
    );
    // Ocean Case Files: on the high seas the clue is the fact that no single country is in charge.
    const clue = clueButton(
      "governance",
      { metric_id: "governance.international_waters" },
      "International waters",
      "no single country is in charge",
    );
    if (clue) el.append(clue);
    return el;
  }
  if (card.note) el.append(h("p", { class: "ctx-note" }, card.note));
  const metrics = card.metrics ?? [];
  if (!metrics.length) {
    el.append(
      emptyBox(card.status === "not_applicable" ? statusHelp("not_applicable") : "No measures for this place."),
    );
    return el;
  }
  const allNa = metrics.every((m) => m.status === "not_applicable");
  if (allNa) {
    if (!card.note) el.append(h("p", { class: "ctx-note" }, statusHelp("not_applicable")));
    el.append(disclosure(`${metrics.length} country measures (not applicable here)`, metricList(metrics)));
    return el;
  }
  const [featured, rest] = splitFeatured(key, metrics);
  el.append(metricList(featured, key));
  if (rest.length) el.append(disclosure(`More measures (${rest.length})`, metricList(rest, key)));
  return el;
}

function metricList(metrics: Metric[], cardKey?: string) {
  const ul = h("ul", { class: "metric-list" });
  for (const m of metrics) ul.append(measureRow(m, cardKey));
  return ul;
}

const words = (t: string) =>
  t
    .toLowerCase()
    .split(/[^a-z0-9]+/)
    .filter((w) => w.length > 2);

/** True when the source label only repeats the plain label ("Seamounts" under "Underwater
 *  mountains (seamounts)"), so the muted line does not say the title twice. */
function repeatsLabel(plain: string, label: string): boolean {
  const p = new Set(words(plain).map((w) => w.replace(/s$/, "")));
  const l = words(label).map((w) => w.replace(/s$/, ""));
  return l.every((w) => p.has(w));
}

/** One measure in a Full context card: label left, value right, an optional bar, one muted line
 *  (unit when it is long, source name, year, rank). Notes go in the row's tooltip. */
function measureRow(m: Metric, cardKey?: string) {
  const missing = isMissing(m.value);
  const when = m.period ?? (m.year ? String(m.year) : null);
  const parts = metricParts(m);
  const plain = plainMetric(m);
  const value = missing
    ? statusPill(m.status === "available" ? "not_assessed" : m.status)
    : h(
        "span",
        {},
        parts.value,
        isEstimate(m) && !isMissing(m.se) ? h("span", { class: "pm" }, ` ± ${(m.se as number).toFixed(2)}`) : null,
      );
  let barEl: HTMLElement | null = null;
  if (!missing && !isMissing(m.percentile)) {
    const pc = m.percentile as number;
    barEl = bar(pc, {
      label: percentileText(m) || `Percentile ${Math.round(pc)}`,
      tone: m.direction === "higher_is_worse" ? "worse" : m.direction === "higher_is_better" ? "better" : "neutral",
    });
  } else if (!missing && isEstimate(m) && typeof m.value === "number") {
    barEl = bar(wgiPos(m.value), {
      label: `Estimate ${m.value.toFixed(2)} on a scale from −2.5 (weak) to +2.5 (strong)`,
      tone: "neutral",
    });
  }
  const sub: string[] = [];
  const source = repeatsLabel(plain, m.label) ? null : plainUnit(m.label);
  // The unit once: skip it when the source label already says it.
  if (parts.unit && !source?.toLowerCase().includes(parts.unit.toLowerCase())) sub.push(parts.unit);
  if (source) sub.push(source);
  if (when) sub.push(when);
  const pt = percentileText(m);
  if (pt && !missing) sub.push(pt);
  if (m.inherited_from_sovereign) sub.push("value of the governing country");
  const help = [
    m.label,
    isEstimate(m) ? "Estimate on a scale from −2.5 (weak) to +2.5 (strong), with its standard error." : null,
    m.note && !/^validated_|^OHI region|^mean of/.test(m.note) ? m.note : null,
  ]
    .filter(Boolean)
    .map((t) => tr(t as string)) // line by line in the page language (PT-6)
    .join("\n");
  const extra: (Node | null)[] = [];
  if (m.status === "multi_country" && m.per_country?.length) {
    const t = h("ul", { class: "per-country" });
    for (const c of m.per_country)
      t.append(
        h(
          "li",
          {},
          h("span", {}, c.name ?? c.iso3),
          isMissing(c.value)
            ? statusPill(c.status)
            : h("span", { class: "metric-value" }, metricValue({ value: c.value, unit: m.unit, status: c.status })),
        ),
      );
    extra.push(t);
  }
  // Ocean Case Files (/play): while a case is open, each measure can be used as a clue.
  if (cardKey && !missing) extra.push(clueButton(cardKey, m, plain, metricValue(m)));
  return metricRow({
    label: plain,
    value,
    missing,
    bar: barEl,
    sub: sub.join(" · "),
    help,
    attrs: { "data-metric": m.metric_id, "data-status": m.status },
    extra,
  });
}

// ---------------------------------------------------------------- Wildlife & sites

/** `site`: with a site selected (?site=), the animals are the site's own, not the whole
 *  surrounding place's (2026-12-13: a site in the high seas showed the whole ocean's 174,299).
 *  A site the release has no species count for (MPAs, OECMs, seamounts, vents) says so; the
 *  surrounding region's animals and the lists below (gaps, seamounts, vents, per place) sit in
 *  the folded "<place> as a whole" section. */
async function renderSites(
  body: HTMLElement,
  id: string,
  p: PlaceDetail | null,
  live: () => boolean,
  site: SitePreview | null = null,
) {
  const spQuery = site ? { site_id: site.key } : { place_id: id };
  const [sp, gaps, seamounts, vents] = await Promise.all([
    getSpecies({ ...spQuery, limit: 24 }).catch(() => null as SpeciesResponse | null),
    api.getGaps([id]).catch((e) => e as Error),
    getDeepSea({ kind: "seamount", place_id: id, sort: "area", limit: LIST_FIRST }).catch((e) => e as Error),
    getDeepSea({ kind: "vent", place_id: id, limit: LIST_FIRST }).catch((e) => e as Error),
  ]);
  const siteUnmeasured = !!site && (!sp || sp.recorded.status === "not_assessed");
  const regionSp =
    site && siteUnmeasured
      ? await getSpecies({ place_id: id, limit: 24 }).catch(() => null as SpeciesResponse | null)
      : null;
  if (!live()) return;
  clear(body);
  if (sp) {
    body.append(
      renderWildlifeSection(sp, {
        fetchFiltered: (params) => getSpecies({ ...spQuery, ...params }),
        // The resolved site name, never the raw ?site= key.
        title: site ? `Wildlife in ${site.name}` : undefined,
      }),
    );
  }
  const grid = h(
    "div",
    { class: "sites-grid" },
    gapSection(gaps),
    deepSeaSection("Underwater mountains (seamounts)", seamounts, "seamount", id),
    deepSeaSection("Deep-sea hot springs (vents)", vents, "vent", id),
  );
  if (!site) {
    body.append(grid);
    return;
  }
  body.append(
    placeFold(
      site,
      p,
      id,
      siteUnmeasured,
      "Its animals and the areas listed are for the whole place.",
      regionSp
        ? renderWildlifeSection(regionSp, {
            fetchFiltered: (params) => getSpecies({ place_id: id, ...params }),
            title: id === "world" ? "Wildlife in the whole ocean" : `Wildlife in ${regionName(p, id)}`,
          })
        : null,
      grid,
    ),
  );
}

/** Unprotected important areas (v1 gap sites), largest first. */
function gapSection(gaps: GapsResponse | Error): HTMLElement {
  const title = "Wildlife sites with protection gaps";
  if (gaps instanceof Error) return section(title, {}, errorBox(gaps.message));
  if (!gaps.gaps.length) return section(title, {}, emptyBox("No wildlife sites here fall below 0.1% protection."));
  const cards = gaps.gaps
    .toSorted((a, b) => (b.area_km2 ?? 0) - (a.area_km2 ?? 0))
    .map((g) => {
      const sk = siteKey(g.dataset, g.id);
      return siteCard({
        name: g.name || "(unnamed area)",
        meta: [g.dataset.toUpperCase(), g.area_km2 ? km2(g.area_km2) : null].filter(Boolean).join(" · "),
        pills: [statusPill("gap", "Almost no protection")],
        actions: [
          g.bbox ? showOnMapButton(() => zoomTo(g.bbox!, `${g.dataset}:${g.id ?? ""}`)) : null,
          sk ? shortlistButton(sk, g.name || g.id || "Site") : null,
        ],
      });
    });
  return section(
    title,
    {
      note: `${gaps.total.toLocaleString("en-GB")} important area${gaps.total === 1 ? "" : "s"} with under 0.1% protection, largest first.`,
    },
    cardList(cards, Math.max(gaps.total, cards.length)),
  );
}

function deepSeaCard(r: DeepSeaRow, kind: string): HTMLLIElement {
  const facts = [
    kind === "vent" ? "Vent" : "Seamount",
    r.area_km2 ? km2(r.area_km2) : null,
    r.peak_depth_m ? `peak ${meters(r.peak_depth_m)} deep` : r.depth_m ? `${meters(r.depth_m)} deep` : null,
    kind === "vent" ? (r.active === true ? "active" : r.active === false ? "inactive" : null) : null,
  ].filter(Boolean);
  const prot = isMissing(r.protected_share)
    ? statusPill(
        r.status && r.status !== "available" ? r.status : "not_assessed",
        r.status === "not_available_yet" ? "No protection data" : undefined,
      )
    : (r.protected_share as number) < 0.001
      ? statusPill("gap", "Almost no protection")
      : statusPill("available", `${share(r.protected_share as number)} protected`);
  return siteCard({
    name: r.name || r.feature_id,
    meta: facts.join(" · "),
    pills: [prot, r.in_mining_claim ? statusPill("mining", "Inside a mining claim") : null],
    actions: [
      r.bbox
        ? showOnMapButton(() => {
            // Seed what the list knows, so the site view names the site at once.
            sitePreviewCache.set(r.feature_id, {
              key: r.feature_id,
              dataset: kind === "vent" ? "vents" : "seamounts",
              id: r.feature_id,
              name: r.name || r.feature_id,
              kind,
              area_km2: r.area_km2,
              protected_share: r.protected_share,
              is_gap: r.protected_share == null ? null : (r.protected_share as number) < 0.001,
              in_mining_claim: r.in_mining_claim,
              depth_m: r.depth_m,
              peak_depth_m: r.peak_depth_m,
              active: r.active,
              bbox: r.bbox,
            });
            zoomTo(r.bbox!, r.feature_id);
          })
        : null,
    ],
  });
}

function deepSeaSection(title: string, res: DeepSeaResponse | Error, kind: "seamount" | "vent", placeId: string) {
  const attrs = { "data-kind": kind };
  if (res instanceof Error) return section(title, { attrs }, errorBox(res.message));
  if (res.status === "not_available_yet" && !res.rows.length)
    return section(title, { attrs, note: "No counts are recorded for this area." }, statusPill("not_available_yet"));
  if (!res.rows.length)
    return section(title, { attrs }, emptyBox(`No ${kind === "vent" ? "vents" : "seamounts"} recorded here.`));
  const total = res.total ?? res.rows.length;
  const more = () =>
    getDeepSea({
      kind,
      place_id: placeId,
      sort: kind === "seamount" ? "area" : undefined,
      limit: Math.min(total, MAX_LIST),
    }).then((all) => all.rows.map((r) => deepSeaCard(r, kind)));
  return section(
    title,
    {
      attrs,
      note: `${total.toLocaleString("en-GB")} in this area${kind === "seamount" ? ", largest first" : ""}.`,
    },
    cardList(
      res.rows.map((r) => deepSeaCard(r, kind)),
      total,
      more,
    ),
  );
}

/** Most rows "Show all" loads at once (the API's deep-sea limit). */
const MAX_LIST = 500;

function zoomTo(b: [number, number, number, number], site: string) {
  // Site first, box second: the box is the newer camera request, so it wins (places.ts rule).
  update({ site });
  document.dispatchEvent(new CustomEvent("v2zoom", { detail: { bbox: b } }));
}

async function loadEvidenceBanner(placeId: string, p: PlaceDetail | null): Promise<HTMLElement | null> {
  if (placeId === "world") return null;
  const queryIds = [placeId];
  if (p?.iso3 && placeId !== `country:${p.iso3}`) queryIds.push(`country:${p.iso3}`);
  const [briefs, evRes] = await Promise.all([
    getBriefs().catch(() => [] as BriefRef[]),
    getEvidenceFindings({ place_id: queryIds.join(","), limit: 5 }).catch(() => null),
  ]);
  const matchingBriefs = briefs.filter(
    (b) => b.place_ids?.some((pid) => queryIds.includes(pid)) || (view.site && b.site_ids?.includes(view.site)),
  );
  const findingCount = evRes?.total ?? 0;

  if (matchingBriefs.length) {
    const firstBrief = matchingBriefs[0];
    return h(
      "div",
      { class: "evidence-banner" },
      h(
        "div",
        { class: "evidence-banner-copy" },
        h(
          "div",
          { class: "evidence-banner-head" },
          h("span", { class: "pill pill-accent" }, "Field Brief"),
          h("strong", {}, firstBrief.title ?? firstBrief.id),
          findingCount > 0
            ? h(
                "span",
                { class: "pill pill-good" },
                `${findingCount} local evidence finding${findingCount === 1 ? "" : "s"}`,
              )
            : null,
        ),
        firstBrief.question ? h("span", { class: "muted small" }, firstBrief.question) : null,
      ),
      h(
        "div",
        { class: "row-actions" },
        h(
          "a",
          {
            href: `/research?place=${encodeURIComponent(placeId)}&view=ask`,
            class: "btn btn-sm",
            onclick: (e: Event) => {
              const me = e as MouseEvent;
              if (me.ctrlKey || me.metaKey) return;
              e.preventDefault();
              update({ page: "research", place: placeId, view: "ask" });
            },
          },
          "Ask a question",
        ),
        h(
          "a",
          {
            href: `/research?brief=${encodeURIComponent(firstBrief.id)}`,
            class: "btn btn-sm btn-primary",
            onclick: (e: Event) => {
              const me = e as MouseEvent;
              if (me.ctrlKey || me.metaKey) return;
              e.preventDefault();
              update({ page: "research", place: null, view: `brief:${firstBrief.id}` });
            },
          },
          "Read Field Brief →",
        ),
      ),
    );
  }

  if (findingCount > 0) {
    return h(
      "div",
      { class: "evidence-banner" },
      h(
        "span",
        {},
        h("strong", {}, "Local evidence available: "),
        `${findingCount} local evidence finding${findingCount === 1 ? "" : "s"}`,
      ),
      h(
        "div",
        { class: "row-actions" },
        h(
          "a",
          {
            href: `/research?place=${encodeURIComponent(placeId)}&view=ask`,
            class: "btn btn-sm",
            onclick: (e: Event) => {
              const me = e as MouseEvent;
              if (me.ctrlKey || me.metaKey) return;
              e.preventDefault();
              update({ page: "research", place: placeId, view: "ask" });
            },
          },
          "Ask a question",
        ),
        h(
          "a",
          {
            href: `/research?place=${encodeURIComponent(placeId)}`,
            class: "btn btn-sm btn-primary",
            onclick: (e: Event) => {
              const me = e as MouseEvent;
              if (me.ctrlKey || me.metaKey) return;
              e.preventDefault();
              update({ page: "research", place: placeId, view: null });
            },
          },
          "Read on Research →",
        ),
      ),
    );
  }

  return h(
    "div",
    { class: "evidence-banner is-quiet" },
    h("span", {}, "Global data only — no local field evidence recorded for this place yet."),
    h(
      "div",
      { class: "row-actions" },
      h(
        "a",
        {
          href: `/research?place=${encodeURIComponent(placeId)}&view=ask`,
          class: "btn btn-sm",
          onclick: (e: Event) => {
            const me = e as MouseEvent;
            if (me.ctrlKey || me.metaKey) return;
            e.preventDefault();
            update({ page: "research", place: placeId, view: "ask" });
          },
        },
        "Ask a question",
      ),
      h(
        "a",
        {
          href: "/research",
          class: "btn btn-sm btn-soft",
          onclick: (e: Event) => {
            const me = e as MouseEvent;
            if (me.ctrlKey || me.metaKey) return;
            e.preventDefault();
            update({ page: "research", place: null, view: null });
          },
        },
        "Investigate on Research →",
      ),
    ),
  );
}

// ---------------------------------------------------------------- CSV

const STANDING_NOTE =
  "Indicative only, not a recommendation to protect an area. A missing protection status does not mean an area is unimportant.";

async function downloadCsv() {
  // PT-6.3: the comment lines and the human-readable cells (place, section, measure, status
  // words) in the page language; the column names and the *_id columns stay as they are, so a
  // script reads every language the same way. Numbers keep the machine form (1234.5).
  const rows: string[] = [];
  const name = view.place === DRAWN_ID ? tr("Your drawn area") : (placeName() ?? view.place ?? tr("Whole ocean"));
  rows.push(
    csvRow([
      "# Ocean Protection Gaps v2",
      tr(`release ${releases.release ?? "?"}`),
      `v2 ${releases.v2_release ?? "none"}`,
      tr("indicative only"),
    ]),
  );
  // A comment line like the one above (CSV readers skip "#" lines), not a quoted cell.
  rows.push(`# ${tr("Cite as:")} ${citeAs(releases.release, location.origin)}`);
  // The standing notice under the details, so the file says what the figures are not.
  rows.push(`# ${tr(STANDING_NOTE)}`);
  rows.push(
    csvRow([
      "place",
      "place_id",
      "section",
      "measure",
      "measure_id",
      "value",
      "unit",
      "status",
      "year",
      "se",
      "percentile",
    ]),
  );
  if (view.place === DRAWN_ID) {
    const a = areaState.result;
    if (a) {
      rows.push(csvRow([name, "drawn", "area", tr("Status"), "status", "", "", a.status]));
      for (const [k, v] of Object.entries(a.indicators ?? {}))
        rows.push(
          csvRow([name, "drawn", "indicators", k, k, v ?? "", "", isMissing(v) ? "not_assessed" : "available"]),
        );
      if (a.sea_km2 != null)
        rows.push(csvRow([name, "drawn", "area", tr("Sea area"), "sea_km2", a.sea_km2, "km2", "available"]));
    }
  } else {
    const id = view.place ?? "world";
    const [ind, ctx] = await Promise.all([
      api.getIndicators([id]).catch(() => null),
      getContext(id).catch(() => lastContext),
    ]);
    for (const r of ind?.indicators ?? []) {
      rows.push(
        csvRow([
          name,
          id,
          "summary (v1)",
          r.indicator,
          r.indicator,
          r.value ?? "",
          r.unit ?? (r.indicator === "pressure_level" ? "level" : "share"),
          r.status,
        ]),
      );
      // What each share is of (scientific remediation 2026-12-15): numerator, denominator and data
      // coverage next to the value, and for strict the 10-cell breakdown (km², sums to the sea area),
      // so a CSV reader cannot misread the strict share.
      if (r.indicator !== "pct_protected" && r.indicator !== "pct_highly_protected") continue;
      const extra: [string, unknown, string][] = [
        ["numerator_km2", r.numerator_km2, "km2"],
        ["denominator_km2", r.denominator_km2, "km2"],
        ["data_coverage", r.data_coverage, "share"],
      ];
      if (r.indicator === "pct_highly_protected") {
        extra.push(
          ["share_less_protected", r.share_less_protected, "share"],
          ["share_unassessed", r.share_unassessed, "share"],
          ["share_unresolved", r.share_unresolved, "share"],
          ["unresolved_km2", r.unresolved_km2, "km2"],
          ["unresolved_records", r.unresolved_records, "count"],
        );
        for (const [k, v] of Object.entries(r.breakdown ?? {})) extra.push([`breakdown.${k}`, v, "km2"]);
      }
      for (const [k, v, unit] of extra)
        if (v !== undefined)
          rows.push(
            csvRow([
              name,
              id,
              "summary (v1)",
              `${r.indicator}.${k}`,
              `${r.indicator}.${k}`,
              v === null ? "" : (v as number),
              unit,
              v === null ? "not_assessed" : r.status,
            ]),
          );
    }
    for (const key of CARD_ORDER)
      for (const m of ctx?.cards?.[key]?.metrics ?? [])
        rows.push(
          csvRow([
            name,
            id,
            tr(CARD_TITLES[key]),
            tr(m.label),
            m.metric_id,
            m.value ?? "",
            m.unit ?? "",
            m.status,
            m.period ?? m.year ?? "",
            m.se ?? "",
            m.percentile ?? "",
          ]),
        );
  }
  const file = `ocean-gaps-v2-${(view.place ?? "world").replace(/[^a-z0-9]+/gi, "-")}.csv`;
  download(file, rows.join("\n") + "\n");
}

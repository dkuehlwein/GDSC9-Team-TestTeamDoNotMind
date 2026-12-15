// Marine wildlife UI ("What lives here"):
// - Known for line (IMMA & ISRA qualifying species, hidden when none)
// - Wildlife recorded Summary card (5th card on /map Summary -> opens Wildlife & sites tab)
// - Wildlife & sites top section (headline species cards, plain groups, survey effort,
//   searchable full list, and live-from-OBIS support for drawn areas).
import { clear } from "../dom";
import type { KnownForSpecies, RecordedSpeciesItem, SpeciesResponse } from "./api";
import { creditText, wikiPhoto, type WikiPhoto } from "./photos";
import { svgIcon } from "./pillars";
import { section, statCard } from "./panel";
import { h, statusPill } from "./ui";

// Group icons (line drawings in currentColor, like the other v2 icons): shown while a photo
// loads, and kept when Wikimedia has no photo or cannot be reached.
const GROUP_ICON_PATHS: Record<string, string[]> = {
  fish: ["M3 12c3-4 8-5 12-2l5-3v10l-5-3c-4 3-9 2-12-2z", "M8 11h.01"],
  sharks_rays: ["M2 14c4-3 10-4 15-2l4-3-1 4 1 4-4-2c-5 2-11 1-15-1z", "M9 12l3-6 3 6"],
  mammals: [
    "M2 13c0-3 3-5 7-5 5 0 8 2 10 5l3-3c0 3-1 5-3 6-2 2-6 3-10 3-4 0-7-2-7-6z",
    "M6 12h.01",
    "M8 8c0-2 1-3 2-4",
    "M8 8c0-2-1-3-2-4",
  ],
  seabirds: ["M2 11c3-3 6-3 10 1 4-4 7-4 10-1", "M12 12v3"],
  turtles: ["M5 14a7 5 0 0 1 14 0z", "M19 13h3", "M7 14l-2 3", "M17 14l2 3", "M9 10l3 4 3-4"],
  corals: ["M12 21V11", "M12 14l-4-4V6", "M12 12l4-4V4", "M8 21h8"],
  cephalopods: ["M8 10a4 4 0 1 1 8 0v3H8z", "M9 13c0 3-2 4-3 6", "M12 13v7", "M15 13c0 3 2 4 3 6"],
  invertebrates: ["M6 14a6 4 0 0 0 12 0z", "M6 13L3 9l2-1", "M18 13l3-4-2-1", "M8 17l-2 3", "M16 17l2 3"],
  other: ["M2 12c3-3 6-3 9 0s6 3 9 0", "M2 17c3-3 6-3 9 0s6 3 9 0"],
};

function groupIcon(group: string): SVGSVGElement {
  const NS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("class", "species-group-icon");
  svg.setAttribute("aria-hidden", "true");
  for (const d of GROUP_ICON_PATHS[group] ?? GROUP_ICON_PATHS.other) {
    const path = document.createElementNS(NS, "path");
    path.setAttribute("d", d);
    svg.append(path);
  }
  return svg;
}

function displayName(sp: { common_name?: string | null; scientific_name: string }): string {
  return sp.common_name || sp.scientific_name;
}

// Mock data (tests, VITE_MOCK) never calls Wikimedia, so tests stay offline and deterministic.
let lookupPhotos = true;
function usePhotoLookup(sp: SpeciesResponse) {
  lookupPhotos = !String(sp.release ?? "").startsWith("mock-");
}

/** The photo the release names, else one looked up on Wikimedia (photos.ts), else null. */
function photoFor(item: RecordedSpeciesItem): Promise<WikiPhoto | null> {
  if (item.photo?.url) {
    return Promise.resolve({
      url: item.photo.url,
      page: item.photo.url,
      author: item.photo.author ?? null,
      licence: item.photo.licence ?? null,
    });
  }
  return lookupPhotos ? wikiPhoto(item.aphia_id) : Promise.resolve(null);
}

/** Loads `src` and swaps it into `slot` (replacing the group icon) once it has loaded; on error
 *  the icon stays. No `loading="lazy"`: the image is not on the page until it has loaded, and
 *  Chromium never starts a lazy load for an image that is not on the page, so only photos already
 *  in the browser cache ever appeared. The lookup only runs for cards that exist, so eager is fine. */
function swapInPhoto(slot: HTMLElement, img: HTMLImageElement, onLoad?: () => void): void {
  img.addEventListener("load", () => {
    clear(slot);
    slot.append(img);
    onLoad?.();
  });
}

/** Thumbnail box: the group icon at once, swapped for the photo when it has loaded. `onPhoto`
 *  gets the photo so the card can show its credit line. */
function speciesThumb(item: RecordedSpeciesItem, onPhoto?: (p: WikiPhoto) => void): HTMLElement {
  const wrap = h("div", { class: "species-thumb-wrap" }, groupIcon(item.group));
  void photoFor(item).then((p) => {
    if (!p) return;
    const img = h("img", {
      class: "species-thumb",
      alt: displayName(item),
      decoding: "async",
    }) as HTMLImageElement;
    swapInPhoto(wrap, img, () => onPhoto?.(p));
    img.src = p.url;
  });
  return wrap;
}

function redlistBadge(item: RecordedSpeciesItem): HTMLElement | null {
  if (!item.redlist_category) return null;
  const cat = item.redlist_category.toUpperCase();
  const label = item.redlist_label ?? cat;
  const cls =
    cat === "CR" ? "rl-badge is-cr" : cat === "EN" ? "rl-badge is-en" : cat === "VU" ? "rl-badge is-vu" : "rl-badge";
  return h("span", { class: cls }, h("strong", {}, cat), ` ${label}`);
}

export function renderKnownForLine(kf: SpeciesResponse["known_for"], maxShown = 6): HTMLElement | null {
  if (!kf?.species?.length) return null;
  const shown = kf.species.slice(0, maxShown);
  const rest = kf.species.length - shown.length;

  const chips = shown.map((sp: KnownForSpecies, i: number) => {
    const label = displayName(sp);
    const title = sp.common_name ? `${sp.common_name} (${sp.scientific_name})` : sp.scientific_name;
    const node = sp.obis_url
      ? h("a", { href: sp.obis_url, target: "_blank", rel: "noopener", title, class: "known-for-sp" }, label)
      : h("span", { title, class: "known-for-sp" }, label);
    return i < shown.length - 1 ? [node, ", "] : [node];
  });

  const flatNodes: (Node | string)[] = [];
  for (const pair of chips) flatNodes.push(...pair);
  if (rest > 0) flatNodes.push(` and ${rest} more`);

  const srcLabels = (kf.sources ?? []).map((s) => s.toUpperCase()).join(" & ");
  return h(
    "div",
    { class: "known-for-line", "data-known-for": "true" },
    h("strong", {}, "Known for: "),
    ...flatNodes,
    srcLabels ? h("span", { class: "muted small" }, ` (${srcLabels})`) : null,
  );
}

/** 5th card in /map Summary (or among the selected site's figures): clicks through to the
 *  Wildlife & sites tab. `title` names the scope, e.g. "Wildlife recorded at this site". Same
 *  card shape as the other key figures (panel.ts statCard); the survey level is its pill. */
export function renderWildlifeSummaryCard(
  sp: SpeciesResponse,
  onOpenWildlife: () => void,
  opts: { title?: string } = {},
): HTMLElement {
  usePhotoLookup(sp);
  const rec = sp.recorded;
  const kf = sp.known_for;
  const base = {
    title: opts.title ?? "Wildlife recorded",
    onClick: onOpenWildlife,
    id: "wildlife-summary-card",
    cls: "wildlife-summary-card",
  };

  if (rec.status === "available" && rec.species_count != null) {
    const threatText =
      rec.threatened_count && rec.threatened_count > 0
        ? `${rec.threatened_count.toLocaleString("en-GB")} threatened (Red List)`
        : "No threatened species recorded";
    const thumbs = h("span", { class: "wildlife-mini-thumbs", "aria-hidden": "true" });
    for (const x of rec.headline.slice(0, 3)) {
      const slot = h("span", { class: "wildlife-mini-thumb" }, groupIcon(x.group));
      void photoFor(x).then((p) => {
        if (!p) return;
        const img = h("img", { alt: "" }) as HTMLImageElement;
        swapInPhoto(slot, img);
        img.src = p.url;
      });
      thumbs.append(slot);
    }
    const card = statCard({
      ...base,
      value: `${rec.species_count.toLocaleString("en-GB")} kinds`,
      level: rec.survey_effort?.label ?? null,
      sub: `${threatText} · Open Wildlife & sites →`,
      help: rec.survey_effort?.detail ?? null,
    });
    card.append(h("span", { class: "brief-only muted small" }, threatText));
    if (rec.headline.length) card.querySelector(".stat-value-row")?.append(thumbs);
    return card;
  }

  if (rec.status === "not_assessed" && !kf?.species?.length) {
    // No summary for this site or place in the release: say so, never "0 kinds".
    return statCard({
      ...base,
      value: "Not measured",
      missing: true,

      sub:
        sp.scope === "site"
          ? "No species count for this site in this data release · Open Wildlife & sites →"
          : "No recorded species summary for this area · Open Wildlife & sites →",
    });
  }

  if (kf?.species?.length) {
    return statCard({
      ...base,
      value: `${kf.species.length} named`,
      extra: [statusPill("available", `Known for (${kf.sources.map((s) => s.toUpperCase()).join(" & ")})`)],
      sub: "No recorded species count here · Open Wildlife & sites →",
    });
  }

  return statCard({
    ...base,
    value: "No data",
    missing: true,

    sub: "OBIS + GBIF recorded species summaries · Open Wildlife & sites →",
  });
}

/** Outbound source link, styled as a small soft button with an icon (visual-identity.md:
 *  "Buttons vs links"), not a bare underlined word. */
function sourceLink(href: string, label: string, title: string): HTMLElement {
  return h(
    "a",
    { href, target: "_blank", rel: "noopener", class: "btn btn-soft btn-xs", title },
    label,
    svgIcon("external", "ui-icon ui-icon-xs"),
  );
}

function speciesCard(item: RecordedSpeciesItem): HTMLElement {
  const common = item.common_name;
  const name = common || item.scientific_name;
  const credit = h("a", { class: "species-photo-credit", target: "_blank", rel: "noopener", hidden: true });

  const links: HTMLElement[] = [];
  if (item.obis_url) links.push(sourceLink(item.obis_url, "OBIS", `Records of ${name} on OBIS`));
  if (item.redlist_url) links.push(sourceLink(item.redlist_url, "Red List", `${name} on the IUCN Red List`));

  const thumb = speciesThumb(item, (p) => {
    credit.textContent = creditText(p);
    (credit as HTMLAnchorElement).href = p.page;
    credit.title = "Photo licence and author on Wikimedia Commons";
    credit.hidden = false;
  });

  return h(
    "article",
    { class: "species-card" },
    thumb,
    h(
      "div",
      { class: "species-card-body" },
      h("div", { class: "species-card-name" }, name),
      common ? h("div", { class: "species-card-latin muted small" }, item.scientific_name) : null,
      h(
        "div",
        { class: "species-card-tags" },
        h("span", { class: "species-group-tag" }, item.group_label),
        redlistBadge(item),
      ),
      item.records != null
        ? h(
            "div",
            { class: "muted small" },
            `${item.records.toLocaleString("en-GB")} record${item.records === 1 ? "" : "s"}${item.last_year ? ` · last seen ${item.last_year}` : ""}`,
          )
        : null,
      links.length ? h("div", { class: "species-card-links" }, ...links) : null,
      credit,
    ),
  );
}

export function renderWildlifeSection(
  initial: SpeciesResponse,
  opts: {
    fetchFiltered?: (params: {
      group?: string;
      threatened_only?: boolean;
      q?: string;
      limit?: number;
    }) => Promise<SpeciesResponse>;
    isDrawn?: boolean;
    title?: string;
  } = {},
): HTMLElement {
  usePhotoLookup(initial);
  const rec = initial.recorded;
  const kf = initial.known_for;
  const isLive = rec.source === "live_obis";
  const sec = section(opts.title ?? "Wildlife", {
    id: "wildlife-section",
    cls: "wildlife-sec",
    attrs: { "aria-label": "Wildlife recorded" },
    aside: isLive
      ? h("span", { class: "pill pill-accent" }, "Live from OBIS")
      : rec.status === "available"
        ? h("span", { class: "pill" }, "OBIS + GBIF (2023–2024)")
        : null,
  });

  const kfLine = renderKnownForLine(kf, 10);
  if (kfLine) sec.append(kfLine);

  if (rec.status === "unavailable") {
    sec.append(
      h(
        "p",
        { class: "panel-line" },
        h("strong", {}, "Species list unavailable right now. "),
        "OBIS could not be reached for this area — try again in a moment.",
      ),
    );
    return sec;
  }

  if (rec.status === "not_assessed") {
    // Null counts, never "0 kinds" / "None recorded" (2026-12-13: an MPA showed both).
    sec.append(
      h(
        "p",
        { class: "panel-line", "data-field": "wildlife-not-measured" },
        h("strong", {}, "Not measured here. "),
        rec.note ?? "No recorded species summary was computed for this area.",
      ),
    );
    return sec;
  }

  if (rec.status === "not_available_yet") {
    sec.append(h("p", { class: "panel-line" }, h("strong", {}, "No recorded species summary for this area.")));
    return sec;
  }

  // Headline stats strip: species count, threatened count, survey effort
  const totalKinds = rec.species_count ?? 0;
  const threatCount = rec.threatened_count ?? 0;
  sec.append(
    h(
      "div",
      { class: "wildlife-stats" },
      h(
        "div",
        { class: "wildlife-stat" },
        h("strong", { class: "wildlife-stat-val" }, totalKinds.toLocaleString("en-GB")),
        h("span", { class: "muted small" }, "kinds of marine life recorded"),
      ),
      h(
        "div",
        { class: "wildlife-stat" },
        h(
          "strong",
          { class: "wildlife-stat-val" },
          threatCount > 0 ? threatCount.toLocaleString("en-GB") : "None recorded",
        ),
        h(
          "span",
          { class: "muted small" },
          threatCount > 0 ? "on the Red List as threatened" : "no threatened species recorded",
        ),
      ),
      rec.survey_effort
        ? h(
            "div",
            { class: "wildlife-stat" },
            h("span", { class: "effort-pill" }, rec.survey_effort.label),
            h("span", { class: "muted small" }, rec.survey_effort.detail),
          )
        : null,
    ),
  );

  // Interactive filter bar (plain groups + search + All N toggle)
  let activeGroup: string | undefined;
  let threatenedOnly = false;
  let showAll = false;
  let searchQ = "";

  const cardsWrap = h("div", { class: "species-cards-wrap" });
  const listStatus = h("p", { class: "muted small" });

  const renderCards = (items: RecordedSpeciesItem[], totalMatched: number, mode: "headline" | "filtered") => {
    clear(cardsWrap);
    if (!items.length) {
      listStatus.textContent =
        mode === "filtered" ? "No recorded species match this filter." : "No marine animal records found in this area.";
      return;
    }
    listStatus.textContent =
      mode === "headline"
        ? `Showing ${items.length} notable species (threatened and familiar groups first).`
        : `Showing ${items.length} of ${totalMatched.toLocaleString("en-GB")} recorded species.`;
    const grid = h("div", { class: "species-grid" });
    for (const item of items) grid.append(speciesCard(item));
    cardsWrap.append(grid);
  };

  let reqSeq = 0;
  const applyFilter = async () => {
    const my = ++reqSeq;
    const isDefault = !activeGroup && !threatenedOnly && !searchQ && !showAll;
    if (isDefault) {
      renderCards(rec.headline.slice(0, 6), totalKinds, "headline");
      return;
    }
    if (opts.fetchFiltered) {
      listStatus.textContent = "Loading species…";
      try {
        const res = await opts.fetchFiltered({
          group: activeGroup,
          threatened_only: threatenedOnly,
          q: searchQ || undefined,
          limit: 60,
        });
        if (my !== reqSeq) return;
        renderCards(res.recorded.items, res.recorded.total, "filtered");
      } catch {
        if (my !== reqSeq) return;
        listStatus.textContent = "Could not load filtered species list.";
      }
      return;
    }
    // Local fallback over initial.recorded.items
    const qLow = searchQ.toLowerCase();
    const matched = (rec.items.length ? rec.items : rec.headline).filter(
      (x) =>
        (!activeGroup || x.group === activeGroup) &&
        (!threatenedOnly || x.is_threatened) &&
        (!qLow || `${x.common_name ?? ""} ${x.scientific_name} ${x.group_label}`.toLowerCase().includes(qLow)),
    );
    renderCards(matched.slice(0, 60), matched.length, "filtered");
  };

  const groupsMeta = initial.groups_meta ?? [
    { id: "fish", label: "Fish" },
    { id: "sharks_rays", label: "Sharks & rays" },
    { id: "mammals", label: "Whales, dolphins & seals" },
    { id: "seabirds", label: "Seabirds" },
    { id: "turtles", label: "Turtles" },
    { id: "corals", label: "Corals & anemones" },
    { id: "cephalopods", label: "Octopus & squid" },
    { id: "invertebrates", label: "Crabs, worms & shellfish" },
  ];

  const pillsBar = h("div", { class: "group-pills", role: "group", "aria-label": "Filter by animal group" });
  const pillButtons: { id: string | undefined; el: HTMLButtonElement }[] = [];

  const setActivePill = (gid: string | undefined) => {
    for (const b of pillButtons) {
      const on = b.id === gid;
      b.el.classList.toggle("is-on", on);
      b.el.setAttribute("aria-pressed", String(on));
    }
  };

  for (const g of groupsMeta) {
    const cnt = rec.groups?.[g.id] ?? 0;
    if (cnt === 0 && Object.keys(rec.groups ?? {}).length > 0) continue;
    const btn = h(
      "button",
      {
        type: "button",
        class: "group-pill",
        "aria-pressed": "false",
        onclick: () => {
          activeGroup = activeGroup === g.id ? undefined : g.id;
          showAll = Boolean(activeGroup);
          setActivePill(activeGroup);
          void applyFilter();
        },
      },
      g.label,
    ) as HTMLButtonElement;
    pillButtons.push({ id: g.id, el: btn });
    pillsBar.append(btn);
  }

  const allBtn = h(
    "button",
    {
      type: "button",
      class: "group-pill",
      "aria-pressed": "false",
      onclick: () => {
        activeGroup = undefined;
        showAll = !showAll;
        setActivePill(undefined);
        allBtn.classList.toggle("is-on", showAll);
        allBtn.setAttribute("aria-pressed", String(showAll));
        void applyFilter();
      },
    },
    `All ${totalKinds.toLocaleString("en-GB")}`,
  ) as HTMLButtonElement;
  pillsBar.append(allBtn);

  const threatBtn = h(
    "button",
    {
      type: "button",
      class: "group-pill",
      "aria-pressed": "false",
      onclick: () => {
        threatenedOnly = !threatenedOnly;
        threatBtn.classList.toggle("is-on", threatenedOnly);
        threatBtn.setAttribute("aria-pressed", String(threatenedOnly));
        void applyFilter();
      },
    },
    "Threatened only",
  ) as HTMLButtonElement;
  pillsBar.append(threatBtn);

  const searchInput = h("input", {
    type: "search",
    class: "input wildlife-search",
    placeholder: "Search common or Latin name…",
    "aria-label": "Search species",
  }) as HTMLInputElement;
  let searchTimer: ReturnType<typeof setTimeout> | null = null;
  searchInput.addEventListener("input", () => {
    if (searchTimer) clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      searchQ = searchInput.value.trim();
      void applyFilter();
    }, 180);
  });

  sec.append(pillsBar, searchInput, listStatus, cardsWrap);

  // Initial headline render (6 cards)
  renderCards(rec.headline.slice(0, 6), totalKinds, "headline");

  sec.append(h("p", { class: "wildlife-caveat muted small" }, initial.caveat));
  return sec;
}

// Plan 30×30 (/plan): ONE unified screening ranking across Wildlife value, Human use, and
// Governance (GET /api/v2/priorities) + Shortlist builder + honest-limits bridge to /research & /data,
// plus an optional side-by-side country comparison view (never a country league table).
import * as api from "../api";
import { clear } from "../dom";
import type { BBox, PlaceSummary } from "../types";
import {
  getCompare,
  getContext,
  getPriorities,
  type ContextResponse,
  type Metric,
  type Target30,
  type PrioritiesResponse,
  type PriorityRow,
  type PriorityScope,
  type PriorityStrategy,
} from "./api";
import { openDetails } from "./details";
import { compact, isMissing, km2, metricValue, share, statusLabel } from "./format";
import { HIGH_SEAS_GOVERNANCE, PILLAR_NAMES, svgIcon } from "./pillars";
import { DRAWN_ID, placeCache, placeDetail, sitePreviewCache } from "./places";
import { briefHref, shortlistButton, shortlistPanel, siteKey } from "./shortlist";
import { noteRelease, update, view } from "./state";
import { bar, emptyBox, errorBox, h, loading, statusPill } from "./ui";

let root: HTMLElement;
let built = false;
let seq = 0;
let lastRenderedFilterScope: PriorityScope | null = null;

interface PlanFilterState {
  scope: PriorityScope;
  strategy: PriorityStrategy;
  w_wildlife: number;
  w_human: number;
  w_governance: number;
  human_mode: "threat" | "conflict";
  gov_mode: "enforce" | "support";
  dataset_weights: Record<string, number>;
  dataset: string;
  kind: string;
  unprotected: boolean;
  mining: boolean;
  high_seas: boolean;
  q: string;
  offset: number;
}

const PRESET_CFG: Record<
  Exclude<PriorityStrategy, "custom">,
  {
    label: string;
    desc: string;
    w_wildlife: number;
    w_human: number;
    w_governance: number;
    human_mode: "threat" | "conflict";
    gov_mode: "enforce" | "support";
  }
> = {
  balanced: {
    label: "Balanced 30×30",
    desc: "Equal weight across Wildlife value, Human use, and Governance.",
    w_wildlife: 1,
    w_human: 1,
    w_governance: 1,
    human_mode: "threat",
    gov_mode: "enforce",
  },
  urgent_threats: {
    label: "Urgent Threats",
    desc: "Highlight wildlife sites with protection gaps facing intense fishing or mining, and places needing governance support.",
    w_wildlife: 1,
    w_human: 2,
    w_governance: 0.5,
    human_mode: "threat",
    gov_mode: "support",
  },
  easier_to_enforce: {
    label: "Easier to Enforce",
    desc: "Favor areas with stronger governance capacity and lower user conflict.",
    w_wildlife: 1,
    w_human: 0.5,
    w_governance: 1.5,
    human_mode: "conflict",
    gov_mode: "enforce",
  },
  wildlife_first: {
    label: "Wildlife First",
    desc: "Focus primarily on protection gaps, habitat size, coral, and seamounts.",
    w_wildlife: 2,
    w_human: 0.25,
    w_governance: 0.25,
    human_mode: "threat",
    gov_mode: "enforce",
  },
};

const SCOPE_META: { id: PriorityScope; title: string; sub: string }[] = [
  {
    id: "sites",
    title: "Wildlife sites",
    sub: "Specific places mapped for marine life (EBSA, IMMA, KBA, ISRA) — add any site to your shortlist.",
  },
  {
    id: "ecosystems",
    title: "Ocean ecosystems",
    sub: "The 269 broad coastal and open-ocean biomes (MEOW/PPOW) — check that 30×30 protects every type of habitat.",
  },
  {
    id: "deep_sea",
    title: "Deep-sea features",
    sub: "Underwater mountains (seamounts) and hydrothermal vents — filterable by deep-sea mining claims.",
  },
];

const defaults: PlanFilterState = {
  scope: "sites",
  strategy: "balanced",
  w_wildlife: 1,
  w_human: 1,
  w_governance: 1,
  human_mode: "threat",
  gov_mode: "enforce",
  dataset_weights: {},
  dataset: "all",
  kind: "all",
  unprotected: true,
  mining: false,
  high_seas: false,
  q: "",
  offset: 0,
};

const state = { ...defaults, dataset_weights: {} as Record<string, number> };
let lastPlan: string | null | undefined;

function savePlan() {
  if (view.page !== "plan") return;
  const changes = Object.entries(state).filter(
    ([key, value]) =>
      (key !== "scope" || view.view !== state.scope) &&
      key !== "offset" &&
      JSON.stringify(value) !== JSON.stringify(defaults[key as keyof PlanFilterState]),
  );
  lastPlan = changes.length ? JSON.stringify(Object.fromEntries(changes)) : null;
  update({ plan: lastPlan }, { silent: true });
}

function restorePlan(raw: string | null) {
  lastPlan = raw;
  lastRenderedFilterScope = null;
  Object.assign(state, defaults, { dataset_weights: {} });
  if (!raw) return;
  try {
    const v = JSON.parse(raw);
    if (!v || typeof v !== "object") return;
    const weight = (w: unknown, max: number): w is number =>
      typeof w === "number" && w >= 0 && w <= max && Number.isInteger(w * 4);
    if (v.scope === "ecosystems" || v.scope === "deep_sea") state.scope = v.scope;
    if (v.strategy === "custom") {
      state.strategy = "custom";
      for (const key of ["w_wildlife", "w_human", "w_governance"] as const)
        if (weight(v[key], 2.5)) state[key] = v[key];
      if (v.human_mode === "conflict") state.human_mode = "conflict";
      if (v.gov_mode === "support") state.gov_mode = "support";
      for (const [id, w] of Object.entries(v.dataset_weights ?? {}))
        if (/^[a-z0-9][a-z0-9_.-]*$/i.test(id) && weight(w, 2)) state.dataset_weights[id] = w;
    } else if (typeof v.strategy === "string" && Object.hasOwn(PRESET_CFG, v.strategy)) {
      const strategy = v.strategy as keyof typeof PRESET_CFG;
      const { w_wildlife, w_human, w_governance, human_mode, gov_mode } = PRESET_CFG[strategy];
      Object.assign(state, { strategy, w_wildlife, w_human, w_governance, human_mode, gov_mode });
    }
    if (["ebsa", "imma", "kba", "isra"].includes(v.dataset)) state.dataset = v.dataset;
    if (["meow", "ppow", "seamount", "vent"].includes(v.kind)) state.kind = v.kind;
    for (const key of ["unprotected", "mining", "high_seas"] as const)
      if (typeof v[key] === "boolean") state[key] = v[key];
    if (typeof v.q === "string") state.q = v.q;
  } catch {
    /* malformed links use defaults */
  }
}

let compareOpen = false;
/** The leaderboard's latest load: the compare jump waits for it, so the table above stops growing first. */
let leaderboardDone: Promise<void> = Promise.resolve();
/** Set while openNeighbourCompare opens the disclosure itself (it draws the table, not the toggle). */
let skipToggleRender = false;

/** The place the leaderboard is limited to (`/plan?place=country:FRA`, partner theme PT-3.2), or null. */
function planPlace(): string | null {
  const p = view.place;
  return p && p !== "world" && p !== DRAWN_ID ? p : null;
}

export function renderPriorities(el: HTMLElement) {
  root = el;
  if (view.plan !== lastPlan) restorePlan(view.plan);
  if (view.view === "ecosystems" || view.view === "deep_sea" || view.view === "sites") {
    state.scope = view.view;
  }
  if (!built) build();
  syncControls();
  renderPlaceFilter();
  leaderboardDone = loadLeaderboard();
  // `/plan?view=compare&place=country:SEN`: open the side-by-side table with Senegal and the
  // countries whose waters touch it (the one-click "Compare with neighbours", PT-3.1).
  if (view.view === "compare" && planPlace()) void openNeighbourCompare(planPlace()!);
}

function build() {
  built = true;
  lastRenderedFilterScope = null;
  clear(root);

  const scopeSwitch = h("div", { class: "scope-switch", role: "group", "aria-label": "Choose what to rank" });
  for (const sc of SCOPE_META) {
    scopeSwitch.append(
      h(
        "button",
        {
          type: "button",
          class: "scope-card",
          "data-scope": sc.id,
          "aria-pressed": String(state.scope === sc.id),
          onclick: () => {
            state.scope = sc.id;
            state.dataset = "all";
            state.kind = "all";
            state.dataset_weights = {};
            state.offset = 0;
            update({ view: sc.id });
            syncControls();
            void loadLeaderboard();
          },
        },
        h(
          "span",
          { class: "scope-head" },
          svgIcon(sc.id, "ui-icon ui-icon-sm"),
          h("span", { class: "scope-title" }, sc.title),
        ),
        h("span", { class: "scope-sub" }, sc.sub),
      ),
    );
  }

  // Controls panel: strategy presets + 3 pillar sliders + direction toggles + dataset weights
  const presetRow = h("div", { class: "preset-row", role: "group", "aria-label": "Strategy presets" });
  for (const [id, cfg] of Object.entries(PRESET_CFG) as [
    Exclude<PriorityStrategy, "custom">,
    (typeof PRESET_CFG)["balanced"],
  ][]) {
    presetRow.append(
      h(
        "button",
        {
          type: "button",
          class: "preset-btn",
          "data-preset": id,
          title: cfg.desc,
          "aria-pressed": String(state.strategy === id),
          onclick: () => {
            state.dataset_weights = {};
            state.strategy = id;
            state.w_wildlife = cfg.w_wildlife;
            state.w_human = cfg.w_human;
            state.w_governance = cfg.w_governance;
            state.human_mode = cfg.human_mode;
            state.gov_mode = cfg.gov_mode;
            state.offset = 0;
            syncControls();
            void loadLeaderboard();
          },
        },
        cfg.label,
      ),
    );
  }

  const sliders = h(
    "div",
    { class: "slider-grid" },
    pillarSlider("wildlife", PILLAR_NAMES.wildlife, "Prioritize protection gaps, habitats, coral, and seamounts."),
    pillarSlider(
      "human",
      PILLAR_NAMES.human,
      "Fishing, shipping, and seabed mining claims.",
      h(
        "div",
        { class: "seg", role: "group", "aria-label": "How Human use affects priority" },
        h(
          "button",
          {
            type: "button",
            class: "seg-btn",
            "data-hmode": "threat",
            onclick: () => {
              state.human_mode = "threat";
              state.strategy = "custom";
              state.offset = 0;
              syncControls();
              void loadLeaderboard();
            },
          },
          "Urgent threat",
        ),
        h(
          "button",
          {
            type: "button",
            class: "seg-btn",
            "data-hmode": "conflict",
            onclick: () => {
              state.human_mode = "conflict";
              state.strategy = "custom";
              state.offset = 0;
              syncControls();
              void loadLeaderboard();
            },
          },
          "Higher conflict / cost",
        ),
      ),
    ),
    pillarSlider(
      "governance",
      PILLAR_NAMES.governance,
      "National rule-of-law & enforcement bands (high seas excluded).",
      h(
        "div",
        { class: "seg", role: "group", "aria-label": "How Governance affects priority" },
        h(
          "button",
          {
            type: "button",
            class: "seg-btn",
            "data-gmode": "enforce",
            onclick: () => {
              state.gov_mode = "enforce";
              state.strategy = "custom";
              state.offset = 0;
              syncControls();
              void loadLeaderboard();
            },
          },
          "Harder to enforce",
        ),
        h(
          "button",
          {
            type: "button",
            class: "seg-btn",
            "data-gmode": "support",
            onclick: () => {
              state.gov_mode = "support";
              state.strategy = "custom";
              state.offset = 0;
              syncControls();
              void loadLeaderboard();
            },
          },
          "Needs support first",
        ),
      ),
    ),
  );

  const dsDetails = h(
    "details",
    { class: "more", id: "plan-ds-details" },
    h("summary", {}, "Fine-tune datasets inside each pillar"),
    h("div", { class: "ds-weight-grid", id: "plan-ds-weights" }),
  );

  const controlsPanel = h(
    "section",
    { class: "panel", "aria-label": "Priority weighting controls" },
    h(
      "div",
      { class: "panel-head" },
      h("h2", {}, "Adjust priority weights"),
      h("span", { class: "muted small", id: "plan-strategy-desc" }, PRESET_CFG.balanced.desc),
    ),
    presetRow,
    h("details", { class: "more", id: "plan-custom" }, h("summary", {}, "Customize weights"), sliders, dsDetails),
  );

  const filterBar = h("div", { class: "filters", id: "plan-filters" });
  const boardPanel = h(
    "section",
    { class: "panel panel-flush", "aria-labelledby": "board-h" },
    h(
      "div",
      { class: "panel-head" },
      h("h2", { id: "board-h" }, "Screening ranking"),
      h("span", { class: "muted small", id: "plan-count" }, ""),
    ),
    // WWF office hours 2026-11-26 [Official]: descriptive analysis, not conservation optimization.
    h(
      "p",
      { class: "muted small", id: "plan-screen-note" },
      "A first screen of global data to choose what to investigate, not advice to protect a site.",
    ),
    h(
      "div",
      // One row: the place filter, then the scope's own filters (renderFilters redraws only those).
      { class: "plan-filter-row", style: "padding: 0 16px 12px" },
      h("div", { id: "plan-place-filter", class: "plan-place-filter" }),
      filterBar,
    ),
    h("div", { id: "plan-table-wrap" }, loading("Ranking priorities…")),
  );

  // Honest-limits bridge to Act 3
  const bridge = h(
    "section",
    { class: "callout callout-bridge", "aria-label": "Limits of global maps" },
    h(
      "div",
      {},
      h("strong", {}, "Global rankings are only a first pass. "),
      "Maps cannot see a local fishery dispute, a pending national management plan, or a Blue Bond deal. Connect your own AI agent via the API on Data & Methods or check verified field findings on Research.",
    ),
    h(
      "div",
      { class: "row-actions" },
      h(
        "a",
        {
          href: "/research",
          class: "btn btn-sm btn-primary",
          onclick: (e: Event) => {
            const me = e as MouseEvent;
            if (me.ctrlKey || me.metaKey) return;
            e.preventDefault();
            update({ page: "research" });
          },
        },
        "Explore Research →",
      ),
      h(
        "a",
        {
          href: "/data#api",
          class: "btn btn-sm",
          onclick: (e: Event) => {
            const me = e as MouseEvent;
            if (me.ctrlKey || me.metaKey) return;
            e.preventDefault();
            update({ page: "data" }, { hash: "#api" });
          },
        },
        "Connect AI agent (MCP) →",
      ),
    ),
  );

  // Secondary country side-by-side comparison disclosure (explicitly NOT a country league table)
  const compareDisclosure = h(
    "details",
    {
      class: "panel",
      id: "plan-compare-wrap",
      ontoggle: (e: Event) => {
        compareOpen = (e.target as HTMLDetailsElement).open;
        if (compareOpen && !skipToggleRender) void renderCompare();
        skipToggleRender = false;
      },
    },
    h(
      "summary",
      { style: "cursor:pointer; font-weight:700; color:var(--heading);" },
      "Compare countries & EEZs side-by-side",
    ),
    h("div", { id: "prio-compare", style: "margin-top:12px;" }),
  );

  root.append(
    h(
      "div",
      { class: "page-inner" },
      h(
        "header",
        { class: "hero" },
        h("span", { class: "eyebrow" }, "Plan 30×30"),
        h("h1", { id: "plan-h" }, "Which areas deserve a closer look?"),
        h(
          "p",
          { class: "hero-text" },
          "Weigh wildlife value, human pressure, and governance to screen which areas deserve a closer look — then shortlist wildlife sites to test their impact on 30×30.",
        ),
      ),
      // the leaderboard's place filter is the shortlist's default scope when a site lies in it
      shortlistPanel(planPlace),
      scopeSwitch,
      controlsPanel,
      boardPanel,
      bridge,
      compareDisclosure,
    ),
  );
  if (state.scope !== lastRenderedFilterScope) {
    lastRenderedFilterScope = state.scope;
    renderFilters();
  }
}

function pillarSlider(id: "wildlife" | "human" | "governance", title: string, help: string, extra?: HTMLElement) {
  const input = h("input", {
    type: "range",
    min: "0",
    max: "2.5",
    step: "0.25",
    value: "1",
    class: "range",
    id: `sl-w-${id}`,
  }) as HTMLInputElement;
  const out = h("span", { id: `sl-v-${id}`, class: "muted" }, "1.0×");
  input.addEventListener("input", () => {
    const v = Number(input.value);
    if (id === "wildlife") state.w_wildlife = v;
    else if (id === "human") state.w_human = v;
    else state.w_governance = v;
    state.strategy = "custom";
    state.offset = 0;
    syncControls();
  });
  input.addEventListener("change", () => void loadLeaderboard());
  return h(
    "div",
    { class: "slider-card", id: `slider-card-${id}` },
    h(
      "div",
      { class: "slider-head" },
      h("span", { class: "slider-title" }, svgIcon(id, "ui-icon ui-icon-sm"), h("label", { for: `sl-w-${id}` }, title)),
      out,
    ),
    input,
    h("p", { class: "muted small" }, help),
    extra ?? null,
  );
}

function syncControls() {
  for (const b of root.querySelectorAll<HTMLButtonElement>("[data-scope]")) {
    b.setAttribute("aria-pressed", String(b.dataset.scope === state.scope));
  }
  for (const b of root.querySelectorAll<HTMLButtonElement>("[data-preset]")) {
    b.setAttribute("aria-pressed", String(b.dataset.preset === state.strategy));
  }
  for (const b of root.querySelectorAll<HTMLButtonElement>("[data-hmode]")) {
    b.setAttribute("aria-pressed", String(b.dataset.hmode === state.human_mode));
  }
  for (const b of root.querySelectorAll<HTMLButtonElement>("[data-gmode]")) {
    b.setAttribute("aria-pressed", String(b.dataset.gmode === state.gov_mode));
  }

  const wMap = { wildlife: state.w_wildlife, human: state.w_human, governance: state.w_governance };
  for (const k of ["wildlife", "human", "governance"] as const) {
    const inp = root.querySelector<HTMLInputElement>(`#sl-w-${k}`);
    const val = root.querySelector<HTMLElement>(`#sl-v-${k}`);
    if (inp) inp.value = String(wMap[k]);
    if (val) val.textContent = `${wMap[k].toFixed(2).replace(/\.00$/, ".0")}×`;
  }

  const govCard = root.querySelector<HTMLElement>("#slider-card-governance");
  const govInp = root.querySelector<HTMLInputElement>("#sl-w-governance");
  if (govCard && govInp) {
    const isEco = state.scope === "ecosystems";
    govInp.disabled = isEco;
    govCard.classList.toggle("muted", isEco);
    const noteEl = govCard.querySelector<HTMLElement>("p");
    if (noteEl) {
      noteEl.textContent = isEco
        ? "Excluded from ranking in Ocean ecosystems (one biome spans many countries); shown for context only."
        : "National rule-of-law & enforcement bands (high seas excluded).";
    }
  }

  const desc = root.querySelector<HTMLElement>("#plan-strategy-desc");
  if (desc) {
    desc.textContent =
      state.strategy === "custom"
        ? "Custom weighting active — compare rank shifts against Balanced 30×30."
        : PRESET_CFG[state.strategy].desc;
  }
  if (state.scope !== lastRenderedFilterScope) {
    lastRenderedFilterScope = state.scope;
    renderFilters();
  }
}

/** "Only in <place>" chip, or a box to limit the leaderboard to one country or sea (PT-3.2).
 *  The choice is the page's `?place=`, so `/plan?place=country:FRA` deep-links to it. */
function renderPlaceFilter() {
  const box = root.querySelector<HTMLElement>("#plan-place-filter");
  if (!box) return;
  clear(box);
  const pid = planPlace();
  if (pid) {
    const name = placeCache.get(pid)?.name ?? pid;
    const nameEl = h("strong", {}, name);
    box.append(
      h(
        "div",
        { class: "place-chip-row" },
        h("span", { class: "muted small" }, "Only in"),
        h(
          "span",
          { class: "chip chip-filter", "data-place": pid },
          nameEl,
          h(
            "button",
            {
              type: "button",
              class: "chip-x",
              "aria-label": `Rank everywhere again, not only in ${name}`,
              onclick: () => update({ place: null, view: view.view === "compare" ? null : view.view }),
            },
            "×",
          ),
        ),
        pid.startsWith("country:")
          ? h(
              "button",
              {
                type: "button",
                class: "btn btn-sm btn-soft",
                id: "plan-neighbours-btn",
                onclick: () => void openNeighbourCompare(pid),
              },
              "Compare with neighbours",
            )
          : null,
      ),
    );
    if (!placeCache.get(pid)?.name)
      void placeDetail(pid).then((p) => {
        if (p?.name) nameEl.textContent = p.name;
      });
    return;
  }
  const input = h("input", {
    type: "search",
    class: "input input-sm",
    id: "pf-place",
    placeholder: "All countries and seas",
    autocomplete: "off",
  }) as HTMLInputElement;
  const list = h("ul", { class: "place-results", role: "listbox", hidden: true, "aria-label": "Places to rank in" });
  let t: ReturnType<typeof setTimeout> | undefined;
  const pick = (p: PlaceSummary) => {
    placeCache.set(p.place_id, { ...p });
    state.offset = 0;
    update({ place: p.place_id });
  };
  onEnterPickFirst(input, pick);
  input.addEventListener("input", () => {
    clearTimeout(t);
    t = setTimeout(async () => {
      clear(list);
      const q = input.value.trim();
      if (q.length < 2) return void (list.hidden = true);
      const res = await pickerSearch(input, q);
      for (const p of res)
        list.append(
          h(
            "li",
            {
              role: "option",
              "aria-selected": "false",
              class: "place-opt",
              tabindex: "0",
              onclick: () => pick(p),
              onkeydown: (e: Event) => {
                const ke = e as KeyboardEvent;
                if (ke.key === "Enter") pick(p);
              },
            },
            h("span", { class: "opt-name" }, p.name),
          ),
        );
      list.hidden = !res.length;
    }, 160);
  });
  box.append(
    h(
      "div",
      { class: "field place-search plan-place-search" },
      h("label", { for: "pf-place" }, "Only in a country or sea"),
      input,
      list,
    ),
  );
}

function renderFilters() {
  const box = root.querySelector<HTMLElement>("#plan-filters");
  if (!box) return;
  clear(box);

  if (state.scope === "sites") {
    const dsSel = h(
      "select",
      { class: "input input-sm", id: "pf-ds" },
      h("option", { value: "all" }, "All wildlife site types"),
      h("option", { value: "ebsa" }, "Ecologically significant (EBSA)"),
      h("option", { value: "imma" }, "Marine mammal habitats (IMMA)"),
      h("option", { value: "kba" }, "Key biodiversity areas (KBA)"),
      h("option", { value: "isra" }, "Shark & ray areas (ISRA)"),
    ) as HTMLSelectElement;
    dsSel.value = state.dataset;
    dsSel.addEventListener("change", () => {
      state.dataset = dsSel.value;
      state.offset = 0;
      void loadLeaderboard();
    });
    box.append(h("label", { class: "field", for: "pf-ds" }, h("span", {}, "Site type"), dsSel));
  } else if (state.scope === "ecosystems") {
    const kSel = h(
      "select",
      { class: "input input-sm", id: "pf-kind" },
      h("option", { value: "all" }, "All ecosystems (coastal + open ocean)"),
      h("option", { value: "meow" }, "Coastal & shelf (MEOW)"),
      h("option", { value: "ppow" }, "Open ocean (PPOW)"),
    ) as HTMLSelectElement;
    kSel.value = state.kind;
    kSel.addEventListener("change", () => {
      state.kind = kSel.value;
      state.offset = 0;
      void loadLeaderboard();
    });
    box.append(h("label", { class: "field", for: "pf-kind" }, h("span", {}, "Biome group"), kSel));
  } else {
    const kSel = h(
      "select",
      { class: "input input-sm", id: "pf-kind" },
      h("option", { value: "all" }, "Seamounts & hydrothermal vents"),
      h("option", { value: "seamount" }, "Underwater mountains (seamounts)"),
      h("option", { value: "vent" }, "Deep-sea hot springs (vents)"),
    ) as HTMLSelectElement;
    kSel.value = state.kind;
    kSel.addEventListener("change", () => {
      state.kind = kSel.value;
      state.offset = 0;
      void loadLeaderboard();
    });
    box.append(h("label", { class: "field", for: "pf-kind" }, h("span", {}, "Feature type"), kSel));
  }

  const searchInp = h("input", {
    type: "search",
    id: "pf-q",
    class: "input input-sm",
    placeholder: "Filter by name or place…",
    value: state.q,
  }) as HTMLInputElement;
  let t: ReturnType<typeof setTimeout> | undefined;
  searchInp.addEventListener("input", () => {
    clearTimeout(t);
    t = setTimeout(() => {
      state.q = searchInp.value;
      state.offset = 0;
      void loadLeaderboard();
    }, 180);
  });
  box.append(h("label", { class: "field", for: "pf-q" }, h("span", {}, "Search"), searchInp));

  if (state.scope !== "ecosystems") {
    const unpCb = h("input", {
      type: "checkbox",
      id: "pf-unp",
      class: "cb",
      checked: state.unprotected,
    }) as HTMLInputElement;
    unpCb.addEventListener("change", () => {
      state.unprotected = unpCb.checked;
      state.offset = 0;
      void loadLeaderboard();
    });
    box.append(h("label", { class: "check", for: "pf-unp" }, unpCb, h("span", {}, "Under 0.1% protected on paper")));

    const hsCb = h("input", {
      type: "checkbox",
      id: "pf-hs",
      class: "cb",
      checked: state.high_seas,
    }) as HTMLInputElement;
    hsCb.addEventListener("change", () => {
      state.high_seas = hsCb.checked;
      state.offset = 0;
      void loadLeaderboard();
    });
    box.append(h("label", { class: "check", for: "pf-hs" }, hsCb, h("span", {}, "High seas only")));
  }

  if (state.scope === "deep_sea") {
    const mineCb = h("input", {
      type: "checkbox",
      id: "pf-mine",
      class: "cb",
      checked: state.mining,
    }) as HTMLInputElement;
    mineCb.addEventListener("change", () => {
      state.mining = mineCb.checked;
      state.offset = 0;
      void loadLeaderboard();
    });
    box.append(h("label", { class: "check", for: "pf-mine" }, mineCb, h("span", {}, "Inside mining claims")));
  }
}

function renderDatasetWeights(datasets: PrioritiesResponse["datasets"], current: Record<string, number>) {
  const box = root.querySelector<HTMLElement>("#plan-ds-weights");
  if (!box) return;
  clear(box);
  for (const d of datasets) {
    const cur = state.dataset_weights[d.id] ?? current[d.id] ?? d.default_weight;
    const cb = h("input", { type: "checkbox", class: "cb", checked: cur > 0 }) as HTMLInputElement;
    const rng = h("input", {
      type: "range",
      class: "range",
      min: "0.25",
      max: "2",
      step: "0.25",
      value: String(cur > 0 ? cur : d.default_weight),
      disabled: cur <= 0,
      "aria-label": `Weight for ${d.label}`,
    }) as HTMLInputElement;
    cb.addEventListener("change", () => {
      state.dataset_weights[d.id] = cb.checked ? Number(rng.value) || d.default_weight : 0;
      state.strategy = "custom";
      state.offset = 0;
      syncControls();
      void loadLeaderboard();
    });
    rng.addEventListener("change", () => {
      state.dataset_weights[d.id] = Number(rng.value);
      state.strategy = "custom";
      state.offset = 0;
      syncControls();
      void loadLeaderboard();
    });
    const pillarName =
      d.pillar === "wildlife"
        ? PILLAR_NAMES.wildlife
        : d.pillar === "human"
          ? PILLAR_NAMES.human
          : PILLAR_NAMES.governance;
    box.append(
      h(
        "div",
        { class: "ds-weight-item" },
        h("label", {}, cb, h("span", {}, h("strong", {}, d.label), h("span", { class: "cell-sub" }, pillarName))),
        rng,
      ),
    );
  }
}

async function loadLeaderboard() {
  const wrap = root.querySelector<HTMLElement>("#plan-table-wrap");
  if (!wrap) return;
  const my = ++seq;
  clear(wrap);
  wrap.append(loading("Ranking priorities…"));

  savePlan();
  const dwPairs = Object.entries(state.dataset_weights)
    .map(([id, w]) => `${id}:${w}`)
    .join(",");

  let res: PrioritiesResponse;
  try {
    res = await getPriorities({
      scope: state.scope,
      strategy: state.strategy,
      w_wildlife: state.w_wildlife,
      w_human: state.w_human,
      w_governance: state.w_governance,
      human_mode: state.human_mode,
      gov_mode: state.gov_mode,
      dataset_weights: dwPairs || undefined,
      dataset: state.scope === "sites" && state.dataset !== "all" ? state.dataset : undefined,
      kind: state.scope !== "sites" && state.kind !== "all" ? state.kind : undefined,
      unprotected: state.scope !== "ecosystems" && state.unprotected ? true : undefined,
      mining: state.scope === "deep_sea" && state.mining ? true : undefined,
      high_seas: state.scope !== "ecosystems" && state.high_seas ? true : undefined,
      q: state.q.trim() || undefined,
      place_id: planPlace() ?? undefined,
      limit: 50,
      offset: state.offset,
    });
  } catch (e) {
    if (my !== seq) return;
    clear(wrap);
    const errMsg =
      e instanceof api.ApiError && e.status === 404
        ? "Could not load priorities (404 Not Found). Restart or redeploy the backend server so the /api/v2/priorities endpoint is active."
        : `Could not load priorities: ${(e as Error).message}`;
    wrap.append(errorBox(errMsg));
    return;
  }
  if (my !== seq) return;
  noteRelease(res);
  renderDatasetWeights(res.datasets, res.dataset_weights);

  const countEl = root.querySelector<HTMLElement>("#plan-count");
  if (countEl) {
    countEl.textContent = `${res.total.toLocaleString("en-GB")} ranked in this scope${res.top_pick_threshold ? ` · High under every strategy = top ${res.top_pick_threshold} under all 4 strategies` : ""}`;
  }

  clear(wrap);
  if (!res.rows.length) {
    wrap.append(h("div", { style: "padding: 0 16px 16px" }, emptyBox("No items match those filters.")));
    return;
  }

  const table = h(
    "table",
    { class: "table", id: "priorities-table" },
    h("caption", { class: "sr-only" }, "Screening ranking on 3 pillars"),
    h(
      "thead",
      {},
      h(
        "tr",
        {},
        h("th", { scope: "col" }, "Screening rank"),
        h("th", { scope: "col" }, "Area / Site"),
        h("th", { scope: "col" }, PILLAR_NAMES.wildlife),
        h("th", { scope: "col" }, PILLAR_NAMES.human),
        h("th", { scope: "col" }, PILLAR_NAMES.governance),
        h("th", { scope: "col" }, h("span", { class: "sr-only" }, "Actions")),
      ),
    ),
  );
  const tbody = h("tbody", {});
  for (const r of res.rows) tbody.append(priorityRow(r));
  table.append(tbody);

  const pager = h(
    "div",
    { class: "table-note" },
    h("span", {}, `Showing ${res.offset + 1}–${res.offset + res.rows.length} of ${res.total.toLocaleString("en-GB")}`),
    res.offset > 0
      ? h(
          "button",
          {
            type: "button",
            class: "btn btn-sm",
            onclick: () => {
              state.offset = Math.max(0, state.offset - 50);
              void loadLeaderboard();
            },
          },
          "← Previous",
        )
      : null,
    res.next_offset !== null
      ? h(
          "button",
          {
            type: "button",
            class: "btn btn-sm",
            onclick: () => {
              state.offset = res.next_offset!;
              void loadLeaderboard();
            },
          },
          "Next 50 →",
        )
      : null,
  );

  wrap.append(h("div", { class: "table-wrap" }, table), pager);
}

function deltaNode(delta: number) {
  if (state.strategy === "balanced" || delta === 0)
    return h("span", { class: "rank-delta delta-flat", title: "Same rank as Balanced 30×30" }, "—");
  if (delta > 0)
    return h("span", { class: "rank-delta delta-up", title: `Up ${delta} places vs Balanced 30×30` }, `↑${delta}`);
  return h(
    "span",
    { class: "rank-delta delta-down", title: `Down ${Math.abs(delta)} places vs Balanced 30×30` },
    `↓${Math.abs(delta)}`,
  );
}

function priorityRow(r: PriorityRow) {
  const rankCell = h(
    "td",
    { class: "rank-cell" },
    h(
      "div",
      {},
      h("span", { class: "rank-num", title: "Screening rank under the current weights" }, `#${r.rank}`),
      deltaNode(r.rank_delta_vs_balanced),
    ),
    r.top_pick_across_strategies
      ? h(
          "span",
          {
            class: "badge-top-pick",
            title: "Stays near the top whether you prioritize urgency, support, or wildlife",
          },
          "High under every strategy",
        )
      : null,
  );

  const placeNames = r.places?.length
    ? r.places.map((p) => p.name).join(", ")
    : r.place_names?.length
      ? r.place_names.join(", ")
      : "";
  const badges: Node[] = [];
  if (r.brief_ids?.length) {
    badges.push(
      h(
        "a",
        {
          href: briefHref(r.brief_ids[0]),
          class: "pill pill-accent",
          onclick: (e: Event) => {
            const me = e as MouseEvent;
            if (me.ctrlKey || me.metaKey) return;
            e.preventDefault();
            update({ page: "research", view: `brief:${r.brief_ids[0]}` });
          },
        },
        "Brief",
      ),
    );
  }
  if (r.evidence_count > 0) {
    const pid = r.place_ids[0] ?? "";
    badges.push(
      h(
        "a",
        {
          href: pid ? `/research?place=${encodeURIComponent(pid)}` : "/research",
          class: "pill pill-good",
          onclick: (e: Event) => {
            const me = e as MouseEvent;
            if (me.ctrlKey || me.metaKey) return;
            e.preventDefault();
            update({ page: "research", place: pid || null, view: null });
          },
        },
        `Evidence (${r.evidence_count})`,
      ),
    );
  }

  const nameEl =
    r.shortlistable || state.scope === "deep_sea"
      ? h(
          "button",
          {
            type: "button",
            class: "link-btn plan-site-link",
            onclick: () => openRowOnMap(r),
          },
          r.name,
        )
      : h("div", {}, r.name);

  const nameCell = h(
    "th",
    { scope: "row", class: "cell-name" },
    nameEl,
    h("span", { class: "cell-sub" }, [r.dataset.toUpperCase(), placeNames].filter(Boolean).join(" · ")),
    badges.length ? h("div", { class: "site-status", style: "margin-top:4px;" }, ...badges) : null,
  );

  // Pillar 1: Wildlife value
  const wTop = isMissing(r.protected_share)
    ? h("div", {}, "Protection not measured")
    : r.protected_share! < 0.001
      ? h("div", { class: "cell-visual" }, h("span", { class: "pill pill-gap" }, "Almost no protection on paper"))
      : h(
          "div",
          { class: "cell-visual" },
          h("span", {}, `${share(r.protected_share!)} protected`),
          h(
            "div",
            { class: "mini-bar" },
            bar(r.protected_share! * 100, { label: `${share(r.protected_share!)} protected`, tone: "goal" }),
          ),
        );
  const wFacts: string[] = [];
  if (!isMissing(r.area_km2)) wFacts.push(km2(r.area_km2!));
  if (r.coral_km2 && r.coral_km2 > 0) wFacts.push(`${km2(r.coral_km2)} coral`);
  if (r.seamount_count && r.seamount_count > 0) wFacts.push(`${r.seamount_count} seamounts`);
  if (r.kind === "vent" && r.active !== null) wFacts.push(r.active ? "Active vent" : "Inactive vent");
  const wSub = [wFacts.join(" · "), r.pillars.wildlife.note].filter(Boolean).join(" · ");
  const wCell = h("td", {}, wTop, wSub ? h("span", { class: "cell-sub" }, wSub) : null);

  // Pillar 2: Human use
  const hPills: Node[] = [];
  if (!isMissing(r.fishing_intensity)) {
    const f = r.fishing_intensity!;
    const fCls = f >= 5 ? "pill-bad" : f >= 0.5 ? "pill-warn" : "pill-core";
    hPills.push(h("span", { class: `pill ${fCls}` }, `${f.toFixed(2)} fishing h/km²/yr (GFW)`));
  }
  if (r.in_mining_claim === true)
    hPills.push(
      h("span", { class: "pill pill-mining" }, `Mining claim (${(r.mining_types ?? []).join(", ") || "ISA"})`),
    );
  else if (r.in_mining_claim === false) hPills.push(h("span", { class: "pill pill-core" }, "No mining claim (ISA)"));
  const hCell = h(
    "td",
    {},
    hPills.length
      ? h("div", { class: "cell-pills" }, ...hPills)
      : h("span", { class: "muted" }, "No human-use data measured here"),
    r.pillars.human.note && r.pillars.human.datasets_used > 0
      ? h("span", { class: "cell-sub" }, r.pillars.human.note)
      : null,
  );

  // Pillar 3: Governance
  const bandPillCls = (band: string) =>
    band === "High"
      ? "pill-good"
      : band === "Moderate-high"
        ? "pill-accent"
        : band === "Moderate-low"
          ? "pill-warn"
          : band === "Low"
            ? "pill-bad"
            : "pill-core";
  const gov = r.governance;
  const gCell = h("td", {});
  if (gov.scope === "high_seas") {
    gCell.append(
      h("span", { class: "pill pill-accent" }, "International waters"),
      h("span", { class: "cell-sub" }, HIGH_SEAS_GOVERNANCE),
    );
    if (gov.note) gCell.append(h("span", { class: "cell-sub" }, gov.note));
  } else if (gov.countries?.length > 1) {
    const list = h("div", { class: "gov-bands" });
    for (const c of gov.countries.slice(0, 4)) {
      list.append(
        h(
          "div",
          { class: "gov-band-row" },
          h("span", {}, c.name),
          c.band
            ? h(
                "span",
                { class: `pill ${bandPillCls(c.band)}` },
                `${c.band}${c.wgi_se ? ` (±${c.wgi_se.toFixed(2)})` : ""}`,
              )
            : h("span", { class: "muted" }, "Not measured"),
        ),
      );
    }
    if (gov.countries.length > 4) list.append(h("span", { class: "muted" }, `+ ${gov.countries.length - 4} more`));
    gCell.append(list);
    if (gov.note) gCell.append(h("span", { class: "cell-sub" }, gov.note));
  } else if (gov.countries?.length === 1) {
    const c = gov.countries[0];
    gCell.append(
      h(
        "div",
        { class: "cell-pills" },
        h("span", {}, c.name),
        c.band
          ? h("span", { class: `pill ${bandPillCls(c.band)}` }, c.band)
          : h("span", { class: "muted" }, "Not measured"),
      ),
    );
    const subParts: string[] = [];
    if (c.band && c.wgi_rl !== null)
      subParts.push(
        `WGI ${c.wgi_rl >= 0 ? "+" : ""}${c.wgi_rl.toFixed(2)}${c.wgi_se ? ` ± ${c.wgi_se.toFixed(2)}` : ""}`,
      );
    if (r.pillars.governance.note) subParts.push(r.pillars.governance.note);
    if (subParts.length) gCell.append(h("span", { class: "cell-sub" }, subParts.join(" · ")));
  } else {
    gCell.append(h("span", { class: "muted" }, gov.label || "Not measured"));
  }

  const actions = h(
    "td",
    { class: "cell-actions" },
    r.shortlistable ? shortlistButton(r.id, r.name) : null,
    h(
      "button",
      {
        type: "button",
        class: "btn btn-sm",
        onclick: () => openRowOnMap(r),
      },
      "On map",
    ),
  );

  return h("tr", {}, rankCell, nameCell, wCell, hCell, gCell, actions);
}

function openRowOnMap(r: PriorityRow) {
  const isSiteOrDeep = r.shortlistable || state.scope === "deep_sea";
  const siteParam = isSiteOrDeep ? (siteKey(r.dataset, r.id) ?? r.id) : null;
  let targetLayer: string | null = null;
  if (siteParam) {
    sitePreviewCache.set(siteParam, {
      key: siteParam,
      dataset: r.dataset,
      id: r.id,
      name: r.name,
      kind: r.kind,
      area_km2: r.area_km2,
      protected_share: r.protected_share,
      is_gap: r.is_gap,
      highly_protected_share: r.highly_protected_share,
      mpatlas_level: r.mpatlas_level,
      fishing_intensity: r.fishing_intensity,
      fishing_hours: r.fishing_hours,
      in_mining_claim: r.in_mining_claim,
      mining_types: r.mining_types,
      depth_m: r.depth_m,
      peak_depth_m: r.peak_depth_m,
      active: r.active,
      bbox: r.bbox,
      places: (r.places ?? []).map((p) => ({ id: p.place_id, name: p.name })),
      governanceNote: r.governance?.label ?? null,
    });
    if (state.scope === "deep_sea") targetLayer = r.kind === "vent" ? "vents" : "seamounts";
    else if (r.dataset) targetLayer = r.dataset;
  }
  let nextLayers: string[] | undefined;
  if (targetLayer) {
    if (!view.layers.length) {
      nextLayers = state.scope === "deep_sea" ? ["wdpa-mpa", targetLayer] : ["wdpa-mpa", "gaps", targetLayer];
    } else if (!view.layers.includes(targetLayer)) {
      nextLayers = [targetLayer, ...view.layers];
    }
  }
  openDetails();
  update({
    page: "map",
    place: r.place_ids[0] ?? view.place,
    site: siteParam,
    at: null,
    ...(nextLayers ? { layers: nextLayers, lens: null } : {}),
  });
  if (!siteParam && r.bbox) document.dispatchEvent(new CustomEvent("v2zoom", { detail: { bbox: r.bbox } }));
}

function openOnMap(place: string | null, bbox: BBox | null, site: string | null) {
  openDetails();
  update({ page: "map", place: place ?? view.place, site, at: null });
  if (bbox) document.dispatchEvent(new CustomEvent("v2zoom", { detail: { bbox } }));
}

// ---------------------------------------------------------------- Secondary: Compare countries side-by-side

const DEFAULT_COMPARE = [
  "eez:8325",
  "country:AUS",
  "country:IDN",
  "country:PHL",
  "country:FRA",
  "country:BRA",
  "country:NOR",
  "country:SEN",
  "highseas:all",
];
let compareIds = [...DEFAULT_COMPARE];

interface Axis {
  id: string;
  label: string;
}
const AXES: Axis[] = [
  { id: "pct_protected", label: "% protected (MPAs + OECMs)" },
  { id: "gap30", label: "Still to protect for 30%" },
  { id: "pct_highly_protected", label: "Strictly protected (MPAtlas)" },
  { id: "pct_important_protected", label: "Wildlife areas covered" },
  { id: "dark.dark_fleet_share_2017_2025", label: "Unmonitored fishing share" },
  { id: "wgi.rl", label: "Rule of law (estimate)" },
  { id: "iuu.overall", label: "Illegal fishing risk (1 best – 5 worst)" },
  { id: "ohi.index", label: "Ocean health score" },
  { id: "seamounts.count", label: "Underwater mountains (count)" },
  { id: "ports.distance_km_median", label: "Distance to nearest port (km)" },
];
let axisX = "pct_protected";
let axisY = "wgi.rl";

/** What a compare header says under its label: what the share is of. */
const AXIS_NOTES: Record<string, string> = {
  pct_highly_protected: "Fully or highly protected",
  pct_important_protected: "Important habitats inside MPAs and OECMs",
};

/** One /api/compare row per place: value, status and (strict) the share of recorded protection with a
 *  known MPAtlas level (data_coverage; one denominator since release 2026-12-15.1). */
type ShareRow = { value: number | null; status: string; coverage: number | null; unresolvedKm2?: number };

interface CompareData {
  pct: Map<
    string,
    { value: number | null; status: string; name: string; target?: Target30 | null; targetFailed?: boolean }
  >;
  /** pct_highly_protected and pct_important_protected, by indicator then place. */
  shares: Map<string, Map<string, ShareRow>>;
  ctx: Map<string, ContextResponse | null>;
}

const metricOf = (ctx: ContextResponse | null | undefined, id: string): Metric | null => {
  if (!ctx) return null;
  for (const c of Object.values(ctx.cards ?? {})) {
    const m = (c as { metrics?: Metric[] }).metrics?.find((x) => x.metric_id === id);
    if (m) return m;
  }
  return null;
};

function axisValue(d: CompareData, id: string, axis: string): { v: number | null; status: string; text: string } {
  if (axis === "gap30") {
    // Distance to 30% in share points (0 when met), with the km² in the text.
    const t = d.pct.get(id)?.target;
    if (!t && d.pct.get(id)?.targetFailed) return { v: null, status: "load_error", text: statusLabel("load_error") };
    if (!t || t.gap_share === null || t.gap_share === undefined)
      return { v: null, status: t?.status ?? "not_assessed", text: statusLabel(t?.status ?? "not_assessed") };
    const pts = t.gap_share * 100;
    return {
      v: pts,
      status: "available",
      text: t.met ? "Goal met" : `${pts.toFixed(1)} pts · ${km2(t.gap_km2 ?? 0)}`,
    };
  }
  if (axis === "pct_protected") {
    const r = d.pct.get(id);
    return {
      v: r?.value ?? null,
      status: r?.status ?? "not_assessed",
      text: isMissing(r?.value) ? statusLabel(r?.status) : share(r!.value as number),
    };
  }
  if (axis === "pct_highly_protected" || axis === "pct_important_protected") {
    // Missing is a status, never 0 (no row, no value, or no area to share).
    const r = d.shares.get(axis)?.get(id);
    if (!r || isMissing(r.value)) {
      const st = r?.status && r.status !== "ok" && r.status !== "partial" ? r.status : "not_assessed";
      return { v: null, status: st, text: statusLabel(st) };
    }
    return { v: r.value as number, status: r.status, text: share(r.value as number) };
  }
  const ctx = d.ctx.get(id);
  const m =
    metricOf(ctx, axis) ?? (axis === "dark.dark_fleet_share_2017_2025" ? metricOf(ctx, "dark.dark_fleet_share") : null);
  if (!m) {
    const st = ctx ? "not_assessed" : "load_error";
    return { v: null, status: st, text: statusLabel(st) };
  }
  return { v: typeof m.value === "number" ? m.value : null, status: m.status, text: metricValue(m) };
}

/** Fill the side-by-side table with a country and the countries whose waters touch it. */
async function openNeighbourCompare(placeId: string) {
  const wrap = root.querySelector<HTMLDetailsElement>("#plan-compare-wrap");
  if (!wrap) return;
  try {
    const res = await getCompare([placeId], "pct_protected", true);
    compareIds = [placeId, ...(res.neighbours?.added ?? [])];
    compareNote =
      res.neighbours?.status === "ok"
        ? res.neighbours.added.length
          ? `${res.rows.find((r) => r.place_id === placeId)?.name ?? placeId} and the ${res.neighbours.added.length} countries whose waters touch its own (on a grid of about 11 km).`
          : "No other country's waters touch this place."
        : "Neighbour comparison unavailable.";
  } catch (e) {
    compareNote = `Could not find the neighbours: ${(e as Error).message}`;
  }
  compareSort = null;
  if (!wrap.open) {
    skipToggleRender = true; // drawn below, once
    wrap.open = true;
  }
  compareOpen = true;
  // Jump only once the table is drawn and the leaderboard above has loaded: before that, both
  // still change height and the jump lands short (2026-12-14). The sticky shortlist
  // gauge covers the top of the page, so keep the heading below it.
  await Promise.all([renderCompare(), leaderboardDone.catch(() => undefined)]);
  const gauge = root.querySelector<HTMLElement>(".shortlist.is-active");
  const margin = (gauge?.offsetHeight ?? 0) + 16;
  // Scroll the page's own scroller, not scrollIntoView: that also scrolls the (overflow: hidden)
  // document, which pushed the top navigation bar off the screen (2026-12-14).
  const scroller = wrap.closest<HTMLElement>(".page-scroll");
  if (!scroller) return;
  const top = wrap.getBoundingClientRect().top - scroller.getBoundingClientRect().top + scroller.scrollTop;
  scroller.scrollTo({ top: Math.max(0, top - margin), behavior: "smooth" });
}

let compareNote: string | null = null;
/** The place just added: its row is marked once so the eye finds it. */
let compareFlash: string | null = null;
let cmpSeq = 0;
let compareSort: { col: string; dir: "asc" | "desc" } | null = null;
const COMPARE_COLS = [
  "pct_protected",
  "gap30",
  "pct_highly_protected",
  "pct_important_protected",
  "seamounts.count",
  "dark.dark_fleet_share_2017_2025",
  "wgi.rl",
  "iuu.overall",
];

function drawCompareTable(tableWrap: HTMLElement, data: CompareData, nameOf: (id: string) => string) {
  const sortedIds = [...compareIds];
  if (compareSort) {
    const { col, dir } = compareSort;
    sortedIds.sort((a, b) => {
      if (col === "place") {
        const cmpNames = nameOf(a).localeCompare(nameOf(b), "en", { sensitivity: "base" });
        return dir === "asc" ? cmpNames : -cmpNames;
      }
      const va = axisValue(data, a, col).v;
      const vb = axisValue(data, b, col).v;
      if (va === null && vb === null) return 0;
      if (va === null) return 1;
      if (vb === null) return -1;
      return dir === "asc" ? va - vb : vb - va;
    });
  }

  const sortTh = (col: string, label: string, defaultDir: "asc" | "desc", note?: string) => {
    const active = compareSort?.col === col;
    const ariaSort = active ? (compareSort!.dir === "asc" ? "ascending" : "descending") : "none";
    const indicator = active ? (compareSort!.dir === "asc" ? "▲" : "▼") : "⇅";
    return h(
      "th",
      { scope: "col", "aria-sort": ariaSort },
      h(
        "button",
        {
          type: "button",
          class: `sort-btn${active ? " is-sorted" : ""}`,
          "data-sort-col": col,
          onclick: () => {
            compareSort = active ? { col, dir: compareSort!.dir === "asc" ? "desc" : "asc" } : { col, dir: defaultDir };
            drawCompareTable(tableWrap, data, nameOf);
          },
        },
        h("span", {}, label),
        h("span", { class: "sort-ind", "aria-hidden": "true" }, indicator),
      ),
      note ? h("span", { class: "cell-sub muted small" }, note) : null,
    );
  };

  const table = h(
    "table",
    { class: "table", id: "compare-table" },
    h("caption", { class: "sr-only" }, "Places side by side"),
    h(
      "thead",
      {},
      h(
        "tr",
        {},
        sortTh("place", "Place", "asc"),
        ...COMPARE_COLS.map((c) => sortTh(c, AXES.find((a) => a.id === c)?.label ?? c, "desc", AXIS_NOTES[c])),
        h("th", { scope: "col" }, h("span", { class: "sr-only" }, "Actions")),
      ),
    ),
  );
  const tb = h("tbody", {});
  for (const id of sortedIds) {
    tb.append(
      h(
        "tr",
        { "data-place": id, class: id === compareFlash ? "is-new" : null },
        h("th", { scope: "row", class: "cell-name" }, nameOf(id)),
        ...COMPARE_COLS.map((c) => {
          const a = axisValue(data, id, c);
          if (a.v === null)
            return h("td", { class: "num" }, statusPill(a.status === "available" ? "not_assessed" : a.status));
          // Distance to 30%: points on top, km² below, so the table fits 1920 px with the
          // scatter beside it (it was 113 px too wide on one line).
          const t = c === "gap30" ? data.pct.get(id)?.target : null;
          if (t && !t.met)
            return h(
              "td",
              { class: "num" },
              `${a.v.toFixed(1)} pts`,
              h("span", { class: "cell-sub muted small" }, km2(t.gap_km2 ?? 0)),
            );
          // Strict (a share of the whole place): say how much of its protection has a known level
          // when not all, and the unresolved area (never a bare 0%: "0.0% confirmed").
          const sr = c === "pct_highly_protected" ? data.shares.get(c)?.get(id) : null;
          const cov = sr?.coverage;
          const unres = sr?.unresolvedKm2 ?? 0;
          const subs = [
            typeof cov === "number" && cov < 0.995 ? `Level known for ${share(cov)}` : null,
            unres > 0 ? `${km2(unres)} unresolved` : null,
          ].filter((x): x is string => !!x);
          if (subs.length)
            return h(
              "td",
              { class: "num" },
              unres > 0 && a.v === 0 ? `${a.text} confirmed` : a.text,
              ...subs.map((t) => h("span", { class: "cell-sub muted small" }, t)),
            );
          return h("td", { class: "num" }, a.text);
        }),
        h(
          "td",
          { class: "cell-actions" },
          h(
            "button",
            {
              type: "button",
              class: "btn btn-sm",
              onclick: () => openOnMap(id, null, null),
              "aria-label": `Open ${nameOf(id)} on the map`,
            },
            "Map",
          ),
          id.startsWith("country:")
            ? h(
                "button",
                {
                  type: "button",
                  class: "btn btn-sm",
                  "data-neighbours": id,
                  onclick: () => void openNeighbourCompare(id),
                  "aria-label": `Compare ${nameOf(id)} with its neighbours`,
                  title: "Replace the table with this country and the countries whose waters touch it",
                },
                "Neighbours",
              )
            : null,
          h(
            "button",
            {
              type: "button",
              class: "mini-btn",
              "aria-label": `Remove ${nameOf(id)} from the comparison`,
              onclick: () => {
                compareIds = compareIds.filter((x) => x !== id);
                compareNote = null;
                void renderCompare();
              },
            },
            "×",
          ),
        ),
      ),
    );
  }
  table.append(tb);
  clear(tableWrap);
  tableWrap.append(table);
}

async function renderCompare() {
  const box = root.querySelector<HTMLElement>("#prio-compare");
  if (!box) return;
  const my = ++cmpSeq;
  clear(box);
  box.append(loading());
  let data: CompareData;
  let failed: boolean;
  try {
    const [cmp, strict, important, ctxs, indicators] = await Promise.all([
      getCompare(compareIds).catch(() => null),
      getCompare(compareIds, "pct_highly_protected").catch(() => null),
      getCompare(compareIds, "pct_important_protected").catch(() => null),
      Promise.all(compareIds.map((id) => getContext(id).catch(() => null))),
      // The unresolved strict area per place (/api/compare rows do not carry it), so a 0% strict
      // is never shown bare where MPAtlas zones share one shape with conflicting levels.
      Promise.all(compareIds.map((id) => api.getIndicators([id]).catch(() => null))),
    ]);
    if (my !== cmpSeq) return;
    const unresolvedBy = new Map(
      compareIds.map((id, i) => [
        id,
        indicators[i]?.indicators.find((x) => x.indicator === "pct_highly_protected")?.unresolved_km2 ?? 0,
      ]),
    );
    const shares: CompareData["shares"] = new Map();
    for (const [ind, res] of [
      ["pct_highly_protected", strict],
      ["pct_important_protected", important],
    ] as const) {
      const m = new Map<string, ShareRow>();
      for (const r of res?.rows ?? [])
        m.set(r.place_id, {
          value: r.value,
          status: r.status,
          coverage: r.data_coverage ?? null,
          unresolvedKm2: ind === "pct_highly_protected" ? (unresolvedBy.get(r.place_id) ?? 0) : 0,
        });
      shares.set(ind, m);
    }
    const pct: CompareData["pct"] = new Map();
    for (const r of cmp?.rows ?? [])
      pct.set(r.place_id, { value: r.value, status: r.status, name: r.name, target: r.target_30 ?? null });
    // A failed request is not evidence that a source never assessed this place.
    failed = !cmp || !strict || !important || ctxs.some((c) => !c) || indicators.some((r) => !r);
    compareIds.forEach((id, i) => {
      if (!cmp) {
        const r = indicators[i]?.indicators.find((x) => x.indicator === "pct_protected");
        pct.set(id, {
          value: typeof r?.value === "number" ? r.value : null,
          status: r?.status ?? "load_error",
          name: id,
          targetFailed: true,
        });
      }
      for (const [k, m] of shares) {
        if ((k === "pct_highly_protected" ? strict : important) || m.has(id)) continue;
        const x = indicators[i]?.indicators.find((y) => y.indicator === k);
        m.set(id, {
          value: typeof x?.value === "number" ? x.value : null,
          status: x?.status ?? "load_error",
          coverage: x?.data_coverage ?? null,
          unresolvedKm2: x?.unresolved_km2 ?? 0,
        });
      }
    });
    data = { pct, shares, ctx: new Map(compareIds.map((id, i) => [id, ctxs[i]])) };
  } catch (e) {
    if (my !== cmpSeq) return;
    clear(box);
    box.append(errorBox((e as Error).message));
    return;
  }
  if (my !== cmpSeq) return;
  clear(box);
  const nameOf = (id: string) => data.ctx.get(id)?.name ?? data.pct.get(id)?.name ?? placeCache.get(id)?.name ?? id;
  const tableWrap = h("div", { class: "table-wrap" });
  drawCompareTable(tableWrap, data, nameOf);
  const left = h(
    "div",
    { class: "panel panel-flush" },
    h(
      "div",
      { class: "panel-head" },
      h("h3", {}, "Side by side"),
      h("span", { class: "muted small" }, "Click any column header to sort · each measure stays in its own unit"),
    ),
    compareNote ? h("p", { class: "muted small compare-note", id: "compare-note", role: "status" }, compareNote) : null,
    failed
      ? h(
          "div",
          { class: "callout", role: "status" },
          "Some comparison data could not load. ",
          h("button", { type: "button", class: "link-btn", onclick: () => void renderCompare() }, "Retry"),
        )
      : null,
    addPlaceBox(),
    tableWrap,
  );
  const sel = (id: string, value: string, onChange: (v: string) => void) => {
    const s = h("select", { id, class: "input input-sm" }, ...AXES.map((a) => h("option", { value: a.id }, a.label)));
    s.value = value;
    s.addEventListener("change", () => onChange(s.value));
    return s;
  };
  const scatterBox = h("div", { class: "scatter-box" });
  const drawScatter = () => {
    clear(scatterBox);
    scatterBox.append(scatter(data, nameOf));
  };
  const right = h(
    "div",
    { class: "panel" },
    h("h3", {}, "Compare two measures directly"),
    h(
      "div",
      { class: "scatter-layout" },
      h(
        "div",
        { class: "scatter-controls" },
        h(
          "div",
          { class: "filters" },
          h(
            "label",
            { class: "field", for: "ax-x" },
            h("span", {}, "Across (x)"),
            sel("ax-x", axisX, (v) => ((axisX = v), drawScatter())),
          ),
          h(
            "label",
            { class: "field", for: "ax-y" },
            h("span", {}, "Up (y)"),
            sel("ax-y", axisY, (v) => ((axisY = v), drawScatter())),
          ),
        ),
        h(
          "p",
          { class: "muted small" },
          "Places without a value for either measure are listed under the chart, never drawn at zero.",
        ),
      ),
      scatterBox,
    ),
  );
  drawScatter();
  box.append(h("div", { class: "compare-grid" }, left, right));
  // After an add the field was redrawn: keep the cursor in it so the next country can be typed.
  if (compareFlash) {
    compareFlash = null;
    box.querySelector<HTMLInputElement>("#cmp-add")?.focus({ preventScroll: true });
  }
}

/** Place lookup for the Plan pickers. A name the index does not hold as typed (a French name such
 *  as "Espagne", a typo) only comes back as did_you_mean; offer those rather than nothing. The
 *  matches are kept per input so Enter can take the first one. */
const pickerMatches = new WeakMap<HTMLInputElement, PlaceSummary[]>();
async function pickerSearch(input: HTMLInputElement, q: string): Promise<PlaceSummary[]> {
  const r = await api.searchPlacesFull(q, { limit: 6 }).catch(() => ({ places: [], didYouMean: [] }));
  const res = (r.places.length ? r.places : r.didYouMean).slice(0, 6);
  // A newer keystroke may have changed the field meanwhile: keep only the current text's matches.
  if (input.value.trim() === q) pickerMatches.set(input, res);
  return res;
}

/** Enter in the field takes the first match (typing a country and pressing Enter did nothing). */
function onEnterPickFirst(input: HTMLInputElement, pick: (p: PlaceSummary) => void) {
  input.addEventListener("input", () => pickerMatches.delete(input));
  input.addEventListener("keydown", async (e) => {
    if (e.key !== "Enter") return;
    e.preventDefault();
    const q = input.value.trim();
    if (q.length < 2) return;
    const first = (pickerMatches.get(input) ?? (await pickerSearch(input, q)))[0];
    if (first) pick(first);
  });
}

function addPlaceBox() {
  const input = h("input", {
    type: "search",
    class: "input input-sm",
    id: "cmp-add",
    placeholder: "Add a country, EEZ or sea…",
    autocomplete: "off",
  }) as HTMLInputElement;
  const list = h("ul", { class: "place-results", role: "listbox", hidden: true, "aria-label": "Places to add" });
  let t: ReturnType<typeof setTimeout> | undefined;
  input.addEventListener("input", () => {
    clearTimeout(t);
    t = setTimeout(async () => {
      clear(list);
      const q = input.value.trim();
      if (q.length < 2) return void (list.hidden = true);
      const res = await pickerSearch(input, q);
      for (const p of res)
        list.append(
          h(
            "li",
            {
              role: "option",
              "aria-selected": "false",
              class: "place-opt",
              tabindex: "0",
              onclick: () => add(p),
              onkeydown: (e: Event) => {
                const ke = e as KeyboardEvent;
                if (ke.key === "Enter") add(p);
                else if (ke.key === " ") ke.preventDefault();
              },
              onkeyup: (e: Event) => (e as KeyboardEvent).key === " " && add(p),
            },
            h("span", { class: "opt-name" }, p.name),
          ),
        );
      list.hidden = !res.length;
    }, 160);
  });
  const add = (p: PlaceSummary) => {
    input.value = "";
    list.hidden = true;
    placeCache.set(p.place_id, { ...p });
    // A new place goes to the top, right under this field, and says so: appended at the bottom it
    // landed below the screen and adding Germany looked like nothing happened (2026-12-14).
    if (compareIds.includes(p.place_id)) compareNote = `${p.name} is already in the table.`;
    else {
      compareIds = [p.place_id, ...compareIds].slice(0, 12);
      compareNote = `Added ${p.name} at the top of the table.`;
    }
    compareSort = null;
    compareFlash = p.place_id;
    void renderCompare();
  };
  onEnterPickFirst(input, add);
  return h(
    "div",
    { class: "cmp-add place-search" },
    h("label", { class: "sr-only", for: "cmp-add" }, "Add a place to compare"),
    input,
    list,
  );
}

function scatter(d: CompareData, nameOf: (id: string) => string): HTMLElement {
  const pts: { id: string; x: number; y: number }[] = [];
  const missing: string[] = [];
  for (const id of compareIds) {
    const x = axisValue(d, id, axisX);
    const y = axisValue(d, id, axisY);
    if (x.v === null || y.v === null) missing.push(`${nameOf(id)} (${x.v === null ? x.text : y.text})`);
    else pts.push({ id, x: x.v, y: y.v });
  }
  const W = 520,
    H = 320,
    L = 56,
    B = 44,
    T = 14,
    R = 16;
  const isShare = (axis: string) => axis.startsWith("pct_") || axis.includes("share");
  const ext = (vals: number[], axis: string) => {
    if (!vals.length) return [0, 1];
    let lo = Math.min(...vals),
      hi = Math.max(...vals);
    if (lo === hi) [lo, hi] = isShare(axis) ? [lo - 0.1, hi + 0.1] : [lo - 1, hi + 1];
    const pad = (hi - lo) * 0.08;
    return isShare(axis) ? [Math.max(0, lo - pad), Math.min(1, hi + pad)] : [lo - pad, hi + pad];
  };
  const [x0, x1] = ext(
    pts.map((p) => p.x),
    axisX,
  );
  const [y0, y1] = ext(
    pts.map((p) => p.y),
    axisY,
  );
  const sx = (v: number) => L + ((v - x0) / (x1 - x0)) * (W - L - R);
  const sy = (v: number) => H - B - ((v - y0) / (y1 - y0)) * (H - B - T);
  const fmt = (axis: string, v: number) => (isShare(axis) ? share(v) : compact(v));
  const NS = "http://www.w3.org/2000/svg";
  const el = (tag: string, attrs: Record<string, string | number>, text?: string) => {
    const e = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, String(v));
    if (text !== undefined) e.textContent = text;
    return e;
  };
  const xl = AXES.find((a) => a.id === axisX)?.label ?? axisX;
  const yl = AXES.find((a) => a.id === axisY)?.label ?? axisY;
  const svg = el("svg", {
    viewBox: `0 0 ${W} ${H}`,
    class: "scatter",
    role: "img",
    "aria-label": `Scatter chart: ${yl} against ${xl} for ${pts.length} places`,
  });
  for (let i = 0; i <= 4; i++) {
    const gx = x0 + ((x1 - x0) * i) / 4;
    const gy = y0 + ((y1 - y0) * i) / 4;
    svg.append(el("line", { x1: sx(gx), x2: sx(gx), y1: T, y2: H - B, class: "grid" }));
    svg.append(el("line", { x1: L, x2: W - R, y1: sy(gy), y2: sy(gy), class: "grid" }));
    svg.append(el("text", { x: sx(gx), y: H - B + 16, class: "tick", "text-anchor": "middle" }, fmt(axisX, gx)));
    svg.append(el("text", { x: L - 6, y: sy(gy) + 4, class: "tick", "text-anchor": "end" }, fmt(axisY, gy)));
  }
  svg.append(el("text", { x: (L + W - R) / 2, y: H - 6, class: "axis-label", "text-anchor": "middle" }, xl));
  svg.append(
    el(
      "text",
      {
        x: 14,
        y: (T + H - B) / 2,
        class: "axis-label",
        "text-anchor": "middle",
        transform: `rotate(-90 14 ${(T + H - B) / 2})`,
      },
      yl,
    ),
  );
  for (const p of pts) {
    const g = el("g", { class: "pt" });
    const c = el("circle", { cx: sx(p.x), cy: sy(p.y), r: 6 });
    c.append(el("title", {}, `${nameOf(p.id)}: ${fmt(axisX, p.x)}, ${fmt(axisY, p.y)}`));
    g.append(
      c,
      el(
        "text",
        { x: sx(p.x) + 9, y: sy(p.y) + 4, class: "pt-label" },
        nameOf(p.id).replace(/ Exclusive Economic Zone$/, " EEZ"),
      ),
    );
    svg.append(g);
  }
  const wrap = h("figure", { class: "scatter-fig" });
  wrap.append(svg);
  if (missing.length)
    wrap.append(h("figcaption", { class: "muted small" }, `Not drawn (no value): ${missing.join("; ")}.`));
  return wrap;
}

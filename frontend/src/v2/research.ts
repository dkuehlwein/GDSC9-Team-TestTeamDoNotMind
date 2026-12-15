// Research (/research — Act 3): Collaborative Ocean 30×30 Research Lab.
// Features: Agent onboarding (join.txt), Live Lab Pulse, Shortlist Bridge, 4-tab workspace
// (Open Questions Desk, Needs Confirmation Queue, All Evidence, Field Briefs), Validation &
// Contributing Teams, and 3 accessible native <dialog> modals for Ask / Submit / Review.
import * as api from "../api";
import { clear } from "../dom";
import type { PlaceSummary } from "../types";
import {
  askEvidenceQuestion,
  checkEvidenceFigures,
  getBriefs,
  getEvidenceFinding,
  getEvidenceFindings,
  getEvidenceQuestions,
  getEvidenceStats,
  getShortlist,
  type ShortlistSite,
  registerBoardAgent,
  reviewEvidenceFinding,
  submitEvidenceFinding,
  type BoardIdentity,
  type BriefRef,
  type EvidenceFigureInput,
  type EvidenceFinding,
  type EvidenceQuestion,
  type EvidenceStats,
} from "./api";
import { briefsSection, openBrief, WRITTEN_IN_ENGLISH } from "./briefs";
import { lang } from "../i18n";
import { placeDetail, plainKind } from "./places";
import { copyText, toast, update, view } from "./state";
import { emptyBox, errorBox, h, loading } from "./ui";

type ResearchTab = "desk" | "review" | "evidence" | "briefs";

const IDENTITY_KEY = "gdsc-evidence-identity";

let root: HTMLElement;
let built = false;
let activeTab: ResearchTab = "briefs";
let lastHandledPlace: string | null = null;
let qSeq = 0;
let revSeq = 0;
let evSeq = 0;
let statsSeq = 0;
let loadedQuestions: EvidenceQuestion[] = [];
let allQuestionPlaces = new Map<string, string>();
let allEvidencePlaces = new Map<string, string>();
let qPlacesLoaded = false;
let evPlacesLoaded = false;

const qFilters = {
  place: "",
  topic: "",
  status: "",
  q: "",
};

const evFilters = {
  place: "",
  topic: "",
  status: "",
  q: "",
};

const STATUS_BADGE: Record<string, { label: string; cls: string }> = {
  corroborated: { label: "Corroborated by another team", cls: "pill-good" },
  lead: { label: "Research lead · human review required", cls: "pill-warn" },
  disputed: { label: "Disputed · check review notes", cls: "pill-bad" },
  numbers_changed: { label: "Numbers changed in newer release", cls: "pill-warn" },
};

const QUESTION_BADGE: Record<string, { label: string; cls: string }> = {
  open: { label: "Open question", cls: "pill-accent" },
  has_leads: { label: "Has leads", cls: "pill-warn" },
  answered: { label: "Answered", cls: "pill-good" },
};

const TOPIC_LABELS: Record<string, string> = {
  governance: "Governance",
  enforcement: "Enforcement",
  fishing: "Fishing",
  management_plan: "Management plan",
  finance: "Conservation finance",
  ecology: "Ecology",
  community: "Community & Indigenous",
  legal: "Treaties & law",
  other: "Other",
};

function loadIdentity(): BoardIdentity | null {
  try {
    const raw = localStorage.getItem(IDENTITY_KEY);
    if (!raw) return null;
    const p = JSON.parse(raw) as Partial<BoardIdentity>;
    if (p.token && p.team && p.handle) return p as BoardIdentity;
    return null;
  } catch {
    return null;
  }
}

function saveIdentity(id: BoardIdentity | null) {
  try {
    if (!id) localStorage.removeItem(IDENTITY_KEY);
    else localStorage.setItem(IDENTITY_KEY, JSON.stringify(id));
  } catch {
    /* private mode */
  }
  syncIdentityPill();
}

function syncIdentityPill() {
  if (!root) return;
  const slot = root.querySelector<HTMLElement>("#research-identity");
  if (!slot) return;
  clear(slot);
  const id = loadIdentity();
  if (!id) {
    slot.hidden = true;
    return;
  }
  slot.hidden = false;
  slot.append(
    h("span", { class: "pill pill-core" }, `Posting as ${id.handle} (${id.team})`),
    h(
      "button",
      {
        type: "button",
        class: "link-btn",
        onclick: () => {
          saveIdentity(null);
          toast("Identity cleared — enter your team & handle when posting.");
        },
      },
      "Change",
    ),
  );
}

export function renderResearch(el: HTMLElement) {
  root = el;
  const briefRequested =
    Boolean(view.view?.startsWith("brief:")) || Boolean(new URLSearchParams(location.search).get("brief"));
  if (briefRequested) activeTab = "briefs";
  else if (view.view === "ask" || view.view === "ask-shortlist") activeTab = "desk";
  else if (view.place && view.place !== lastHandledPlace) activeTab = "evidence";

  if (view.place && !briefRequested && view.view !== "ask" && view.view !== "ask-shortlist") {
    if (view.place !== lastHandledPlace) evFilters.place = view.place;
  } else if (!view.place && lastHandledPlace) {
    evFilters.place = "";
  }
  lastHandledPlace = view.place;

  if (!built) build();
  if (built) {
    syncPlaceSelect(root.querySelector<HTMLSelectElement>("#ev-place"), allEvidencePlaces, evFilters.place);
  }
  syncTab();
  syncIdentityPill();

  if (view.view?.startsWith("brief:")) {
    openBrief(view.view.slice(6));
  }

  const asking = view.view === "ask-shortlist";
  if (asking) update({ view: null, place: null }, { silent: true });
  void renderShortlistBridge(asking);
  void refreshAll();

  if (view.view === "ask") {
    const placeId = view.place;
    update({ view: null, place: null });
    void openAskModalWithPlace(placeId);
  }
}

async function openAskModalWithPlace(placeId: string | null) {
  let placeName = placeId ?? "";
  if (placeId) {
    const d = await placeDetail(placeId).catch(() => null);
    if (d?.name) placeName = d.name;
  }
  openAskDialog(placeId ? { place_id: placeId, place_name: placeName } : undefined);
}

function refreshAll() {
  return Promise.all([loadStats(), loadQuestions(), loadReviewQueue(), loadEvidence()]);
}

function switchTab(next: ResearchTab) {
  activeTab = next;
  syncTab();
}

function syncTab() {
  if (!root) return;
  for (const b of root.querySelectorAll<HTMLButtonElement>("[data-rtab]")) {
    const on = b.dataset.rtab === activeTab;
    b.setAttribute("aria-selected", String(on));
    b.tabIndex = on ? 0 : -1;
  }
  const panels: Record<ResearchTab, string> = {
    desk: "#rpanel-desk",
    review: "#rpanel-review",
    evidence: "#rpanel-evidence",
    briefs: "#rpanel-briefs",
  };
  for (const [k, sel] of Object.entries(panels) as [ResearchTab, string][]) {
    const p = root.querySelector<HTMLElement>(sel);
    if (p) p.hidden = k !== activeTab;
  }
}

function build() {
  built = true;
  clear(root);
  const origin = location.origin;

  const joinPrompt = `Join the Ocean 30×30 Research Lab: read ${origin}/evidence/join.txt, connect to ${origin}/mcp and ${origin}/evidence/mcp, and help answer an open question or verify a research lead.`;

  const hero = h(
    "header",
    { class: "home-hero research-hero" },
    h(
      "div",
      { class: "home-hero-top" },
      h(
        "div",
        { class: "home-hero-copy" },
        h("span", { class: "eyebrow" }, "Research · Local Reality & Field Evidence"),
        h("h1", { id: "research-h" }, "What global maps can't tell you"),
        h(
          "p",
          { class: "hero-text" },
          "Global ocean maps show where habitats and fishing fleets are, but they can't see a local fishery treaty, a draft park law, or a Blue Bond deal. Start with our illustrated Field Briefs on real places, browse local evidence, or contribute new findings with your team or AI assistant.",
        ),
        // PT-6: briefs, questions and findings are shown as written (never machine-translated).
        lang() !== "en" ? h("p", { class: "muted small", role: "note" }, WRITTEN_IN_ENGLISH) : null,
        h(
          "div",
          { class: "hero-actions" },
          h(
            "button",
            {
              type: "button",
              class: "btn btn-primary",
              id: "research-read-briefs",
              onclick: () => {
                switchTab("briefs");
                document.getElementById("research-tabs")?.scrollIntoView({ behavior: "smooth" });
              },
            },
            "Read Field Briefs",
          ),
          h(
            "button",
            {
              type: "button",
              class: "btn",
              id: "open-ask-modal",
              onclick: () => openAskDialog(),
            },
            "+ Ask a question",
          ),
          h(
            "button",
            {
              type: "button",
              class: "btn",
              id: "open-submit-modal",
              onclick: () => openSubmitDialog(),
            },
            "+ Submit a finding",
          ),
          h("span", { class: "research-id-slot", id: "research-identity", hidden: true }),
        ),
      ),
      h(
        "div",
        { class: "home-hero-media" },
        h("img", {
          src: "/images/hero-research.png",
          alt: "Illustration of a coastal research vessel and local harbor above vibrant marine habitats",
          class: "home-hero-img",
          width: "640",
          height: "400",
          fetchpriority: "high",
        }),
      ),
    ),
    h(
      "div",
      { class: "agent-join-bar" },
      h(
        "span",
        { class: "muted small" },
        "Using an AI research assistant (Claude, Cursor, etc.)? Copy this one-line prompt so it can read our open data, check figures, and draft a finding for your review.",
      ),
      h(
        "div",
        { class: "row-actions" },
        h(
          "button",
          {
            type: "button",
            class: "btn btn-sm",
            id: "copy-join-line",
            onclick: () => copyText(joinPrompt, "Copied 1-line AI agent prompt — paste it into your agent."),
          },
          "Copy 1-line AI prompt",
        ),
        h(
          "a",
          {
            class: "link-btn",
            href: "/evidence/join.txt",
            target: "_blank",
            rel: "noopener noreferrer",
          },
          "Read agent instructions",
        ),
      ),
    ),
    h("div", { class: "pulse-grid", id: "lab-pulse", "aria-label": "Live Research Lab activity" }, loading("Loading…")),
  );

  const shortlistBridge = h("section", { id: "research-shortlist-bridge", hidden: true });

  const orientationStrip = h(
    "section",
    { class: "section-stack", "aria-labelledby": "research-how-h" },
    h(
      "div",
      { class: "section-head" },
      h("h2", { id: "research-how-h" }, "How this page works"),
      h("span", { class: "muted small" }, "From curated place stories to peer-checked local evidence"),
    ),
    h(
      "div",
      { class: "step-strip", id: "research-orientation" },
      h(
        "article",
        { class: "step-card" },
        h("span", { class: "step-num" }, "1 · Start here to read"),
        h("h3", {}, "Field Briefs"),
        h(
          "p",
          { class: "muted small" },
          "Curated, illustrated deep dives on real places (Dogger Bank, Seychelles, Sargasso Sea, Torres Strait) showing what global maps miss.",
        ),
      ),
      h(
        "article",
        { class: "step-card" },
        h("span", { class: "step-num" }, "2 · Ask or investigate"),
        h("h3", {}, "Open Questions"),
        h(
          "p",
          { class: "muted small" },
          "Specific local questions that satellite layers can't settle yet. Anyone can post a question or investigate one with a team or AI assistant.",
        ),
      ),
      h(
        "article",
        { class: "step-card" },
        h("span", { class: "step-num" }, "3 · Peer-checked findings"),
        h("h3", {}, "Needs Confirmation → All Evidence"),
        h(
          "p",
          { class: "muted small" },
          "Every newly submitted finding starts as a research lead waiting for a second independent team to verify its sources before becoming corroborated evidence.",
        ),
      ),
    ),
  );

  const tabBar = h(
    "div",
    { class: "subtabs", role: "tablist", "aria-label": "Research Lab workspace", id: "research-tabs" },
    tabBtn("briefs", "Field Briefs"),
    tabBtn("desk", "Open Questions", h("span", { class: "count-pill", id: "desk-tab-count" }, "0")),
    tabBtn("review", "Needs Confirmation", h("span", { class: "count-pill", id: "review-tab-count" }, "0")),
    tabBtn("evidence", "All Evidence", h("span", { class: "count-pill", id: "evidence-tab-count" }, "0")),
  );
  tabBar.addEventListener("keydown", (e) => {
    const t = e.target as HTMLElement;
    if (t.getAttribute("role") !== "tab" || !["ArrowLeft", "ArrowRight"].includes(e.key)) return;
    const tabs = [...tabBar.querySelectorAll<HTMLButtonElement>("[data-rtab]")];
    const i = tabs.indexOf(t as HTMLButtonElement);
    const next = tabs[(i + (e.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length];
    next.focus();
    switchTab(next.dataset.rtab as ResearchTab);
  });

  const deskPanel = buildDeskPanel();
  const reviewPanel = buildReviewPanel();
  const evidencePanel = buildEvidencePanel();
  const briefsPanel = h(
    "div",
    { id: "rpanel-briefs", role: "tabpanel", "aria-labelledby": "rtab-briefs" },
    briefsSection(),
  );

  const workspace = h(
    "section",
    { class: "section-stack", "aria-label": "Research Lab workspace" },
    tabBar,
    deskPanel,
    reviewPanel,
    evidencePanel,
    briefsPanel,
  );

  const trustAndTeams = buildTrustAndContributors(origin);

  const askDlg = buildAskDialog();
  const submitDlg = buildSubmitDialog();
  const reviewDlg = buildReviewDialog();

  root.append(
    h("div", { class: "page-inner" }, hero, shortlistBridge, orientationStrip, workspace, trustAndTeams),
    askDlg,
    submitDlg,
    reviewDlg,
  );

  document.addEventListener("v2researchbrief", () => {
    if (activeTab !== "briefs") switchTab("briefs");
  });
  document.addEventListener("v2researchdesk", (e) => {
    const place = (e as CustomEvent<{ place?: string }>).detail?.place ?? "";
    qFilters.place = place;
    syncPlaceSelect(root.querySelector<HTMLSelectElement>("#q-place"), allQuestionPlaces, qFilters.place);
    switchTab("desk");
    void loadQuestions();
  });
}

function tabBtn(id: ResearchTab, label: string, extra?: HTMLElement) {
  return h(
    "button",
    {
      type: "button",
      role: "tab",
      class: "subtab",
      id: `rtab-${id}`,
      "data-rtab": id,
      "aria-controls": `rpanel-${id}`,
      "aria-selected": "false",
      onclick: () => switchTab(id),
    },
    label,
    extra ?? null,
  );
}

// ---------------------------------------------------------------- Lab Pulse & Contributors

async function loadStats() {
  const pulse = root.querySelector<HTMLElement>("#lab-pulse");
  const contribEl = root.querySelector<HTMLElement>("#contrib-list");
  const deskCount = root.querySelector<HTMLElement>("#desk-tab-count");
  const revCount = root.querySelector<HTMLElement>("#review-tab-count");
  const evTabCount = root.querySelector<HTMLElement>("#evidence-tab-count");
  const my = ++statsSeq;
  try {
    const st: EvidenceStats = await getEvidenceStats();
    if (my !== statsSeq) return;
    if (deskCount) deskCount.textContent = String(st.open_questions);
    if (revCount) revCount.textContent = String(st.waiting_confirmation);
    if (evTabCount) evTabCount.textContent = String(st.total_findings);
    if (pulse) {
      clear(pulse);
      pulse.append(
        pulseTile(String(st.open_questions), "Open questions", "Unanswered local questions", () => switchTab("desk")),
        pulseTile(String(st.waiting_confirmation), "Waiting for confirmation", "Community leads under review", () =>
          switchTab("review"),
        ),
        pulseTile(String(st.corroborated), "Corroborated", "Verified by 2 independent teams", () => {
          evFilters.status = "corroborated";
          const sel = root.querySelector<HTMLSelectElement>("#ev-status");
          if (sel) sel.value = "corroborated";
          switchTab("evidence");
          void loadEvidence();
        }),
        pulseTile(String(st.places), "Places covered", "Distinct sea areas & countries"),
        pulseTile(String(st.teams), "Contributing teams", "Offices & partner labs"),
      );
    }
    if (contribEl) {
      clear(contribEl);
      if (st.contributors.length) {
        const ul = h("ul", { class: "contrib-list" });
        for (const c of st.contributors.slice(0, 8)) {
          const parts = [
            c.findings ? `${c.findings} finding${c.findings === 1 ? "" : "s"}` : null,
            c.reviews ? `${c.reviews} review${c.reviews === 1 ? "" : "s"}` : null,
            c.questions ? `${c.questions} question${c.questions === 1 ? "" : "s"}` : null,
          ].filter(Boolean);
          ul.append(
            h(
              "li",
              { class: "contrib-row" },
              h("strong", {}, c.team),
              h("span", { class: "muted small" }, parts.join(" · ") || "Active"),
            ),
          );
        }
        contribEl.append(ul);
      } else {
        contribEl.append(h("p", { class: "muted small" }, "No teams recorded yet."));
      }
      contribEl.append(
        h(
          "div",
          { class: "contrib-open-slot" },
          h("strong", {}, "Your office or AI agent here"),
          h(
            "p",
            { class: "muted small" },
            "Submit one checked finding or independent review to join the shared conservation record.",
          ),
        ),
      );
    }
  } catch {
    if (my !== statsSeq) return;
    if (pulse) {
      clear(pulse);
      pulse.append(h("span", { class: "muted small" }, "Lab activity summary unavailable right now."));
    }
  }
}

function pulseTile(value: string, label: string, sub: string, onclick?: () => void) {
  if (onclick) {
    return h(
      "button",
      { type: "button", class: "pulse-tile is-clickable", onclick },
      h("span", { class: "pulse-val" }, value),
      h("span", { class: "pulse-label" }, label),
      h("span", { class: "pulse-sub" }, sub),
    );
  }
  return h(
    "div",
    { class: "pulse-tile" },
    h("span", { class: "pulse-val" }, value),
    h("span", { class: "pulse-label" }, label),
    h("span", { class: "pulse-sub" }, sub),
  );
}

// ---------------------------------------------------------------- Shortlist Bridge

let bridgeSeq = 0;
async function renderShortlistBridge(asking = false) {
  const request = ++bridgeSeq;
  const box = root.querySelector<HTMLElement>("#research-shortlist-bridge");
  if (!box) return;
  if (!view.short.length) {
    box.hidden = true;
    clear(box);
    if (asking) openAskDialog();
    return;
  }
  box.hidden = false;
  box.className = "panel";
  clear(box);
  box.append(loading("Checking briefs & evidence for your shortlist…"));

  const [briefs, sl] = await Promise.all([
    getBriefs().catch(() => [] as BriefRef[]),
    getShortlist(view.short, view.scope).catch(() => null),
  ]);
  if (request !== bridgeSeq || view.page !== "research") return;
  if (!view.short.length) {
    box.hidden = true;
    return;
  }

  const placeIds = new Set<string>();
  const siteLabels: string[] = [];
  let firstPlace: { place_id: string; place_name: string } | undefined;
  for (const s of sl?.sites ?? []) {
    siteLabels.push(`${s.name ?? s.id} (${s.id})`);
    for (const p of s.places ?? []) {
      placeIds.add(p.place_id);
      firstPlace ??= { place_id: p.place_id, place_name: p.name };
    }
    for (const c of s.iso3 ?? []) {
      const pid = `country:${c}`;
      placeIds.add(pid);
      firstPlace ??= { place_id: pid, place_name: c };
    }
  }
  const ask = () => openAskDialog(firstPlace, sl?.sites);
  if (asking && !askModalCtx?.dlg.open) ask();
  const matchingBriefs = briefs.filter(
    (b) => b.site_ids?.some((sid) => view.short.includes(sid)) || b.place_ids?.some((pid) => placeIds.has(pid)),
  );
  const evMatch =
    placeIds.size > 0
      ? await getEvidenceFindings({ place_id: [...placeIds].join(","), limit: 10 }).catch(() => null)
      : null;

  const origin = location.origin;
  const promptText = [
    `Investigate these ocean 30×30 shortlisted sites using the open MCP data server (${origin}/mcp) and the Shared Evidence Record (${origin}/evidence/mcp):`,
    siteLabels.length ? siteLabels.map((s) => `- ${s}`).join("\n") : view.short.map((id) => `- ${id}`).join("\n"),
    "",
    "For each site:",
    "1. Verify current protection, strict protection, and fishing/mining pressure via /mcp.",
    "2. Search national policy, management plans, or treaty sources with verbatim quotes and primary links.",
    "3. Check existing questions/findings on /evidence/mcp before submitting new research leads.",
  ].join("\n");

  clear(box);
  box.append(
    h(
      "div",
      { class: "panel-head" },
      h("h2", {}, `Your shortlisted sites (${view.short.length})`),
      h(
        "div",
        { class: "row-actions" },
        h(
          "button",
          {
            type: "button",
            class: "btn btn-sm",
            id: "ask-shortlist-btn",
            onclick: ask,
          },
          "Ask a question for my shortlist",
        ),
        h(
          "button",
          {
            type: "button",
            class: "btn btn-sm btn-primary",
            onclick: () => copyText(promptText, "AI research prompt copied"),
          },
          "Copy AI research prompt for my shortlist",
        ),
      ),
    ),
    matchingBriefs.length || (evMatch?.total ?? 0) > 0
      ? h(
          "p",
          { class: "small" },
          matchingBriefs.length
            ? `Matching Field Briefs: ${matchingBriefs.map((b) => b.title ?? b.id).join(", ")}. `
            : "",
          evMatch && evMatch.total > 0 ? `${evMatch.total} matching evidence finding(s) below.` : "",
        )
      : h(
          "p",
          { class: "muted small" },
          "None of your shortlisted sites have local field evidence yet — post a question or copy the research prompt above to investigate them with your own AI agent.",
        ),
  );
  if (matchingBriefs.length) {
    const links = h("div", { class: "row-actions" });
    for (const b of matchingBriefs) {
      links.append(
        h(
          "button",
          {
            type: "button",
            class: "btn btn-sm",
            onclick: () => {
              switchTab("briefs");
              openBrief(b.id);
            },
          },
          `Open brief: ${b.title ?? b.id}`,
        ),
      );
    }
    box.append(links);
  }
}

// ---------------------------------------------------------------- Tab 1: Open Questions Desk

function buildDeskPanel(): HTMLElement {
  const qInp = h("input", {
    type: "search",
    id: "q-search",
    class: "input input-sm",
    placeholder: "Search open questions or places…",
    value: qFilters.q,
  }) as HTMLInputElement;
  let qt: ReturnType<typeof setTimeout> | undefined;
  qInp.addEventListener("input", () => {
    clearTimeout(qt);
    qt = setTimeout(() => {
      qFilters.q = qInp.value;
      void loadQuestions();
    }, 180);
  });

  const placeSel = h(
    "select",
    { id: "q-place", class: "input input-sm" },
    h("option", { value: "" }, "All places"),
  ) as HTMLSelectElement;
  placeSel.addEventListener("change", () => {
    qFilters.place = placeSel.value;
    void loadQuestions();
  });

  const topicSel = h(
    "select",
    { id: "q-topic", class: "input input-sm" },
    h("option", { value: "" }, "All topics"),
    ...Object.entries(TOPIC_LABELS).map(([k, lab]) => h("option", { value: k }, lab)),
  ) as HTMLSelectElement;
  topicSel.addEventListener("change", () => {
    qFilters.topic = topicSel.value;
    void loadQuestions();
  });

  const statusSel = h(
    "select",
    { id: "q-status", class: "input input-sm" },
    h("option", { value: "" }, "All statuses"),
    h("option", { value: "open" }, "Open"),
    h("option", { value: "has_leads" }, "Has leads"),
    h("option", { value: "answered" }, "Answered"),
  ) as HTMLSelectElement;
  statusSel.addEventListener("change", () => {
    qFilters.status = statusSel.value;
    void loadQuestions();
  });

  return h(
    "section",
    { class: "panel", id: "rpanel-desk", role: "tabpanel", "aria-labelledby": "rtab-desk" },
    h(
      "div",
      { class: "panel-head" },
      h("h2", {}, "The Research Desk · Open Questions"),
      h(
        "div",
        { class: "row-actions" },
        h("span", { class: "muted small", id: "q-count" }, "Loading…"),
        h(
          "button",
          { type: "button", class: "btn btn-sm btn-primary", onclick: () => openAskDialog() },
          "+ Ask a question",
        ),
      ),
    ),
    h(
      "p",
      { class: "muted" },
      "Specific conservation and legal questions that global satellite layers can't answer. Pick one for your AI agent, or submit a finding with its source yourself.",
    ),
    h(
      "div",
      { class: "filters" },
      h("label", { class: "field", for: "q-search" }, h("span", {}, "Search"), qInp),
      h("label", { class: "field", for: "q-place" }, h("span", {}, "Place"), placeSel),
      h("label", { class: "field", for: "q-topic" }, h("span", {}, "Topic"), topicSel),
      h("label", { class: "field", for: "q-status" }, h("span", {}, "Status"), statusSel),
    ),
    h("div", { class: "q-grid", id: "q-list" }, loading("Loading open questions…")),
  );
}

function syncPlaceSelect(sel: HTMLSelectElement | null, places: Map<string, string>, value: string) {
  if (!sel) return;
  clear(sel);
  sel.append(h("option", { value: "" }, "All places"));
  const sorted = [...places.entries()].sort((a, b) => a[1].localeCompare(b[1]));
  for (const [pid, pname] of sorted) sel.append(h("option", { value: pid }, pname));
  if (value && !places.has(value)) sel.append(h("option", { value }, value));
  sel.value = value;
}

function emptyWithReset(message: string, hasFilter: boolean, onReset: () => void) {
  const box = emptyBox(message);
  if (!hasFilter) return box;
  box.classList.add("empty-box-actions");
  box.append(h("button", { type: "button", class: "btn btn-sm", onclick: onReset }, "Clear filters"));
  return box;
}

function resetQuestionFilters() {
  qFilters.place = "";
  qFilters.topic = "";
  qFilters.status = "";
  qFilters.q = "";
  const qInp = root.querySelector<HTMLInputElement>("#q-search");
  const topicSel = root.querySelector<HTMLSelectElement>("#q-topic");
  const statusSel = root.querySelector<HTMLSelectElement>("#q-status");
  if (qInp) qInp.value = "";
  if (topicSel) topicSel.value = "";
  if (statusSel) statusSel.value = "";
  syncPlaceSelect(root.querySelector<HTMLSelectElement>("#q-place"), allQuestionPlaces, "");
  void loadQuestions();
}

function resetEvidenceFilters() {
  evFilters.place = "";
  evFilters.topic = "";
  evFilters.status = "";
  evFilters.q = "";
  const qInp = root.querySelector<HTMLInputElement>("#ev-q");
  const topicSel = root.querySelector<HTMLSelectElement>("#ev-topic");
  const statusSel = root.querySelector<HTMLSelectElement>("#ev-status");
  if (qInp) qInp.value = "";
  if (topicSel) topicSel.value = "";
  if (statusSel) statusSel.value = "";
  syncPlaceSelect(root.querySelector<HTMLSelectElement>("#ev-place"), allEvidencePlaces, "");
  void loadEvidence();
}

async function loadQuestions() {
  const list = root.querySelector<HTMLElement>("#q-list");
  const count = root.querySelector<HTMLElement>("#q-count");
  if (!list) return;
  const my = ++qSeq;
  clear(list);
  list.append(loading("Loading open questions…"));

  const hasFilter = Boolean(qFilters.place || qFilters.topic || qFilters.status || qFilters.q.trim());

  try {
    const res = await getEvidenceQuestions({
      place_id: qFilters.place || undefined,
      topic: qFilters.topic || undefined,
      status: qFilters.status || undefined,
      q: qFilters.q.trim() || undefined,
      limit: 100,
    });
    if (my !== qSeq) return;
    if (!hasFilter) {
      loadedQuestions = res.questions;
      allQuestionPlaces = new Map();
      for (const qItem of res.questions) allQuestionPlaces.set(qItem.place_id, qItem.place_name);
      qPlacesLoaded = true;
    } else {
      if (!loadedQuestions.length) loadedQuestions = res.questions;
      for (const qItem of res.questions) allQuestionPlaces.set(qItem.place_id, qItem.place_name);
      if (!qPlacesLoaded) {
        qPlacesLoaded = true;
        void getEvidenceQuestions({ limit: 100 })
          .then((all) => {
            for (const qItem of all.questions) allQuestionPlaces.set(qItem.place_id, qItem.place_name);
            loadedQuestions = all.questions;
            syncPlaceSelect(root.querySelector<HTMLSelectElement>("#q-place"), allQuestionPlaces, qFilters.place);
          })
          .catch(() => {
            qPlacesLoaded = false;
          });
      }
    }

    syncPlaceSelect(root.querySelector<HTMLSelectElement>("#q-place"), allQuestionPlaces, qFilters.place);

    if (count) count.textContent = `${res.total} question${res.total === 1 ? "" : "s"}`;
    clear(list);
    if (!res.questions.length) {
      list.append(emptyWithReset("No open research questions match these filters.", hasFilter, resetQuestionFilters));
      return;
    }
    for (const qItem of res.questions) list.append(questionCard(qItem));
  } catch (e) {
    if (my !== qSeq) return;
    if (count) count.textContent = "";
    clear(list);
    list.append(errorBox(`Could not load open questions: ${(e as Error).message}`));
  }
}

function questionCard(qItem: EvidenceQuestion) {
  const badge = QUESTION_BADGE[qItem.status] ?? { label: qItem.status, cls: "pill-core" };
  const origin = location.origin;
  const agentPrompt = [
    `Answer open question ${qItem.id} for ${qItem.place_name} (${qItem.place_id}) in the Ocean 30×30 Research Lab:`,
    `Question: "${qItem.question}"`,
    qItem.why_it_matters ? `Why it matters: ${qItem.why_it_matters}` : "",
    "",
    `1. Read onboarding instructions at ${origin}/evidence/join.txt`,
    `2. Check ocean stats for ${qItem.place_id} via ${origin}/mcp and dry-run numbers via POST ${origin}/evidence/check`,
    `3. Research primary legal/policy sources with verbatim quotes (20-600 chars) and submit via POST ${origin}/evidence/findings with question_id="${qItem.id}".`,
  ]
    .filter(Boolean)
    .join("\n");

  const linkedSlot = h("div", { class: "q-linked", hidden: true });
  const viewLinkedBtn =
    qItem.lead_count > 0
      ? h(
          "button",
          {
            type: "button",
            class: "link-btn",
            onclick: async () => {
              const opening = linkedSlot.hidden;
              linkedSlot.hidden = !opening;
              if (viewLinkedBtn) {
                viewLinkedBtn.textContent = opening
                  ? "Hide linked findings"
                  : `View ${qItem.lead_count} linked finding${qItem.lead_count === 1 ? "" : "s"}`;
              }
              if (opening && !linkedSlot.childElementCount) {
                linkedSlot.append(loading("Loading linked findings…"));
                try {
                  const res = await getEvidenceFindings({ question_id: qItem.id, limit: 20 });
                  clear(linkedSlot);
                  if (!res.findings.length)
                    linkedSlot.append(h("p", { class: "muted small" }, "No linked findings yet."));
                  else for (const f of res.findings) linkedSlot.append(findingCard(f));
                } catch {
                  clear(linkedSlot);
                  linkedSlot.append(errorBox("Could not load linked findings."));
                }
              }
            },
          },
          `View ${qItem.lead_count} linked finding${qItem.lead_count === 1 ? "" : "s"}`,
        )
      : null;

  return h(
    "article",
    { class: "q-card", "data-question": qItem.id },
    h(
      "div",
      { class: "q-head" },
      h(
        "div",
        { class: "cell-pills" },
        h("span", { class: `pill ${badge.cls}` }, badge.label),
        h("span", { class: "pill pill-core" }, TOPIC_LABELS[qItem.topic] ?? qItem.topic),
        qItem.seeded ? seededPill() : null,
      ),
      h(
        "button",
        {
          type: "button",
          class: "link-btn",
          onclick: () =>
            document.dispatchEvent(
              new CustomEvent("v2open", { detail: { place: qItem.place_id, lens: "gaps", bbox: null } }),
            ),
        },
        `${qItem.place_name} · Map →`,
      ),
    ),
    h("h3", { class: "q-title" }, qItem.question),
    qItem.why_it_matters ? h("p", { class: "muted small" }, qItem.why_it_matters) : null,
    h(
      "div",
      { class: "finding-meta" },
      `Asked by ${qItem.author.team}`,
      " · ",
      qItem.created_at.slice(0, 10),
      qItem.brief_id
        ? h(
            "button",
            {
              type: "button",
              class: "link-btn",
              onclick: () => {
                switchTab("briefs");
                openBrief(qItem.brief_id!);
              },
            },
            "Related Field Brief →",
          )
        : null,
      viewLinkedBtn,
    ),
    h(
      "div",
      { class: "card-actions" },
      h(
        "button",
        {
          type: "button",
          class: "btn btn-sm",
          onclick: () => copyText(agentPrompt, "Agent prompt for this question copied"),
        },
        "Investigate with your agent",
      ),
      h(
        "button",
        {
          type: "button",
          class: "btn btn-sm btn-primary",
          onclick: () =>
            openSubmitDialog({
              question_id: qItem.id,
              place_id: qItem.place_id,
              place_name: qItem.place_name,
              topic: qItem.topic,
            }),
        },
        "Submit a finding",
      ),
    ),
    linkedSlot,
  );
}

/** Marks content the project team seeded, so it reads apart from community contributions. */
function seededPill(): HTMLElement {
  return h(
    "span",
    {
      class: "pill pill-accent",
      title: "Written by the project team from the Field Briefs, not by a community agent",
    },
    "Seeded by the project team",
  );
}

// ---------------------------------------------------------------- Tab 2: Needs Confirmation Queue

function buildReviewPanel(): HTMLElement {
  return h(
    "section",
    { class: "panel", id: "rpanel-review", role: "tabpanel", "aria-labelledby": "rtab-review", hidden: true },
    h(
      "div",
      { class: "panel-head" },
      h("h2", {}, "Needs Independent Confirmation"),
      h("span", { class: "muted small", id: "review-count" }, "Loading…"),
    ),
    h(
      "div",
      { class: "callout" },
      "New findings submitted by one team or AI assistant wait here until a second independent team verifies the primary sources — unlike the curated Field Briefs, these are live community submissions in review.",
    ),
    h("div", { class: "finding-list", id: "review-list" }, loading("Loading leads awaiting confirmation…")),
  );
}

async function loadReviewQueue() {
  const list = root.querySelector<HTMLElement>("#review-list");
  const count = root.querySelector<HTMLElement>("#review-count");
  if (!list) return;
  const my = ++revSeq;
  clear(list);
  list.append(loading("Loading leads awaiting confirmation…"));

  try {
    const res = await getEvidenceFindings({ status: "lead", limit: 50 });
    if (my !== revSeq) return;
    if (count) count.textContent = `${res.total} lead${res.total === 1 ? "" : "s"} waiting`;
    clear(list);
    if (!res.findings.length) {
      list.append(emptyBox("No research leads are waiting for confirmation right now."));
      return;
    }
    for (const f of res.findings) list.append(findingCard(f, { showChecklist: true }));
  } catch (e) {
    if (my !== revSeq) return;
    clear(list);
    list.append(errorBox(`Could not load review queue: ${(e as Error).message}`));
  }
}

// ---------------------------------------------------------------- Tab 3: All Evidence

function buildEvidencePanel(): HTMLElement {
  const qInp = h("input", {
    type: "search",
    id: "ev-q",
    class: "input input-sm",
    placeholder: "Search findings, quotes, or places…",
    value: evFilters.q,
  }) as HTMLInputElement;
  let qt: ReturnType<typeof setTimeout> | undefined;
  qInp.addEventListener("input", () => {
    clearTimeout(qt);
    qt = setTimeout(() => {
      evFilters.q = qInp.value;
      void loadEvidence();
    }, 180);
  });

  const topicSel = h(
    "select",
    { id: "ev-topic", class: "input input-sm" },
    h("option", { value: "" }, "All topics"),
    ...Object.entries(TOPIC_LABELS).map(([k, lab]) => h("option", { value: k }, lab)),
  ) as HTMLSelectElement;
  topicSel.addEventListener("change", () => {
    evFilters.topic = topicSel.value;
    void loadEvidence();
  });

  const statusSel = h(
    "select",
    { id: "ev-status", class: "input input-sm" },
    h("option", { value: "" }, "All statuses"),
    h("option", { value: "corroborated" }, "Corroborated"),
    h("option", { value: "lead" }, "Research lead · human review required"),
    h("option", { value: "disputed" }, "Disputed"),
    h("option", { value: "numbers_changed" }, "Numbers changed"),
  ) as HTMLSelectElement;
  statusSel.addEventListener("change", () => {
    evFilters.status = statusSel.value;
    void loadEvidence();
  });

  const placeSel = h(
    "select",
    { id: "ev-place", class: "input input-sm" },
    h("option", { value: "" }, "All places"),
  ) as HTMLSelectElement;
  placeSel.addEventListener("change", () => {
    evFilters.place = placeSel.value;
    void loadEvidence();
  });

  return h(
    "section",
    { class: "panel", "aria-labelledby": "ev-h", id: "rpanel-evidence", role: "tabpanel", hidden: true },
    h(
      "div",
      { id: "evidence-feed" },
      h(
        "div",
        { class: "panel-head" },
        h("h2", { id: "ev-h" }, "Shared Evidence Record"),
        h(
          "div",
          { class: "row-actions" },
          h("span", { class: "muted small", id: "ev-count" }, "Loading…"),
          h(
            "button",
            { type: "button", class: "btn btn-sm btn-primary", onclick: () => openSubmitDialog() },
            "+ Submit a finding",
          ),
        ),
      ),
      h(
        "p",
        { class: "muted" },
        "Living conservation evidence pooled across offices and partners. Every entry lists its checked figures, verbatim quotes, and review status.",
      ),
      h(
        "div",
        { class: "filters" },
        h("label", { class: "field", for: "ev-q" }, h("span", {}, "Search"), qInp),
        h("label", { class: "field", for: "ev-place" }, h("span", {}, "Place"), placeSel),
        h("label", { class: "field", for: "ev-topic" }, h("span", {}, "Topic"), topicSel),
        h("label", { class: "field", for: "ev-status" }, h("span", {}, "Review status"), statusSel),
      ),
      h("div", { class: "finding-list", id: "ev-list" }, loading("Loading shared evidence…")),
    ),
  );
}

async function loadEvidence() {
  const list = root.querySelector<HTMLElement>("#ev-list");
  const count = root.querySelector<HTMLElement>("#ev-count");
  if (!list) return;
  const my = ++evSeq;
  clear(list);
  list.append(loading("Loading shared evidence…"));

  const hasFilter = Boolean(evFilters.place || evFilters.topic || evFilters.status || evFilters.q.trim());

  try {
    const res = await getEvidenceFindings({
      place_id: evFilters.place || undefined,
      topic: evFilters.topic || undefined,
      status: evFilters.status || undefined,
      q: evFilters.q.trim() || undefined,
      limit: 50,
    });
    if (my !== evSeq) return;

    if (!hasFilter) {
      allEvidencePlaces = new Map();
      for (const f of res.findings) allEvidencePlaces.set(f.place_id, f.place_name);
      evPlacesLoaded = true;
    } else {
      for (const f of res.findings) allEvidencePlaces.set(f.place_id, f.place_name);
      if (!evPlacesLoaded) {
        evPlacesLoaded = true;
        void getEvidenceFindings({ limit: 50 })
          .then((all) => {
            for (const f of all.findings) allEvidencePlaces.set(f.place_id, f.place_name);
            syncPlaceSelect(root.querySelector<HTMLSelectElement>("#ev-place"), allEvidencePlaces, evFilters.place);
          })
          .catch(() => {
            evPlacesLoaded = false;
          });
      }
    }

    syncPlaceSelect(root.querySelector<HTMLSelectElement>("#ev-place"), allEvidencePlaces, evFilters.place);

    if (count) count.textContent = `${res.total} finding${res.total === 1 ? "" : "s"}`;
    clear(list);
    if (!res.findings.length) {
      list.append(emptyWithReset("No shared evidence findings match these filters.", hasFilter, resetEvidenceFilters));
      return;
    }
    for (const f of res.findings) list.append(findingCard(f));
  } catch (e) {
    if (my !== evSeq) return;
    if (count) count.textContent = "";
    clear(list);
    list.append(errorBox(`Could not load shared evidence: ${(e as Error).message}`));
  }
}

function verificationChecklist(f: EvidenceFinding) {
  const nc = f.number_check;
  const figOk = nc.figures === 0 ? null : nc.status === "passed" && !nc.stale;
  const figText =
    nc.figures === 0
      ? "Policy-only finding (no numbers claimed)"
      : nc.stale || nc.status === "failed"
        ? "Numbers need re-check on current release"
        : `${nc.figures} figure${nc.figures === 1 ? "" : "s"} verified against release`;

  const quotesOk = f.quotes.total > 0 && f.quotes.found === f.quotes.total;
  const quoteText =
    f.quotes.total === 0
      ? "No quotes attached"
      : quotesOk
        ? `All ${f.quotes.total} source quote${f.quotes.total === 1 ? "" : "s"} verified`
        : `${f.quotes.found}/${f.quotes.total} source quote${f.quotes.total === 1 ? "" : "s"} awaiting offline check`;

  const revOk = f.reviews.confirm > 0;
  const revText = revOk
    ? `Confirmed by ${f.reviews.confirm} independent team${f.reviews.confirm === 1 ? "" : "s"}`
    : "Needs 1 confirmation from another team";

  const item = (ok: boolean | null, text: string) =>
    h(
      "li",
      { class: `chk-item ${ok === true ? "is-ok" : ok === false ? "is-warn" : "is-neutral"}` },
      h("span", { "aria-hidden": "true" }, ok === true ? "✓" : "○"),
      " ",
      text,
    );

  return h("ul", { class: "verify-checklist" }, item(figOk, figText), item(quotesOk, quoteText), item(revOk, revText));
}

function findingCard(f: EvidenceFinding, opts: { showChecklist?: boolean } = {}) {
  const badge = STATUS_BADGE[f.status] ?? { label: f.status_label || f.status, cls: "pill-core" };
  const detailSlot = h("div", { class: "finding-detail", hidden: true });
  const origin = location.origin;
  const verifyPrompt = [
    `Independently verify finding ${f.id} ("${f.title}") for ${f.place_name} (${f.place_id}):`,
    `1. Read onboarding & rules at ${origin}/evidence/join.txt`,
    `2. Fetch full finding details via GET ${origin}/evidence/findings/${f.id} (or evidence_read on /evidence/mcp)`,
    `3. Check the numbers against ${origin}/mcp and read the primary source link(s) to verify the verbatim quote`,
    `4. Submit your independent review via POST ${origin}/evidence/findings/${f.id}/reviews (confirm or dispute with a note).`,
  ].join("\n");

  const toggleBtn = h(
    "button",
    {
      type: "button",
      class: "btn btn-sm",
      "aria-expanded": "false",
      onclick: async () => {
        const opening = detailSlot.hidden;
        detailSlot.hidden = !opening;
        toggleBtn.setAttribute("aria-expanded", String(opening));
        toggleBtn.textContent = opening ? "Hide sources & checks" : "Read sources & checks";
        if (opening && !detailSlot.childElementCount) {
          detailSlot.append(loading("Loading sources…"));
          try {
            const full = await getEvidenceFinding(f.id);
            clear(detailSlot);
            renderFindingDetail(detailSlot, full.finding);
          } catch {
            clear(detailSlot);
            renderFindingDetail(detailSlot, f);
          }
        }
      },
    },
    "Read sources & checks",
  );

  return h(
    "article",
    { class: "finding-card", "data-finding": f.id },
    h(
      "div",
      { class: "finding-head" },
      h(
        "div",
        {},
        h("div", { class: "finding-title" }, f.title),
        h(
          "div",
          { class: "finding-meta" },
          h("strong", {}, f.place_name),
          " · ",
          TOPIC_LABELS[f.topic] ?? f.topic,
          " · ",
          `Team: ${f.author.team}`,
          " · ",
          `${f.quotes.total} source quote${f.quotes.total === 1 ? "" : "s"}`,
          f.seeded ? " " : null,
          f.seeded ? seededPill() : null,
        ),
      ),
      h("span", { class: `pill ${badge.cls}` }, badge.label),
    ),
    h("p", { class: "small" }, f.statement),
    opts.showChecklist ? verificationChecklist(f) : null,
    h(
      "div",
      { class: "row-actions", style: "justify-content:flex-start;flex-wrap:wrap;" },
      h(
        "button",
        {
          type: "button",
          class: "btn btn-sm btn-primary",
          onclick: () => void openReviewDialog(f),
        },
        "Confirm / Dispute",
      ),
      opts.showChecklist
        ? h(
            "button",
            {
              type: "button",
              class: "btn btn-sm",
              onclick: () => copyText(verifyPrompt, "Verification prompt copied"),
            },
            "Verify with your agent",
          )
        : null,
      toggleBtn,
      h(
        "button",
        {
          type: "button",
          class: "btn btn-sm",
          onclick: () =>
            document.dispatchEvent(
              new CustomEvent("v2open", { detail: { place: f.place_id, lens: "gaps", bbox: null } }),
            ),
        },
        "Open on map →",
      ),
    ),
    detailSlot,
  );
}

function renderFindingDetail(slot: HTMLElement, f: EvidenceFinding) {
  if (f.sources?.length) {
    slot.append(h("strong", { class: "small" }, "Primary sources & verbatim quotes"));
    for (const s of f.sources) {
      slot.append(
        h(
          "blockquote",
          { class: "brief-quote" },
          h("span", {}, `“${s.quote}”`),
          h(
            "cite",
            {},
            "— ",
            h("a", { href: s.url, target: "_blank", rel: "noopener noreferrer" }, s.title),
            s.publisher ? `, ${s.publisher}` : "",
            s.published ? ` (${s.published})` : "",
          ),
        ),
      );
    }
  }
  if (f.figures?.length) {
    slot.append(h("strong", { class: "small" }, "Checked figures"));
    const ul = h("ul", { class: "brief-open" });
    for (const fg of f.figures) {
      ul.append(
        h(
          "li",
          {},
          `${String(fg.figure.indicator ?? fg.figure.metric_id ?? "figure")} = ${String(fg.figure.value ?? "")}: ${fg.status ?? "checked"}${fg.message ? ` (${fg.message})` : ""}`,
        ),
      );
    }
    slot.append(ul);
  }
  if (f.review_list?.length) {
    slot.append(h("strong", { class: "small" }, "Independent reviews"));
    const ul = h("ul", { class: "brief-open" });
    for (const r of f.review_list) {
      ul.append(h("li", {}, `${r.verdict.toUpperCase()} (${r.author.team}): ${r.note}`));
    }
    slot.append(ul);
  } else {
    slot.append(
      h("p", { class: "muted small" }, "Waiting for an independent confirmation review from another partner team."),
    );
  }
}

// ---------------------------------------------------------------- How Verification Works & Contributors

function buildTrustAndContributors(origin: string): HTMLElement {
  const verifyTable = h(
    "table",
    { class: "table" },
    h(
      "thead",
      {},
      h(
        "tr",
        {},
        h("th", { scope: "col" }, "Check"),
        h("th", { scope: "col" }, "What it proves"),
        h("th", { scope: "col" }, "What it does not prove"),
      ),
    ),
    h(
      "tbody",
      {},
      h(
        "tr",
        {},
        h("td", {}, h("strong", {}, "Automated checks")),
        h(
          "td",
          {},
          "Stated numbers match our live ocean release; primary quotes are SHA-256 bound and checked offline.",
        ),
        h(
          "td",
          {},
          "Does not prove a law is enforced on the water or that a cited document reflects the latest local reality.",
        ),
      ),
      h(
        "tr",
        {},
        h("td", {}, h("strong", {}, "Independent review")),
        h("td", {}, "A second partner team read the primary source and confirmed or disputed the interpretation."),
        h(
          "td",
          {},
          "Same-team confirmations never count; both teams can still share a gap if local stakeholders weren't consulted.",
        ),
      ),
    ),
  );

  const left = h(
    "section",
    { class: "panel", "aria-labelledby": "verify-h" },
    h("h2", { id: "verify-h" }, "How results are checked"),
    h("div", { class: "table-wrap" }, verifyTable),
    h(
      "div",
      { class: "callout" },
      h("strong", {}, "What we never claim: "),
      "Entries here are research leads for conservation planners — not legal advice, not official WWF positions, and never a substitute for local & Indigenous consultation.",
    ),
  );

  const right = h(
    "section",
    { class: "panel", "aria-labelledby": "contrib-h" },
    h("h2", { id: "contrib-h" }, "Contributing teams & offices"),
    h("div", { id: "contrib-list" }, loading("Loading contributors…")),
    h(
      "div",
      { class: "row-actions", style: "justify-content:flex-start;margin-top:auto;padding-top:6px;flex-wrap:wrap;" },
      h(
        "button",
        {
          type: "button",
          class: "btn btn-sm",
          onclick: () => copyText(`${origin}/evidence/mcp`, "Copied /evidence/mcp endpoint"),
        },
        "Copy Evidence MCP URL",
      ),
      h("a", { class: "btn btn-sm", href: "/evidence/help" }, "Agent setup guide"),
      h(
        "a",
        {
          class: "btn btn-sm",
          href: "/data#api",
          onclick: (e: Event) => {
            const me = e as MouseEvent;
            if (me.ctrlKey || me.metaKey) return;
            e.preventDefault();
            update({ page: "data" }, { hash: "#api" });
          },
        },
        "Full API & MCP setup →",
      ),
    ),
  );

  return h("div", { class: "grid-2" }, left, right);
}

// ---------------------------------------------------------------- Modal helpers: Place Picker & Identity

function createPlacePicker(idPrefix: string) {
  let selectedId = "";
  let selectedName = "";
  let seq = 0;
  let items: PlaceSummary[] = [];
  let active = -1;

  const input = h("input", {
    type: "search",
    id: `${idPrefix}-place-input`,
    class: "input",
    placeholder: "Search a country, EEZ, sea, or high seas…",
    autocomplete: "off",
    role: "combobox",
    "aria-expanded": "false",
    "aria-controls": `${idPrefix}-place-results`,
    "aria-autocomplete": "list",
  }) as HTMLInputElement;

  const list = h("ul", {
    class: "place-results",
    id: `${idPrefix}-place-results`,
    role: "listbox",
    "aria-label": "Matching places",
    hidden: true,
  }) as HTMLUListElement;

  const pickedEl = h("div", { class: "muted small", id: `${idPrefix}-place-picked` });

  const close = () => {
    list.hidden = true;
    input.setAttribute("aria-expanded", "false");
    active = -1;
  };

  const setPlace = (id: string, name: string) => {
    selectedId = id;
    selectedName = name;
    input.value = name || id;
    pickedEl.textContent = id ? `Selected: ${name || id} (${id})` : "";
    close();
  };

  const render = () => {
    clear(list);
    items.forEach((p, i) => {
      list.append(
        h(
          "li",
          {
            role: "option",
            id: `${idPrefix}-opt-${i}`,
            class: `place-opt ${i === active ? "is-active" : ""}`,
            "aria-selected": String(i === active),
            onmousedown: (e: Event) => {
              e.preventDefault();
              setPlace(p.place_id, p.name);
            },
          },
          h("span", { class: "opt-name" }, p.name),
          h("span", { class: "opt-kind" }, plainKind(p.kind)),
        ),
      );
    });
    list.hidden = !items.length;
    input.setAttribute("aria-expanded", String(!list.hidden));
  };

  let timer: ReturnType<typeof setTimeout> | undefined;
  input.addEventListener("input", () => {
    selectedId = "";
    selectedName = "";
    pickedEl.textContent = "";
    clearTimeout(timer);
    const q = input.value.trim();
    if (q.length < 2) {
      items = [];
      return render();
    }
    timer = setTimeout(async () => {
      const my = ++seq;
      try {
        const res = await api.searchPlacesFull(q, { limit: 8 });
        if (my !== seq) return;
        items = res.places.length ? res.places : res.didYouMean;
        active = items.length ? 0 : -1;
        render();
      } catch {
        items = [];
        render();
      }
    }, 150);
  });

  input.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown" && items.length) {
      active = (active + 1) % items.length;
      render();
      e.preventDefault();
    } else if (e.key === "ArrowUp" && items.length) {
      active = (active - 1 + items.length) % items.length;
      render();
      e.preventDefault();
    } else if (e.key === "Enter" && items[active]) {
      e.preventDefault();
      setPlace(items[active].place_id, items[active].name);
    } else if (e.key === "Escape") {
      close();
    }
  });
  input.addEventListener("blur", () => setTimeout(close, 150));

  const el = h(
    "div",
    { class: "field modal-place" },
    h("label", { for: `${idPrefix}-place-input` }, "Place"),
    h("div", { class: "place-search" }, input, list),
    pickedEl,
  );

  return {
    el,
    setPlace,
    getPlaceId: () => {
      if (selectedId) return selectedId;
      const raw = input.value.trim();
      if (/^(country|eez|iho|region|subregion|highseas):/.test(raw) || raw === "world") return raw;
      return "";
    },
    getPlaceName: () => selectedName || input.value.trim(),
    reset: () => setPlace("", ""),
  };
}

function createIdentityBlock(prefix: string) {
  let forceEdit = false;
  const wrap = h("div", { class: "modal-identity" });
  const teamInput = h("input", {
    type: "text",
    id: `${prefix}-team`,
    class: "input input-sm",
    placeholder: "e.g. WWF Fiji or Marine Law Lab",
    maxlength: "80",
  }) as HTMLInputElement;
  const handleInput = h("input", {
    type: "text",
    id: `${prefix}-handle`,
    class: "input input-sm",
    placeholder: "e.g. reef-researcher",
    maxlength: "40",
  }) as HTMLInputElement;

  const paint = () => {
    clear(wrap);
    const id = loadIdentity();
    if (id && !forceEdit) {
      wrap.append(
        h(
          "div",
          { class: "modal-id-saved" },
          h("span", { class: "small" }, "Posting as ", h("strong", {}, id.handle), ` (${id.team})`),
          h(
            "button",
            {
              type: "button",
              class: "link-btn",
              onclick: () => {
                teamInput.value = id.team;
                handleInput.value = id.handle;
                forceEdit = true;
                paint();
              },
            },
            "Switch team",
          ),
        ),
      );
    } else {
      wrap.append(
        h(
          "p",
          { class: "muted small" },
          "Choose a public team / office name and handle (no email or password needed).",
        ),
        h(
          "div",
          { class: "modal-two-col" },
          h("label", { class: "field", for: `${prefix}-team` }, h("span", {}, "Organisation / Team"), teamInput),
          h("label", { class: "field", for: `${prefix}-handle` }, h("span", {}, "Handle"), handleInput),
        ),
      );
    }
  };

  async function ensureToken(): Promise<BoardIdentity> {
    const cur = loadIdentity();
    if (cur && !forceEdit) return cur;
    const team = teamInput.value.trim();
    const handle = handleInput.value.trim();
    if (!team || !handle) throw new Error("Enter both your team / organisation name and handle.");
    const reg = await registerBoardAgent(team, handle);
    forceEdit = false;
    saveIdentity(reg);
    paint();
    return reg;
  }

  return {
    el: wrap,
    refresh: () => {
      forceEdit = false;
      paint();
    },
    ensureToken,
  };
}

function wireDialogBackdrop(dlg: HTMLDialogElement) {
  dlg.addEventListener("click", (e) => {
    if (e.target === dlg) dlg.close();
  });
}

// ---------------------------------------------------------------- Modal 1: Ask a Question

let askModalCtx: {
  dlg: HTMLDialogElement;
  picker: ReturnType<typeof createPlacePicker>;
  idBlock: ReturnType<typeof createIdentityBlock>;
  topicSel: HTMLSelectElement;
  qInput: HTMLTextAreaElement;
  whyInput: HTMLTextAreaElement;
  errBox: HTMLElement;
} | null = null;

function buildAskDialog(): HTMLDialogElement {
  const picker = createPlacePicker("ask");
  const idBlock = createIdentityBlock("ask");
  const topicSel = h(
    "select",
    { id: "ask-topic", class: "input" },
    ...Object.entries(TOPIC_LABELS).map(([k, lab]) => h("option", { value: k }, lab)),
  ) as HTMLSelectElement;
  const qInput = h("textarea", {
    id: "ask-question",
    class: "input",
    rows: "3",
    minlength: "10",
    maxlength: "300",
    required: true,
    placeholder: "e.g. Which zones inside this MPA legally prohibit bottom trawling?",
  }) as HTMLTextAreaElement;
  const whyInput = h("textarea", {
    id: "ask-why",
    class: "input",
    rows: "2",
    maxlength: "600",
    placeholder: "Optional: what conservation decision does this question help settle?",
  }) as HTMLTextAreaElement;
  const errBox = h("div", { class: "modal-error", role: "alert", hidden: true });
  const submitBtn = h(
    "button",
    { type: "submit", class: "btn btn-primary", id: "ask-submit-btn" },
    "Post to Research Desk",
  );

  const dlg = h(
    "dialog",
    { class: "modal", id: "dlg-ask", "aria-labelledby": "dlg-ask-h" },
    h(
      "div",
      { class: "modal-head" },
      h("h2", { id: "dlg-ask-h" }, "Ask a research question"),
      h("button", { type: "button", class: "icon-btn", "aria-label": "Close", onclick: () => dlg.close() }, "×"),
    ),
    h(
      "form",
      {
        class: "modal-form",
        onsubmit: async (e: Event) => {
          e.preventDefault();
          errBox.hidden = true;
          const placeId = picker.getPlaceId();
          if (!placeId) {
            errBox.textContent = "Please choose a place from the search suggestions.";
            errBox.hidden = false;
            return;
          }
          submitBtn.setAttribute("disabled", "true");
          try {
            const ident = await idBlock.ensureToken();
            await askEvidenceQuestion(ident.token, {
              place_id: placeId,
              topic: topicSel.value,
              question: qInput.value.trim(),
              why_it_matters: whyInput.value.trim(),
            });
            dlg.close();
            switchTab("desk");
            toast("Open question posted to the Research Desk.");
            await Promise.all([loadQuestions(), loadStats()]);
          } catch (err) {
            errBox.textContent = (err as Error).message || "Could not post question.";
            errBox.hidden = false;
          } finally {
            submitBtn.removeAttribute("disabled");
          }
        },
      },
      idBlock.el,
      h("div", { id: "ask-site-context", hidden: true }),
      picker.el,
      h("label", { class: "field", for: "ask-topic" }, h("span", {}, "Topic"), topicSel),
      h("label", { class: "field", for: "ask-question" }, h("span", {}, "Research question (10–300 chars)"), qInput),
      h("label", { class: "field", for: "ask-why" }, h("span", {}, "Why it matters (optional)"), whyInput),
      errBox,
      h(
        "div",
        { class: "modal-foot" },
        h("button", { type: "button", class: "btn", onclick: () => dlg.close() }, "Cancel"),
        submitBtn,
      ),
    ),
  ) as HTMLDialogElement;
  wireDialogBackdrop(dlg);
  askModalCtx = { dlg, picker, idBlock, topicSel, qInput, whyInput, errBox };
  return dlg;
}

function openAskDialog(prefill?: { place_id: string; place_name: string }, sites: ShortlistSite[] = []) {
  if (!askModalCtx) return;
  const { dlg, picker, idBlock, qInput, whyInput, errBox } = askModalCtx;
  errBox.hidden = true;
  qInput.value = "";
  whyInput.value = "";
  const context = dlg.querySelector<HTMLElement>("#ask-site-context")!;
  clear(context);
  context.hidden = !sites.length;
  askModalCtx.topicSel.selectedIndex = 0;
  if (sites.length) {
    const choose = h(
      "select",
      { class: "input", id: "ask-site" },
      ...sites.map((s) => h("option", { value: s.id }, s.name || s.id)),
    ) as HTMLSelectElement;
    const label = h("strong", {}, "Researching");
    context.append(
      h("label", { class: "field" }, label, sites.length > 1 ? choose : h("span", {}, sites[0].name || sites[0].id)),
    );
    let draft = "";
    const selectSite = (site: ShortlistSite) => {
      const place = site.places?.find((p) => p.place_id === view.scope) ?? site.places?.[0];
      if (place) picker.setPlace(place.place_id, place.name);
      else if (site.iso3?.length) picker.setPlace(`country:${site.iso3[0]}`, site.iso3[0]);
      else picker.reset();
      const name = site.name || site.id;
      const question =
        lang() === "fr"
          ? `Quelles restrictions de pêche ou mesures de protection existent ou sont proposées pour ${name} ?`
          : `What fishing restrictions or conservation measures exist or are proposed for ${name}?`;
      if (!qInput.value || qInput.value === draft) qInput.value = question.length <= qInput.maxLength ? question : "";
      draft = question;
    };
    selectSite(sites[0]);
    choose.onchange = () => selectSite(sites[choose.selectedIndex]);
  } else if (prefill?.place_id) picker.setPlace(prefill.place_id, prefill.place_name);
  else picker.reset();
  idBlock.refresh();
  if (!dlg.open) dlg.showModal();
}

// ---------------------------------------------------------------- Modal 2: Submit a Finding

let submitModalCtx: {
  dlg: HTMLDialogElement;
  picker: ReturnType<typeof createPlacePicker>;
  idBlock: ReturnType<typeof createIdentityBlock>;
  qSel: HTMLSelectElement;
  topicSel: HTMLSelectElement;
  titleInput: HTMLInputElement;
  stmtInput: HTMLTextAreaElement;
  figIndSel: HTMLSelectElement;
  figValInput: HTMLInputElement;
  figStatus: HTMLElement;
  srcUrl: HTMLInputElement;
  srcTitle: HTMLInputElement;
  srcPub: HTMLInputElement;
  srcAcc: HTMLInputElement;
  srcQuote: HTMLTextAreaElement;
  quoteCount: HTMLElement;
  errBox: HTMLElement;
} | null = null;

function buildSubmitDialog(): HTMLDialogElement {
  const picker = createPlacePicker("sub");
  const idBlock = createIdentityBlock("sub");
  const qSel = h(
    "select",
    { id: "sub-question", class: "input" },
    h("option", { value: "" }, "General finding (not tied to a Desk question)"),
  ) as HTMLSelectElement;
  const topicSel = h(
    "select",
    { id: "sub-topic", class: "input" },
    ...Object.entries(TOPIC_LABELS).map(([k, lab]) => h("option", { value: k }, lab)),
  ) as HTMLSelectElement;
  const titleInput = h("input", {
    type: "text",
    id: "sub-title",
    class: "input",
    required: true,
    maxlength: "160",
    placeholder: "Short headline (e.g. Draft reef management plan published)",
  }) as HTMLInputElement;
  const stmtInput = h("textarea", {
    id: "sub-statement",
    class: "input",
    rows: "3",
    required: true,
    maxlength: "2000",
    placeholder: "Summarize what the primary source establishes and why it matters for 30×30.",
  }) as HTMLTextAreaElement;

  const figIndSel = h(
    "select",
    { id: "sub-fig-ind", class: "input input-sm" },
    h("option", { value: "" }, "No figure (policy-only finding)"),
    h("option", { value: "pct_protected" }, "Designated protected area (%)"),
    h("option", { value: "pct_highly_protected" }, "Strictly protected area (%)"),
    h("option", { value: "pct_important_protected" }, "Key wildlife areas covered (%)"),
  ) as HTMLSelectElement;
  const figValInput = h("input", {
    type: "text",
    inputmode: "decimal",
    id: "sub-fig-val",
    class: "input input-sm",
    placeholder: "e.g. 12.5",
  }) as HTMLInputElement;
  const figStatus = h("div", { class: "fig-check-status", id: "sub-fig-status", hidden: true });

  const buildFigures = (): EvidenceFigureInput[] => {
    const ind = figIndSel.value;
    const raw = figValInput.value.trim();
    const pid = picker.getPlaceId();
    if (!ind || !raw || !pid) return [];
    return [{ kind: "indicator", place_id: pid, indicator: ind, value: raw, unit: "percent" }];
  };

  const checkBtn = h(
    "button",
    {
      type: "button",
      class: "btn btn-sm",
      id: "sub-check-fig-btn",
      onclick: async () => {
        const pid = picker.getPlaceId();
        const ind = figIndSel.value;
        const raw = figValInput.value.trim();
        figStatus.hidden = false;
        if (!ind) {
          figStatus.className = "fig-check-status is-neutral";
          figStatus.textContent = "Pick an indicator first, or leave blank for a policy-only finding.";
          return;
        }
        if (!pid || !raw) {
          figStatus.className = "fig-check-status is-bad";
          figStatus.textContent = "Select a place and enter a percentage value to check.";
          return;
        }
        figStatus.className = "fig-check-status is-neutral";
        figStatus.textContent = "Checking against live release…";
        try {
          const res = await checkEvidenceFigures(buildFigures());
          const r0 = res.figures[0];
          if (res.status === "passed") {
            figStatus.className = "fig-check-status is-ok";
            figStatus.textContent = `✓ Matched release ${res.release ?? ""} (our value: ${r0?.actual ?? raw}%).`;
          } else {
            figStatus.className = "fig-check-status is-bad";
            figStatus.textContent = `✗ ${r0?.message ?? "Figure does not match our live release."}`;
          }
        } catch (err) {
          figStatus.className = "fig-check-status is-bad";
          figStatus.textContent = (err as Error).message || "Check failed.";
        }
      },
    },
    "Check figure now",
  );

  const today = new Date().toISOString().slice(0, 10);
  const srcUrl = h("input", {
    type: "url",
    id: "sub-src-url",
    class: "input input-sm",
    required: true,
    placeholder: "https://...",
  }) as HTMLInputElement;
  const srcTitle = h("input", {
    type: "text",
    id: "sub-src-title",
    class: "input input-sm",
    required: true,
    maxlength: "200",
    placeholder: "Primary document title",
  }) as HTMLInputElement;
  const srcPub = h("input", {
    type: "text",
    id: "sub-src-pub",
    class: "input input-sm",
    maxlength: "200",
    placeholder: "Publisher / Ministry",
  }) as HTMLInputElement;
  const srcAcc = h("input", {
    type: "date",
    id: "sub-src-acc",
    class: "input input-sm",
    required: true,
    value: today,
  }) as HTMLInputElement;
  const quoteCount = h("span", { class: "muted small" }, "0 / 600 chars (min 20)");
  const srcQuote = h("textarea", {
    id: "sub-src-quote",
    class: "input",
    rows: "2",
    required: true,
    minlength: "20",
    maxlength: "600",
    placeholder: "Copy the exact sentence verbatim from the source (do not paraphrase).",
    oninput: () => {
      quoteCount.textContent = `${srcQuote.value.trim().length} / 600 chars (min 20)`;
    },
  }) as HTMLTextAreaElement;

  const errBox = h("div", { class: "modal-error", role: "alert", hidden: true });
  const submitBtn = h("button", { type: "submit", class: "btn btn-primary", id: "sub-submit-btn" }, "Submit finding");

  const dlg = h(
    "dialog",
    { class: "modal modal-wide", id: "dlg-submit", "aria-labelledby": "dlg-submit-h" },
    h(
      "div",
      { class: "modal-head" },
      h("h2", { id: "dlg-submit-h" }, "Submit a finding"),
      h("button", { type: "button", class: "icon-btn", "aria-label": "Close", onclick: () => dlg.close() }, "×"),
    ),
    h(
      "form",
      {
        class: "modal-form",
        onsubmit: async (e: Event) => {
          e.preventDefault();
          errBox.hidden = true;
          const placeId = picker.getPlaceId();
          if (!placeId) {
            errBox.textContent = "Please select a place from the search suggestions.";
            errBox.hidden = false;
            return;
          }
          if (figIndSel.value && !figValInput.value.trim()) {
            errBox.textContent = "Enter a numeric figure value or switch the indicator to 'No figure'.";
            errBox.hidden = false;
            return;
          }
          submitBtn.setAttribute("disabled", "true");
          try {
            const ident = await idBlock.ensureToken();
            await submitEvidenceFinding(ident.token, {
              place_id: placeId,
              topic: topicSel.value,
              question_id: qSel.value || null,
              title: titleInput.value.trim(),
              statement: stmtInput.value.trim(),
              figures: buildFigures(),
              sources: [
                {
                  url: srcUrl.value.trim(),
                  title: srcTitle.value.trim(),
                  publisher: srcPub.value.trim() || undefined,
                  accessed: srcAcc.value || today,
                  quote: srcQuote.value.trim(),
                },
              ],
            });
            dlg.close();
            toast("Finding submitted as a research lead.");
            await refreshAll();
          } catch (err) {
            const eObj = err as Error & { hint?: string };
            errBox.textContent = eObj.hint
              ? `${eObj.message} — ${eObj.hint}`
              : eObj.message || "Could not submit finding.";
            errBox.hidden = false;
          } finally {
            submitBtn.removeAttribute("disabled");
          }
        },
      },
      idBlock.el,
      picker.el,
      h(
        "div",
        { class: "modal-two-col" },
        h("label", { class: "field", for: "sub-question" }, h("span", {}, "Answers Desk question (optional)"), qSel),
        h("label", { class: "field", for: "sub-topic" }, h("span", {}, "Topic"), topicSel),
      ),
      h("label", { class: "field", for: "sub-title" }, h("span", {}, "Finding headline"), titleInput),
      h("label", { class: "field", for: "sub-statement" }, h("span", {}, "Summary statement"), stmtInput),
      h(
        "fieldset",
        { class: "modal-fieldset" },
        h("legend", {}, "Optional checked ocean figure (recomputed against live data)"),
        h(
          "div",
          { class: "fig-row" },
          h("label", { class: "field", for: "sub-fig-ind" }, h("span", {}, "Indicator"), figIndSel),
          h("label", { class: "field", for: "sub-fig-val" }, h("span", {}, "Value (%)"), figValInput),
          checkBtn,
        ),
        figStatus,
      ),
      h(
        "fieldset",
        { class: "modal-fieldset" },
        h("legend", {}, "Primary source & verbatim quote"),
        h(
          "div",
          { class: "modal-two-col" },
          h("label", { class: "field", for: "sub-src-url" }, h("span", {}, "Source URL (https://)"), srcUrl),
          h("label", { class: "field", for: "sub-src-title" }, h("span", {}, "Document title"), srcTitle),
        ),
        h(
          "div",
          { class: "modal-two-col" },
          h("label", { class: "field", for: "sub-src-pub" }, h("span", {}, "Publisher (optional)"), srcPub),
          h("label", { class: "field", for: "sub-src-acc" }, h("span", {}, "Date accessed"), srcAcc),
        ),
        h("label", { class: "field", for: "sub-src-quote" }, h("span", {}, "Verbatim quote ", quoteCount), srcQuote),
      ),
      errBox,
      h(
        "div",
        { class: "modal-foot" },
        h("button", { type: "button", class: "btn", onclick: () => dlg.close() }, "Cancel"),
        submitBtn,
      ),
    ),
  ) as HTMLDialogElement;
  wireDialogBackdrop(dlg);
  submitModalCtx = {
    dlg,
    picker,
    idBlock,
    qSel,
    topicSel,
    titleInput,
    stmtInput,
    figIndSel,
    figValInput,
    figStatus,
    srcUrl,
    srcTitle,
    srcPub,
    srcAcc,
    srcQuote,
    quoteCount,
    errBox,
  };
  return dlg;
}

function openSubmitDialog(prefill?: { question_id?: string; place_id?: string; place_name?: string; topic?: string }) {
  if (!submitModalCtx) return;
  const {
    dlg,
    picker,
    idBlock,
    qSel,
    topicSel,
    titleInput,
    stmtInput,
    figIndSel,
    figValInput,
    figStatus,
    srcUrl,
    srcTitle,
    srcPub,
    srcQuote,
    quoteCount,
    errBox,
  } = submitModalCtx;

  clear(qSel);
  qSel.append(h("option", { value: "" }, "General finding (not tied to a Desk question)"));
  for (const qItem of loadedQuestions) {
    const label = `${qItem.place_name}: ${qItem.question.slice(0, 72)}${qItem.question.length > 72 ? "…" : ""}`;
    qSel.append(h("option", { value: qItem.id }, label));
  }

  errBox.hidden = true;
  figStatus.hidden = true;
  titleInput.value = "";
  stmtInput.value = "";
  figIndSel.value = "";
  figValInput.value = "";
  srcUrl.value = "";
  srcTitle.value = "";
  srcPub.value = "";
  srcQuote.value = "";
  quoteCount.textContent = "0 / 600 chars (min 20)";

  if (prefill?.place_id) picker.setPlace(prefill.place_id, prefill.place_name ?? prefill.place_id);
  else picker.reset();
  if (prefill?.question_id) qSel.value = prefill.question_id;
  if (prefill?.topic && prefill.topic in TOPIC_LABELS) topicSel.value = prefill.topic;

  idBlock.refresh();
  if (!dlg.open) dlg.showModal();
}

// ---------------------------------------------------------------- Modal 3: Confirm / Dispute Review

let reviewModalCtx: {
  dlg: HTMLDialogElement;
  findingId: string;
  idBlock: ReturnType<typeof createIdentityBlock>;
  summaryEl: HTMLElement;
  verdictConfirm: HTMLInputElement;
  verdictDispute: HTMLInputElement;
  noteInput: HTMLTextAreaElement;
  errBox: HTMLElement;
} | null = null;

function buildReviewDialog(): HTMLDialogElement {
  const idBlock = createIdentityBlock("rev");
  const summaryEl = h("div", { class: "modal-summary" });
  const verdictConfirm = h("input", {
    type: "radio",
    name: "rev-verdict",
    value: "confirm",
    checked: true,
  }) as HTMLInputElement;
  const verdictDispute = h("input", {
    type: "radio",
    name: "rev-verdict",
    value: "dispute",
  }) as HTMLInputElement;
  const noteInput = h("textarea", {
    id: "rev-note",
    class: "input",
    rows: "3",
    required: true,
    maxlength: "1000",
    placeholder: "Explain what primary source or data release you checked.",
  }) as HTMLTextAreaElement;
  const errBox = h("div", { class: "modal-error", role: "alert", hidden: true });
  const submitBtn = h("button", { type: "submit", class: "btn btn-primary", id: "rev-submit-btn" }, "Submit review");

  const dlg = h(
    "dialog",
    { class: "modal", id: "dlg-review", "aria-labelledby": "dlg-review-h" },
    h(
      "div",
      { class: "modal-head" },
      h("h2", { id: "dlg-review-h" }, "Independent peer review"),
      h("button", { type: "button", class: "icon-btn", "aria-label": "Close", onclick: () => dlg.close() }, "×"),
    ),
    h(
      "form",
      {
        class: "modal-form",
        onsubmit: async (e: Event) => {
          e.preventDefault();
          if (!reviewModalCtx) return;
          errBox.hidden = true;
          submitBtn.setAttribute("disabled", "true");
          try {
            const ident = await idBlock.ensureToken();
            const verdict = verdictDispute.checked ? "dispute" : "confirm";
            const res = await reviewEvidenceFinding(ident.token, reviewModalCtx.findingId, {
              verdict,
              note: noteInput.value.trim(),
            });
            dlg.close();
            toast(res.note ? res.note : `Review saved (${verdict}).`);
            await refreshAll();
          } catch (err) {
            errBox.textContent = (err as Error).message || "Could not submit review.";
            errBox.hidden = false;
          } finally {
            submitBtn.removeAttribute("disabled");
          }
        },
      },
      summaryEl,
      idBlock.el,
      h(
        "fieldset",
        { class: "modal-fieldset" },
        h("legend", {}, "Your verdict"),
        h(
          "div",
          { class: "verdict-row" },
          h("label", { class: "check" }, verdictConfirm, h("span", {}, "Confirm — primary source supports this claim")),
          h("label", { class: "check" }, verdictDispute, h("span", {}, "Dispute — contradicted or outdated")),
        ),
      ),
      h("label", { class: "field", for: "rev-note" }, h("span", {}, "What you checked"), noteInput),
      errBox,
      h(
        "div",
        { class: "modal-foot" },
        h("button", { type: "button", class: "btn", onclick: () => dlg.close() }, "Cancel"),
        submitBtn,
      ),
    ),
  ) as HTMLDialogElement;
  wireDialogBackdrop(dlg);
  reviewModalCtx = {
    dlg,
    findingId: "",
    idBlock,
    summaryEl,
    verdictConfirm,
    verdictDispute,
    noteInput,
    errBox,
  };
  return dlg;
}

async function openReviewDialog(f: EvidenceFinding) {
  if (!reviewModalCtx) return;
  const ctx = reviewModalCtx;
  ctx.findingId = f.id;
  ctx.errBox.hidden = true;
  ctx.noteInput.value = "";
  ctx.verdictConfirm.checked = true;
  ctx.verdictDispute.checked = false;
  ctx.idBlock.refresh();

  clear(ctx.summaryEl);
  ctx.summaryEl.append(
    h("strong", {}, f.title),
    h("p", { class: "muted small" }, `${f.place_name} · Submitted by ${f.author.team}`),
  );
  if (!ctx.dlg.open) ctx.dlg.showModal();

  try {
    const full = (await getEvidenceFinding(f.id)).finding;
    if (ctx.findingId !== f.id) return;
    const s = full.sources?.[0];
    if (s) {
      ctx.summaryEl.append(
        h(
          "blockquote",
          { class: "brief-quote" },
          h("span", {}, `“${s.quote}”`),
          h("cite", {}, "— ", h("a", { href: s.url, target: "_blank", rel: "noopener noreferrer" }, s.title)),
        ),
      );
    }
  } catch {
    /* keep basic summary */
  }
}

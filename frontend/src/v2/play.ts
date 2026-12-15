// Ocean Case Files, the /play game (product-vision.md "/play", docs/wiki/v2-app.md "Ocean Case Files").
// /play lists the cases. A case is played on /map: a case panel at the top of the side panel holds
// the story, candidate places, a few scripted questions, the three evidence slots and Submit.
// Stars come from the server (POST /api/v2/cases/{id}/score); nothing is scored in the browser.
// Written for players about 10 to 14 and for any adult who has never used the map before.
import { clear } from "../dom";
import { trData } from "../i18n";
import { type CaseFile, type CaseRow, type CaseScore, getCase, getCases, scoreCase } from "./api";
import { activeArea, analyse } from "./area";
import { caseSlots, onSlotsChange, SLOT_KEYS, type SlotKey, setCaseForSlots, setSlot } from "./caseslot";
import { closeChat } from "./chat";
import { openDetails } from "./details";
import { compact, fillNumbers, km2, share } from "./format";
import { PILLAR_NAMES } from "./pillars";
import { onChange, toast, update, view } from "./state";
import { emptyBox, errorBox, h, loading } from "./ui";
import { MAX_SHORTLIST } from "./urlstate";

const SLOT_PILLAR: Record<SlotKey, string> = {
  wildlife: PILLAR_NAMES.wildlife,
  human: PILLAR_NAMES.human,
  governance: PILLAR_NAMES.governance,
};

type CaseStep = 1 | 2 | 3 | 4;

let current: CaseFile | null = null;
let result: CaseScore | null = null;
let scoring = false;
let asked: string[] = [];
let viewedCandidates = new Set<string>();
let activeCandidateId: string | null = null;
let currentStep: CaseStep = 1;
let lastAreaId: string | null = null;

const askedKey = (id: string) => `gdsc-case-${id}-asked`;
const stepKey = (id: string) => `gdsc-case-${id}-step`;

function loadStep(id: string): CaseStep {
  try {
    const n = Number(sessionStorage.getItem(stepKey(id)));
    return n === 1 || n === 2 || n === 3 || n === 4 ? n : 1;
  } catch {
    return 1;
  }
}

function saveStep() {
  if (!current) return;
  try {
    sessionStorage.setItem(stepKey(current.id), String(currentStep));
  } catch {
    /* private mode */
  }
}

function goToStep(n: CaseStep) {
  currentStep = n;
  saveStep();
  renderPanel();
  const scroll = panel?.querySelector<HTMLElement>(".case-scroll");
  if (scroll) scroll.scrollTop = 0;
}

function loadAsked(id: string): string[] {
  try {
    const v = JSON.parse(sessionStorage.getItem(askedKey(id)) ?? "[]") as unknown;
    return Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : [];
  } catch {
    return [];
  }
}

function saveAsked() {
  if (!current) return;
  try {
    sessionStorage.setItem(askedKey(current.id), JSON.stringify(asked));
  } catch {
    /* private mode: questions are remembered for this page only */
  }
}

// Case texts are translated when they arrive (trData); numbers are filled in the page language.
const fill = (text: string) => fillNumbers(text, current?.numbers ?? [], true);

// ---------------------------------------------------------------- /play: the case list

const CASE_MEDIA: Record<string, { src: string; alt: string; tag: string }> = {
  "fiji-next-park": {
    src: "/images/case-fiji.png",
    alt: "Illustration of Fiji coral reefs, islands, and a small traditional fishing boat",
    tag: "Coral reefs vs. fishing",
  },
  "mountains-under-the-sea": {
    src: "/images/case-seamounts.png",
    alt: "Illustration of deep-sea volcanic seamounts with corals and whales",
    tag: "High-seas underwater mountains",
  },
  "park-far-away": {
    src: "/images/case-atolls.png",
    alt: "Illustration of remote Pacific coral atolls and a patrol boat",
    tag: "Remote patrol challenge",
  },
  "the-claim": {
    src: "/images/case-mining.png",
    alt: "Illustration of deep-sea polymetallic nodules and gliding petrels",
    tag: "Deep-sea mining claims",
  },
};

export function renderPlay(el: HTMLElement) {
  clear(el);
  const list = h("div", { class: "grid-2 case-list", id: "case-list" }, loading("Loading cases…"));
  let firstCase: Pick<CaseRow, "id" | "place"> = {
    id: "fiji-next-park",
    place: {
      place_id: "country:FJI",
      name: "Fiji",
      map: { place: "country:FJI", layers: ["kba", "wdpa-mpa", "wdpa-oecm", "gfw"] },
    },
  };
  const startFirstBtn = h(
    "button",
    {
      type: "button",
      class: "btn btn-primary",
      id: "play-start-first",
      onclick: () => startCase(firstCase),
    },
    "Start Case 1: Fiji's next marine park →",
  );

  el.append(
    h(
      "div",
      { class: "page-inner" },
      h(
        "section",
        { class: "home-hero play-hero", "aria-labelledby": "play-h" },
        h(
          "div",
          { class: "home-hero-top" },
          h(
            "div",
            { class: "home-hero-copy" },
            h("span", { class: "eyebrow" }, "Play · Interactive Ocean Mystery"),
            h("h1", { id: "play-h" }, "Ocean Case Files"),
            h(
              "p",
              { class: "hero-text" },
              "Can you design a marine park that actually works? Pick a real corner of the ocean, interview local voices, weigh wildlife against fishing or mining, and draw your reserve on the live map — in about 5 minutes, no account or ocean science background needed.",
            ),
            h(
              "div",
              { class: "play-pills" },
              h("span", { class: "pill pill-accent" }, "5–6 min per case"),
              h("span", { class: "pill pill-core" }, "Real satellite & ocean data"),
              h("span", { class: "pill pill-good" }, "Earn up to 3 stars"),
              h("span", { class: "pill pill-core" }, "No signup needed"),
            ),
            h(
              "div",
              { class: "hero-actions" },
              startFirstBtn,
              h(
                "button",
                {
                  type: "button",
                  class: "btn",
                  onclick: () => document.getElementById("cases-h")?.scrollIntoView({ behavior: "smooth" }),
                },
                "Browse all 4 cases ↓",
              ),
            ),
          ),
          h(
            "div",
            { class: "home-hero-media" },
            h("img", {
              src: "/images/hero-play.png",
              alt: "Illustration of marine ecosystems and an ocean chart for exploring marine park cases",
              class: "home-hero-img",
              width: "640",
              height: "400",
              fetchpriority: "high",
            }),
          ),
        ),
      ),
      h(
        "section",
        { class: "section-stack", "aria-labelledby": "cases-h" },
        h(
          "div",
          { class: "section-head" },
          h("h2", { id: "cases-h" }, "Choose a case to investigate"),
          h(
            "span",
            { class: "muted small" },
            "Each mystery opens inside the real 30×30 ocean map with local data and characters.",
          ),
        ),
        list,
      ),
      h(
        "section",
        { class: "panel play-how", "aria-labelledby": "play-how-h" },
        h(
          "div",
          { class: "panel-head" },
          h("h2", { id: "play-how-h" }, "How a case works"),
          h("span", { class: "muted small" }, "Four quick steps inside the real ocean map"),
        ),
        h(
          "ol",
          { class: "play-steps" },
          h(
            "li",
            { class: "play-step-card" },
            h("span", { class: "play-step-num", "aria-hidden": "true" }, "1"),
            h("strong", {}, "Read the brief"),
            h("p", { class: "muted small" }, "A community or ocean office asks you where a new marine park should go."),
          ),
          h(
            "li",
            { class: "play-step-card" },
            h("span", { class: "play-step-num", "aria-hidden": "true" }, "2"),
            h("strong", {}, "Question the witnesses"),
            h(
              "p",
              { class: "muted small" },
              "Fly to candidate places on the map and ask up to 2 local voices for clues.",
            ),
          ),
          h(
            "li",
            { class: "play-step-card" },
            h("span", { class: "play-step-num", "aria-hidden": "true" }, "3"),
            h("strong", {}, "Gather 3 clues"),
            h(
              "p",
              { class: "muted small" },
              `Pick real data clues for ${PILLAR_NAMES.wildlife}, ${PILLAR_NAMES.human} and ${PILLAR_NAMES.governance}.`,
            ),
          ),
          h(
            "li",
            { class: "play-step-card" },
            h("span", { class: "play-step-num", "aria-hidden": "true" }, "4"),
            h("strong", {}, "Draw & score"),
            h(
              "p",
              { class: "muted small" },
              "Sketch your park on the map, earn up to 3 stars, and add it to your 30×30 shortlist.",
            ),
          ),
        ),
        h(
          "p",
          { class: "muted small" },
          "The places and numbers are real. The people you question are made up, but their answers use real data. " +
            "Numbers are approximate: they come from global maps that can't see everything, such as small fishing boats.",
        ),
      ),
    ),
  );
  void getCases()
    .then(trData)
    .then((r) => {
      clear(list);
      if (!r.cases.length) list.append(emptyBox("No cases yet."));
      if (r.cases[0]) {
        firstCase = r.cases[0];
        startFirstBtn.textContent = `Start Case ${r.cases[0].order}: ${r.cases[0].title} →`;
      }
      for (const c of r.cases) list.append(caseCard(c));
    })
    .catch((e: Error) => {
      clear(list);
      list.append(errorBox(`The cases could not be loaded: ${e.message}`));
    });
}

function caseCard(c: CaseRow) {
  const media = CASE_MEDIA[c.id];
  return h(
    "article",
    { class: "card story-card case-card", "data-case": c.id },
    media
      ? h(
          "div",
          { class: "story-media" },
          h("img", {
            src: media.src,
            alt: media.alt,
            class: "story-img",
            loading: "lazy",
            width: "480",
            height: "270",
          }),
        )
      : null,
    h(
      "div",
      { class: "story-body" },
      h(
        "div",
        { class: "case-meta-row" },
        h("span", { class: "eyebrow" }, `Case ${c.order} · ${c.place.name} · about ${c.minutes} minutes`),
        media ? h("span", { class: "pill pill-accent" }, media.tag) : null,
      ),
      h("h3", {}, c.title),
      h("p", { class: "muted small" }, c.teaser),
      h(
        "div",
        { class: "card-actions" },
        h("button", { type: "button", class: "btn btn-sm btn-primary", onclick: () => startCase(c) }, "Start case"),
      ),
    ),
  );
}

export function startCase(c: Pick<CaseRow, "id" | "place">) {
  const map = c.place.map ?? {};
  update({
    page: "map",
    case: c.id,
    place: map.place ?? c.place.place_id,
    layers: map.layers ?? [],
    lens: null,
    site: null,
    at: null,
    tab: "context",
  });
  document.getElementById("main")?.focus({ preventScroll: true });
}

function leaveCase() {
  update({ case: null });
}

// ---------------------------------------------------------------- the case panel on /map

let panel: HTMLElement | null = null;
let loadedId: string | null = null;

function setCaseChildren(host: HTMLElement, ...nodes: (Node | string | null)[]) {
  const resizers = [...host.querySelectorAll<HTMLElement>(":scope > .panel-resizer")];
  clear(host);
  for (const n of nodes) if (n !== null) host.append(n);
  for (const r of resizers) host.append(r);
}

function notifyMapResize() {
  document.dispatchEvent(new CustomEvent("v2resize"));
  setTimeout(() => document.dispatchEvent(new CustomEvent("v2resize")), 230);
}

export function setupPlay() {
  panel = document.getElementById("case-sec");
  onChange((changed) => {
    if (changed.has("case") || changed.has("page")) void syncCase();
  });
  onSlotsChange(() => {
    if (current) {
      currentStep = 3;
      saveStep();
    }
    renderPanel();
  });
  // A drawn area finished its analysis: jump to Step 4 (if new) and refresh the "your area" line.
  document.addEventListener("v2details", () => {
    const aid = activeArea()?.id ?? null;
    if (current && aid && aid !== lastAreaId) {
      lastAreaId = aid;
      currentStep = 4;
      saveStep();
    } else if (!aid) {
      lastAreaId = null;
    }
    renderPanel();
  });
  void syncCase();
}

async function syncCase() {
  const id = view.page === "map" ? view.case : null;
  document.body.toggleAttribute("data-case", !!id);
  if (!panel) return;
  if (!id) {
    panel.hidden = true;
    if (current) setCaseForSlots(null);
    current = null;
    loadedId = null;
    viewedCandidates = new Set();
    activeCandidateId = null;
    currentStep = 1;
    lastAreaId = null;
    notifyMapResize();
    return;
  }
  closeChat();
  panel.hidden = false;
  notifyMapResize();
  if (loadedId === id && current) return renderPanel();
  loadedId = id;
  result = null;
  viewedCandidates = new Set();
  activeCandidateId = null;
  setCaseChildren(panel, loading("Opening the case…"));
  try {
    const c = trData(await getCase(id));
    if (loadedId !== id) return;
    current = c;
    asked = loadAsked(id);
    currentStep = loadStep(id);
    lastAreaId = activeArea()?.id ?? null;
    setCaseForSlots(id);
    renderPanel();
    // The clue buttons appear in the details drawer once the case is known.
    document.dispatchEvent(new CustomEvent("v2details"));
  } catch (e) {
    setCaseChildren(
      panel,
      errorBox(`This case could not be opened: ${(e as Error).message}`),
      h("button", { type: "button", class: "link-btn", onclick: leaveCase }, "Leave the case"),
    );
  }
}

const NEXT_LABELS: Record<1 | 2 | 3, string> = {
  1: "Ask for help",
  2: "Collect evidence",
  3: "Draw your park",
};

function nextStepHint(c: CaseFile, filled: number, stepNum: CaseStep): string {
  const area = activeArea();
  if (stepNum === 1) {
    return 'Click "Fly to" on a candidate site to see it on the map, then click Next to ask local voices.';
  }
  if (stepNum === 2) {
    const left = Math.max(0, c.pings.budget - asked.length);
    return left > 0
      ? `Ask up to ${left} more local voice${left === 1 ? "" : "s"} below, then click Next to gather clues.`
      : "You have asked all your questions. Click Next to collect 3 evidence clues.";
  }
  if (stepNum === 3) {
    return filled < 3
      ? `Click "Show the clues for ${c.place.name}" below, then click "Use as clue" on one card in each pillar under the map (${filled}/3 clues).`
      : "All 3 clues collected! Click Next to draw your park on the map.";
  }
  if (result?.status === "ok" && result.solved) {
    return "Case solved! Review your 3 stars below, add the winning areas to your 30×30 shortlist, or try another case.";
  }
  if (area && !area.busy) {
    return 'Your park is drawn. Review the summary below and click "Submit my park" to score it.';
  }
  return 'Click "Draw area", click points around your chosen park on the map, press Finish, then submit.';
}

function renderPanel() {
  if (!panel || !current || panel.hidden) return;
  const c = current;
  const scroll = panel.querySelector<HTMLElement>(".case-scroll");
  const top = scroll?.scrollTop ?? 0;
  const filled = SLOT_KEYS.filter((k) => caseSlots.picks[k]).length;
  const area = activeArea();
  const nextHint = nextStepHint(c, filled, currentStep);

  const progressPill = (n: CaseStep, label: string, done: boolean) =>
    h(
      "button",
      {
        type: "button",
        class: ["case-prog-pill", done ? "is-done" : "", currentStep === n ? "is-current" : ""]
          .filter(Boolean)
          .join(" "),
        "aria-current": currentStep === n ? "step" : null,
        onclick: () => goToStep(n),
      },
      done ? `✓ ${label}` : label,
    );

  const head = h(
    "div",
    { class: "case-drawer-head" },
    h(
      "div",
      { class: "case-head" },
      h("span", { class: "eyebrow" }, `Case ${c.order} · ${c.place.name}`),
      h("button", { type: "button", class: "btn btn-sm", onclick: leaveCase }, "Leave case"),
    ),
    h("h2", { id: "case-h", class: "case-title" }, c.title),
    h(
      "div",
      { class: "case-progress", role: "navigation", "aria-label": "Case steps" },
      progressPill(1, "1. Sites", viewedCandidates.size > 0),
      progressPill(2, `2. Ask (${asked.length}/${c.pings.budget})`, asked.length >= c.pings.budget),
      progressPill(3, `3. Clues (${filled}/3)`, filled === 3),
      progressPill(4, "4. Park", !!result?.solved || (!!area && !area.busy)),
    ),
  );

  const briefBox =
    currentStep === 1
      ? h(
          "div",
          { class: "case-brief-box" },
          h("p", { class: "case-story" }, fill(c.story)),
          h("p", { class: "case-goal" }, h("strong", {}, "Your goal: "), c.goal),
          ...(c.star_labels?.length
            ? [h("p", { class: "muted small case-star-labels" }, `Stars to earn: ${c.star_labels.join(" · ")}.`)]
            : []),
          h("p", { class: "muted small" }, "Tip: use Layer Studio on the left to toggle map layers or check colors."),
        )
      : h(
          "div",
          { class: "case-brief-box is-compact" },
          h("p", { class: "case-goal" }, h("strong", {}, "Your goal: "), c.goal),
          ...(c.star_labels?.length
            ? [h("p", { class: "muted small case-star-labels" }, `Stars to earn: ${c.star_labels.join(" · ")}.`)]
            : []),
          h(
            "details",
            { class: "case-story-details" },
            h("summary", {}, "Read case story & tip"),
            h("p", { class: "case-story" }, fill(c.story)),
            h("p", { class: "muted small" }, "Tip: use Layer Studio on the left to toggle map layers or check colors."),
          ),
        );

  const stepNode =
    currentStep === 1
      ? candidatesBlock(c, true, viewedCandidates.size > 0)
      : currentStep === 2
        ? pingsBlock(c, true, asked.length >= c.pings.budget)
        : currentStep === 3
          ? slotsBlock(c, true, filled === 3)
          : drawBlock(c, true, !!result?.solved);

  const stepNav = h(
    "div",
    { class: "case-step-nav" },
    currentStep > 1
      ? h(
          "button",
          {
            type: "button",
            id: "case-step-prev",
            class: "btn btn-sm",
            onclick: () => goToStep((currentStep - 1) as CaseStep),
          },
          "← Back",
        )
      : h("span", { class: "case-step-spacer" }),
    h("span", { class: "muted small case-step-counter" }, `Step ${currentStep} of 4`),
    currentStep !== 4
      ? h(
          "button",
          {
            type: "button",
            id: "case-step-next",
            class: "btn btn-sm btn-primary",
            onclick: () => goToStep((currentStep + 1) as CaseStep),
          },
          `Next: ${NEXT_LABELS[currentStep]} →`,
        )
      : h("span", { class: "case-step-spacer" }),
  );

  const body = h(
    "div",
    { class: "case-scroll" },
    h("div", { class: "case-next-hint", role: "status" }, h("strong", {}, "Next: "), nextHint),
    briefBox,
    stepNode,
    stepNav,
    ...(currentStep === 4 && result ? [resultBlock(c, result)] : []),
    h("p", { class: "muted small case-credit" }, ...c.attribution),
  );

  setCaseChildren(panel, head, body);
  const nextScroll = panel.querySelector<HTMLElement>(".case-scroll");
  if (nextScroll) nextScroll.scrollTop = top;
}

function step(
  n: number,
  title: string,
  opts: { active?: boolean; done?: boolean; badge?: string },
  ...children: (Node | string | null)[]
) {
  const cls = ["case-step", "case-step-card", opts.active ? "is-current" : "", opts.done ? "is-done" : ""]
    .filter(Boolean)
    .join(" ");
  return h(
    "section",
    { class: cls, id: `case-step-${n}`, "aria-label": `Step ${n}: ${title}` },
    h(
      "div",
      { class: "case-step-head" },
      h("h3", {}, `${n}. ${title}`),
      opts.badge ? h("span", { class: `pill ${opts.done ? "pill-good" : "pill-core"}` }, opts.badge) : null,
    ),
    ...children,
  );
}

function protectedText(s: number | null) {
  if (s === null || s === undefined) return "Protection not known";
  if (s < 0.001) return "Almost no protection";
  return `About ${share(s)} protected`;
}

function candidatesBlock(c: CaseFile, active: boolean, done: boolean) {
  const ul = h("ul", { class: "case-cands" });
  for (const x of c.candidates) {
    const isViewing = activeCandidateId === x.site_id;
    ul.append(
      h(
        "li",
        { class: isViewing ? "is-viewing" : "" },
        h(
          "div",
          { class: "case-cand-top" },
          h("strong", {}, x.name),
          h(
            "button",
            {
              type: "button",
              class: `btn btn-sm ${isViewing ? "btn-primary" : ""}`,
              "aria-label": `Fly to ${x.name}`,
              onclick: () => {
                viewedCandidates.add(x.site_id);
                activeCandidateId = x.site_id;
                document.dispatchEvent(new CustomEvent("v2zoom", { detail: { bbox: x.bbox } }));
                renderPanel();
              },
            },
            isViewing ? "Viewing" : "Fly to",
          ),
        ),
        h("span", { class: "muted small" }, `${x.hint} ${km2(x.area_km2 ?? 0)} · ${protectedText(x.protected_share)}.`),
      ),
    );
  }
  return step(1, "Look at the candidate places", { active, done, badge: `${c.candidates.length} sites` }, ul);
}

function pingsBlock(c: CaseFile, active: boolean, done: boolean) {
  const left = Math.max(0, c.pings.budget - asked.length);
  const ul = h("ul", { class: "case-pings" });
  for (const q of c.pings.questions) {
    const isDone = asked.includes(q.id);
    ul.append(
      h(
        "li",
        { class: isDone ? "is-asked" : "" },
        isDone
          ? h(
              "div",
              {},
              h("p", { class: "ping-q" }, h("strong", {}, `${q.character}: `), `"${q.question}"`),
              h("p", { class: "ping-a" }, fill(q.answer)),
            )
          : h(
              "button",
              {
                type: "button",
                class: "ping-btn",
                disabled: left === 0 ? "" : null,
                onclick: () => {
                  asked = [...asked, q.id];
                  saveAsked();
                  renderPanel();
                },
              },
              h("strong", {}, `Ask ${q.character}: `),
              `"${q.question}"`,
            ),
      ),
    );
  }
  return step(
    2,
    "Ask for help",
    { active, done, badge: `${asked.length}/${c.pings.budget} asked` },
    h(
      "p",
      { class: "muted small", "aria-live": "polite" },
      left
        ? `You can ask ${left} more question${left === 1 ? "" : "s"}. Choose the ones that help you most.`
        : "You have used all your questions.",
    ),
    ul,
  );
}

function slotsBlock(c: CaseFile, active: boolean, done: boolean) {
  const list = h("ul", { class: "case-slots" });
  const fb = new Map((result?.slots ?? []).map((s) => [s.slot, s]));
  let filled = 0;
  for (const k of SLOT_KEYS) {
    const spec = c.slots[k];
    const pick = caseSlots.picks[k];
    if (pick) filled++;
    const f = fb.get(k);
    list.append(
      h(
        "li",
        { class: `case-slot ${pick ? "is-filled" : ""}`, "data-slot": k },
        h(
          "div",
          { class: "slot-q" },
          h("strong", {}, spec.question),
          h("span", { class: "muted small" }, ` ${SLOT_PILLAR[k]}`),
        ),
        pick
          ? h(
              "div",
              { class: "slot-pick" },
              h("span", {}, `${pick.label}: ${pick.value}`),
              h(
                "button",
                {
                  type: "button",
                  class: "link-btn",
                  "aria-label": `Remove the clue for "${spec.question}"`,
                  onclick: () => setSlot(k, null),
                },
                "Remove",
              ),
            )
          : h("p", { class: "muted small" }, spec.help),
        f && f.metric_id === (pick?.metric_id ?? null)
          ? h("p", { class: `slot-fb ${f.good ? "is-good" : "is-weak"}` }, f.feedback)
          : null,
      ),
    );
  }
  return step(
    3,
    "Collect evidence",
    { active, done, badge: `${filled}/3 clues` },
    h(
      "p",
      { class: "muted small" },
      `Open "Full context" under the map and click "Use as clue" on one measure for each question below.`,
    ),
    h(
      "button",
      {
        type: "button",
        class: `btn btn-sm ${active ? "btn-primary" : ""}`,
        onclick: () => {
          update({ place: c.place.place_id, tab: "context", site: null });
          openDetails();
          document.getElementById("details")?.scrollIntoView({ behavior: "smooth", block: "nearest" });
        },
      },
      `Show the clues for ${c.place.name}`,
    ),
    list,
  );
}

function liveLine(c: CaseFile): Node {
  const a = activeArea();
  if (!a) return h("p", { class: "muted small" }, "You haven't drawn a park yet.");
  if (a.busy) return h("p", { class: "muted small" }, "Checking your park…");
  const r = a.result;
  if (!r || (r.status !== "ok" && r.status !== "available"))
    return h("p", { class: "muted small" }, "Your park is drawn. Press Submit when you're ready.");
  const names = new Set(c.candidates.map((x) => x.site_id));
  const inside = (r.sites ?? [])
    .filter((s) => names.has(s.id) && (s.share_of_site_inside ?? 0) >= 0.5)
    .map((s) => s.name);
  const f = r.indicators?.fishing_hours_per_year;
  const fish = typeof f === "number" ? f : f?.value;
  const parts = [
    `Your park covers about ${km2(r.sea_km2 ?? 0)} of sea`,
    inside.length ? `and most of ${inside.join(" and ")}` : "and most of none of the candidate places",
  ];
  const fishText =
    typeof fish === "number" ? ` Boats with trackers fish about ${compact(fish)} hours a year inside it.` : "";
  return h("p", { class: "case-live", "aria-live": "polite" }, `${parts.join(" ")}.${fishText}`);
}

function drawBlock(c: CaseFile, active: boolean, done: boolean) {
  const filled = SLOT_KEYS.filter((k) => caseSlots.picks[k]).length;
  const area = activeArea();
  const canSubmit = !!area && !area.busy && !scoring;
  return step(
    4,
    "Draw your park and submit",
    { active, done, badge: area ? "Park drawn" : "Ready" },
    h(
      "p",
      { class: "muted small" },
      'Press "Draw area", click around your chosen site on the map, and double-click (or press Finish) to close it.',
    ),
    h(
      "div",
      { class: "case-actions" },
      h(
        "button",
        {
          type: "button",
          class: `btn btn-sm ${!area && active ? "btn-primary" : ""}`,
          onclick: () => document.getElementById("draw-btn")?.click(),
        },
        area ? "Draw again" : "Draw area",
      ),
      h(
        "button",
        {
          type: "button",
          class: "btn btn-primary",
          id: "case-submit",
          disabled: canSubmit ? null : "",
          onclick: () => void submit(c),
        },
        scoring ? "Checking…" : "Submit my park",
      ),
    ),
    liveLine(c),
    filled < 3
      ? h(
          "p",
          { class: "muted small" },
          `${filled} of 3 evidence slots filled. You can submit anyway, but you'll miss a star.`,
        )
      : null,
  );
}

async function submit(c: CaseFile) {
  const a = activeArea();
  if (!a) return;
  scoring = true;
  renderPanel();
  try {
    const slots = Object.fromEntries(SLOT_KEYS.map((k) => [k, caseSlots.picks[k]?.metric_id ?? null]));
    result = trData(await scoreCase(c.id, a.fc.features[0] ?? a.fc, slots));
    if (result.status !== "ok") toast(result.message ?? "Your park could not be checked.");
    else toast(result.solved ? "Case solved!" : `You earned ${result.star_count} of 3 stars`);
  } catch (e) {
    result = null;
    toast(`Your park could not be checked: ${(e as Error).message}`);
  } finally {
    scoring = false;
  }
  currentStep = 4;
  saveStep();
  renderPanel();
  document.getElementById("case-result")?.scrollIntoView({ block: "nearest" });
}

function resultBlock(c: CaseFile, r: CaseScore) {
  if (r.status !== "ok")
    return h(
      "section",
      { class: "case-result", id: "case-result" },
      errorBox(r.message ?? "Your park could not be checked."),
    );
  const numbers = r.numbers ?? c.numbers;
  const stars = r.stars ?? [];
  const toShort = (r.shortlist_site_ids ?? []).filter((id) => !view.short.includes(id));
  const room = MAX_SHORTLIST - view.short.length;
  const before = r.area?.place_pct_before;
  const after = r.area?.place_pct_after;
  return h(
    "section",
    { class: "case-result", id: "case-result", "aria-labelledby": "case-result-h" },
    h("h3", { id: "case-result-h" }, r.solved ? "Case solved: 3 of 3 stars" : `${r.star_count ?? 0} of 3 stars`),
    h(
      "ul",
      { class: "case-stars" },
      ...stars.map((s) =>
        h(
          "li",
          { class: s.ok ? "is-ok" : "is-miss" },
          h("span", { class: "star", "aria-hidden": "true" }, s.ok ? "★" : "☆"),
          h("div", {}, h("strong", {}, `${s.label}${s.ok ? "" : " (not yet)"}`), h("p", {}, s.text)),
        ),
      ),
    ),
    typeof before === "number" && typeof after === "number"
      ? h(
          "p",
          { class: "small" },
          `If your park were protected, ${r.area?.place_label ?? c.place.name} would go from about ${share(before)} to about ${share(after)} protected. The global goal is 30%.`,
        )
      : null,
    r.expert
      ? h(
          "div",
          { class: "case-expert" },
          h("h4", {}, r.expert.title),
          h("p", {}, fillNumbers(r.expert.explanation, numbers, true)),
          h(
            "button",
            {
              type: "button",
              class: "btn btn-sm",
              onclick: () =>
                void analyse(
                  {
                    type: "FeatureCollection",
                    features: [{ type: "Feature", properties: {}, geometry: r.expert!.geometry }],
                  },
                  "Expert's choice",
                ),
            },
            "Show it on the map",
          ),
        )
      : null,
    h(
      "div",
      { class: "case-actions" },
      toShort.length && room > 0
        ? h(
            "button",
            {
              type: "button",
              class: "btn btn-primary",
              onclick: () => {
                update({ short: [...view.short, ...toShort.slice(0, room)] });
                toast("Added to your 30×30 shortlist");
                renderPanel();
              },
            },
            `Add ${Math.min(room, toShort.length)} wildlife area${Math.min(room, toShort.length) === 1 ? "" : "s"} to my shortlist`,
          )
        : null,
      view.short.length
        ? h(
            "a",
            {
              href: "/plan",
              class: "btn btn-sm",
              onclick: (e: Event) => (e.preventDefault(), update({ page: "plan" })),
            },
            "See my shortlist",
          )
        : null,
      h(
        "button",
        {
          type: "button",
          class: "link-btn",
          onclick: () => {
            result = null;
            renderPanel();
          },
        },
        "Try again",
      ),
      h(
        "a",
        { href: "/play", class: "link-btn", onclick: (e: Event) => (e.preventDefault(), update({ page: "play" })) },
        "All cases",
      ),
    ),
    h(
      "p",
      { class: "muted small" },
      "Stars are worked out from global data on a grid of about 11 km squares, so treat the numbers as approximate.",
    ),
  );
}

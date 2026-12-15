// Research briefs (Researchers & AI agents page): case studies for shortlisted places, written
// offline by an agent through /mcp. Numbers come from the brief's own checked values (each with
// the MCP call that gives it); findings carry a verbatim quote and a link to the primary source.
// Text only through textContent (dom.h); {num:id} placeholders become the checked figure.
import { clear } from "../dom";
import { lang } from "../i18n";
import { type Brief, type BriefRow, getBrief, getBriefList } from "./api";
import { briefValue, fillNumbers } from "./format";
import { update, view } from "./state";
import { emptyBox, errorBox, h, loading } from "./ui";

/** Shown on /research in another language (PT-6): research records stay as written. */
export const WRITTEN_IN_ENGLISH =
  "Field Briefs, questions and findings are shown as they were written, in English: they are research records with verbatim quotes, so they are never machine-translated.";

const REVIEW_TEXT: Record<string, string> = {
  human_review_required: "Research lead · human review required",
  reviewed: "Reviewed",
};

const BRIEF_THUMBS = new Set(["dogger-bank", "seychelles", "sargasso-sea", "torres-strait"]);

function reviewPill(b: Pick<BriefRow, "review">) {
  const s = b.review.status;
  const text = s === "reviewed" && b.review.reviewed_on ? `Reviewed ${b.review.reviewed_on}` : (REVIEW_TEXT[s] ?? s);
  return h("span", { class: `pill ${s === "reviewed" ? "pill-available" : "pill-not-available-yet"}` }, text);
}

let section: HTMLElement;
let detail: HTMLElement;
let rows: BriefRow[] = [];

export function briefsSection(): HTMLElement {
  detail = h("div", { class: "brief-detail", id: "brief-detail" });
  const grid = h("div", { class: "brief-grid", id: "brief-grid" }, loading("Loading research briefs…"));
  section = h(
    "section",
    { class: "panel", "aria-labelledby": "briefs-h", id: "briefs" },
    h(
      "div",
      { class: "panel-head" },
      h("h2", { id: "briefs-h" }, "Featured Field Briefs"),
      h(
        "span",
        { class: "muted small" },
        "Case studies written with AI help. Every number is checked against our data; no person has reviewed them yet.",
      ),
    ),
    h(
      "p",
      { class: "muted" },
      "Global datasets cannot tell which place has local ministerial backing, a fishing dispute, or a conservation finance deal. Each brief combines our open ocean numbers with primary legal and policy sources.",
    ),
    grid,
    detail,
  );
  void load(grid);
  return section;
}

async function load(grid: HTMLElement) {
  try {
    rows = (await getBriefList()).briefs;
  } catch {
    clear(grid);
    grid.append(errorBox("The research briefs could not be loaded."));
    return;
  }
  clear(grid);
  if (!rows.length) {
    grid.append(emptyBox("No research briefs in this release."));
    return;
  }
  for (const b of rows)
    grid.append(
      h(
        "button",
        {
          type: "button",
          class: "brief-card",
          "data-brief": b.id,
          "aria-pressed": "false",
          onclick: () => void open(b.id),
        },
        BRIEF_THUMBS.has(b.id)
          ? h("img", {
              src: `/images/story-${b.id}.png`,
              alt: "",
              class: "brief-thumb",
              loading: "lazy",
              width: "320",
              height: "180",
            })
          : null,
        h("span", { class: "brief-case" }, b.case_type),
        h("span", { class: "brief-title" }, b.title),
        h("span", { class: "brief-q" }, b.question),
        h(
          "span",
          { class: "brief-meta" },
          reviewPill(b),
          h("span", { class: "muted small" }, `${b.number_count} checked numbers · ${b.source_count} sources`),
        ),
      ),
    );
  const wanted =
    (view.page === "research" && view.view?.startsWith("brief:") ? view.view.slice(6) : null) ||
    new URLSearchParams(location.search).get("brief");
  if (wanted && rows.some((r) => r.id === wanted)) {
    document.dispatchEvent(new CustomEvent("v2researchbrief"));
    void open(wanted, false);
    requestAnimationFrame(() => section.scrollIntoView({ block: "start" }));
  }
}

export function openBrief(id: string) {
  if (!section) return;
  document.dispatchEvent(new CustomEvent("v2researchbrief"));
  void open(id, true);
  requestAnimationFrame(() => section.scrollIntoView({ block: "start" }));
}

async function open(id: string, writeUrl = true) {
  for (const b of section.querySelectorAll<HTMLButtonElement>("[data-brief]"))
    b.setAttribute("aria-pressed", String(b.dataset.brief === id));
  if (writeUrl) update({ view: `brief:${id}` });
  clear(detail);
  detail.append(loading("Loading brief…"));
  let b: Brief;
  try {
    b = await getBrief(id);
  } catch {
    clear(detail);
    detail.append(errorBox("This brief could not be loaded."));
    return;
  }
  clear(detail);
  detail.append(render(b));
}

function render(b: Brief): HTMLElement {
  const src = new Map(b.sources.map((s) => [s.id, s]));
  const mapTarget = b.place.map ?? {};
  const onMap = () =>
    document.dispatchEvent(
      new CustomEvent("v2open", {
        detail: {
          place: mapTarget.place ?? b.place.place_ids[0] ?? null,
          lens: mapTarget.lens ?? "gaps",
          bbox: null,
          site: mapTarget.site,
        },
      }),
    );
  const numbers = h(
    "table",
    { class: "table brief-numbers" },
    h("caption", { class: "sr-only" }, "Key numbers, checked against our data"),
    h(
      "thead",
      {},
      h("tr", {}, h("th", { scope: "col" }, "What the data shows"), h("th", { scope: "col", class: "num" }, "Value")),
    ),
    h(
      "tbody",
      {},
      ...b.numbers.map((n) => h("tr", {}, h("td", {}, n.label), h("td", { class: "num" }, briefValue(n)))),
    ),
  );
  const checkLog = h(
    "details",
    { class: "more" },
    h("summary", {}, "How these numbers were checked"),
    h(
      "ul",
      { class: "brief-open" },
      ...b.numbers.map((n) =>
        h(
          "li",
          {},
          h("strong", {}, `${n.label}: `),
          h("code", { class: "brief-call" }, `${n.tool}(${JSON.stringify(n.args)}) → ${n.path}`),
        ),
      ),
    ),
  );
  const findings = h(
    "ol",
    { class: "brief-findings" },
    ...b.findings.map((f) =>
      h(
        "li",
        {},
        h("p", {}, fillNumbers(f.text, b.numbers)),
        ...[...new Set(f.evidence.map((ev) => ev.source))].map((sid) => {
          const s = src.get(sid);
          return h(
            "blockquote",
            { class: "brief-quote" },
            ...f.evidence.filter((ev) => ev.source === sid).map((ev) => h("span", {}, `“${ev.quote}”`)),
            s
              ? h(
                  "cite",
                  {},
                  "— ",
                  h("a", { href: s.url, target: "_blank", rel: "noopener noreferrer" }, s.title),
                  `, ${s.publisher}, ${s.date}`,
                )
              : null,
          );
        }),
      ),
    ),
  );
  return h(
    "article",
    { class: "brief", "aria-labelledby": `brief-${b.id}-h` },
    h(
      "div",
      { class: "panel-head" },
      h("h3", { id: `brief-${b.id}-h` }, b.title),
      h(
        "span",
        { class: "brief-meta" },
        reviewPill(b),
        h("button", { type: "button", class: "btn btn-sm btn-primary", onclick: onMap }, "Open on map →"),
      ),
    ),
    lang() !== "en" ? h("p", { class: "muted small", role: "note" }, WRITTEN_IN_ENGLISH) : null,
    h("p", { class: "brief-question" }, b.question),
    h("p", {}, fillNumbers(b.summary, b.numbers)),
    b.stale
      ? h(
          "p",
          { class: "brief-stale", role: "note" },
          `Numbers were checked against data release ${b.checked_release}; this server runs ${b.release ?? "another release"}. Re-check before citing.`,
        )
      : null,
    h("h4", {}, "Findings from primary sources"),
    findings,
    h("h4", {}, `Key figures (checked against data release ${b.checked_release})`),
    h("div", { class: "table-wrap" }, numbers),
    checkLog,
    h("h4", {}, "Open questions for local partners"),
    h("ul", { class: "brief-open" }, ...b.open_questions.map((q) => h("li", {}, q))),
    h(
      "div",
      { class: "row-actions", style: "justify-content:flex-start;" },
      h(
        "button",
        {
          type: "button",
          class: "btn btn-sm",
          onclick: () =>
            document.dispatchEvent(
              new CustomEvent("v2researchdesk", {
                detail: { place: mapTarget.place ?? b.place.place_ids[0] ?? "" },
              }),
            ),
        },
        "See all open questions on the Research Desk →",
      ),
    ),
    h(
      "p",
      { class: "muted small" },
      `Researched ${b.researched_on}. ${b.method} `,
      ...(b.attribution ?? []).map((a) => `${a} `),
    ),
  );
}

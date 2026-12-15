// Home (/ — Act 1) and the reserved /play placeholder (product-vision.md §2, §3).
// Answers within 5 seconds: What is this? Why should I care? What do I do here?
import * as api from "../api";
import { clear } from "../dom";
import { getBriefList, getSiteCounts, type BriefRow } from "./api";
import { share } from "./format";
import { PILLAR_DESCRIPTIONS, PILLAR_NAMES, svgIcon, type IconName } from "./pillars";
import { realityBand } from "./shortlist";
import { update, view } from "./state";
import { errorBox, h, loading } from "./ui";
import type { Page } from "./urlstate";

let root: HTMLElement;

function navTo(
  page: Page,
  patch: Partial<{ place: string | null; site: string | null; lens: string | null; view: string | null }> = {},
) {
  update({ page, ...patch });
  document.getElementById("main")?.focus({ preventScroll: true });
}

function goLink(href: string, label: string, cls: string, onclick: () => void) {
  return h(
    "a",
    {
      href,
      class: cls,
      onclick: (e: Event) => {
        const me = e as MouseEvent;
        if (me.ctrlKey || me.metaKey) return;
        e.preventDefault();
        onclick();
      },
    },
    label,
  );
}

export function renderHome(el: HTMLElement) {
  root = el;
  clear(root);

  const shortlistResume =
    view.short.length > 0
      ? h(
          "div",
          { class: "home-shortlist-bar" },
          h(
            "span",
            {},
            h("strong", {}, `${view.short.length} site${view.short.length === 1 ? "" : "s"} in your 30×30 shortlist. `),
            "See how much your picks move the needle toward 30%, or investigate them with local evidence.",
          ),
          h(
            "span",
            { class: "row-actions" },
            goLink("/plan", "Review shortlist on Plan 30×30 →", "btn btn-sm btn-primary", () => navTo("plan")),
            goLink("/research", "Research shortlist →", "btn btn-sm", () => navTo("research")),
          ),
        )
      : null;

  // The designated share and the gap count come from the API (same values and rounding as the
  // band below), so the hero sentence never drifts from the data. While they load the sentence
  // carries no number at all ("part of the ocean", "many key wildlife areas").
  const heroDesignated = h("span", { id: "hero-designated" }, "part");
  const heroGaps = h("span", { id: "hero-gaps" }, "many");
  void api
    .getIndicators(["world"])
    .then((r) => {
      const v = r.indicators.find((x) => x.indicator === "pct_protected")?.value;
      if (typeof v === "number") heroDesignated.textContent = share(v);
    })
    .catch(() => undefined);
  void getSiteCounts("world")
    .then((c) => {
      if (typeof c.gap_count === "number") heroGaps.textContent = c.gap_count.toLocaleString("en-GB");
    })
    .catch(() => undefined);

  const hero = h(
    "section",
    { class: "home-hero", "aria-labelledby": "home-h" },
    h(
      "div",
      { class: "home-hero-top" },
      h(
        "div",
        { class: "home-hero-copy" },
        h("span", { class: "eyebrow" }, "30×30 · Global Ocean Protection Tracker"),
        h(
          "h1",
          { id: "home-h" },
          "Nearly 200 countries promised to protect 30% of the ocean by 2030. How close are we?",
        ),
        h(
          "p",
          { class: "hero-text" },
          "Today, ",
          heroDesignated,
          " of the ocean is protected on paper. Far less is strongly protected. Explore ",
          heroGaps,
          " wildlife sites where protection is scarce.",
        ),
        h(
          "div",
          { class: "hero-actions" },
          goLink("/map", "Explore Map →", "btn btn-primary", () => navTo("map")),
          goLink("/plan", "Plan 30×30 →", "btn", () => navTo("plan")),
          goLink("/play", "Play Ocean Case Files →", "btn", () => navTo("play")),
        ),
      ),
      h(
        "div",
        { class: "home-hero-media" },
        h("img", {
          src: "/images/hero-ocean.png",
          alt: "Illustration of marine ecosystems from sunlit reefs to deep-sea mountains",
          class: "home-hero-img",
          width: "640",
          height: "400",
          fetchpriority: "high",
        }),
      ),
    ),
    shortlistResume,
    realityBand(),
  );

  // Section 2: 6-card subpage guide (3×2) + lightweight 3-lens strip
  const guideCard = (icon: IconName, title: string, desc: string, href: string, cta: string, page: Page) =>
    h(
      "article",
      { class: "card" },
      h("div", { class: "card-head-icon" }, h("span", { class: "card-icon" }, svgIcon(icon)), h("h3", {}, title)),
      h("p", { class: "muted small" }, desc),
      h(
        "div",
        { class: "card-actions" },
        goLink(href, cta, "btn btn-sm", () => navTo(page)),
      ),
    );

  const guideCards = h(
    "section",
    { class: "section-stack", "aria-labelledby": "home-guide-h" },
    h(
      "div",
      { class: "section-head" },
      h("h2", { id: "home-guide-h" }, "What you can do here"),
      h(
        "span",
        { class: "muted small" },
        "Every part of the ocean is shown across three lenses: what lives there, how people use it, and who can enforce the rules.",
      ),
    ),
    h(
      "div",
      { class: "grid-3", id: "home-guide-grid" },
      guideCard(
        "map",
        "Explore Map",
        "Inspect protected areas, recorded marine animals (from sharks and whales to coral-reef fish), fishing, shipping, mining claims, and governance — or draw and upload your own area to see what lives there.",
        "/map",
        "Open Explore Map →",
        "map",
      ),
      guideCard(
        "plan",
        "Plan 30×30",
        "Compare wildlife sites, ocean ecosystems, and deep-sea features by wildlife value, human pressure, and governance — and test how your shortlist moves the 30×30 needle.",
        "/plan",
        "Open Plan 30×30 →",
        "plan",
      ),
      guideCard(
        "play",
        "Play: Ocean Case Files",
        "Learn how marine protection works by solving four real-place cases on the live map — interview local voices, gather evidence, draw a park, and earn up to 3 stars.",
        "/play",
        "Play a case →",
        "play",
      ),
      guideCard(
        "research",
        "Research",
        "Global maps can't show local politics, treaties, or funding. Read Field Briefs and evidence from primary sources. They are research leads: numbers are checked against our data, but no person has reviewed them yet.",
        "/research",
        "Open Research →",
        "research",
      ),
      guideCard(
        "methods",
        "Methodology",
        "Plain-language explanations and diagrams showing how every figure is calculated — from overlapping parks and disputed waters to survey effort behind species lists — plus what the data can and cannot see.",
        "/methods",
        "Read Methodology →",
        "methods",
      ),
      guideCard(
        "data",
        "Data & API",
        "Check every dataset's source, licence, and quality checks, or connect your own AI agent (MCP), Python notebook, or GIS tool directly to our open public release.",
        "/data",
        "Open Data & API →",
        "data",
      ),
    ),
    h(
      "div",
      { class: "pillar-strip" },
      h(
        "div",
        { class: "pillar-item" },
        h("span", { class: "pillar-icon" }, svgIcon("wildlife")),
        h(
          "div",
          {},
          h("strong", {}, PILLAR_NAMES.wildlife),
          h("span", { class: "muted small" }, PILLAR_DESCRIPTIONS.wildlife),
        ),
      ),
      h(
        "div",
        { class: "pillar-item" },
        h("span", { class: "pillar-icon" }, svgIcon("human")),
        h(
          "div",
          {},
          h("strong", {}, PILLAR_NAMES.human),
          h("span", { class: "muted small" }, PILLAR_DESCRIPTIONS.human),
        ),
      ),
      h(
        "div",
        { class: "pillar-item" },
        h("span", { class: "pillar-icon" }, svgIcon("governance")),
        h(
          "div",
          {},
          h("strong", {}, PILLAR_NAMES.governance),
          h("span", { class: "muted small" }, PILLAR_DESCRIPTIONS.governance),
        ),
      ),
    ),
  );

  // Section 3: 4 concrete real-place story teasers (all with real Field Briefs)
  const storiesGrid = h("div", { class: "grid-2", id: "home-stories-grid" }, loading("Loading real-place stories…"));
  const stories = h(
    "section",
    { class: "section-stack", "aria-labelledby": "home-stories-h" },
    h(
      "div",
      { class: "section-head" },
      h("h2", { id: "home-stories-h" }, "Real places: why global maps aren't the whole story"),
      goLink("/research", "All Field Briefs & Evidence →", "link-btn", () => navTo("research")),
    ),
    storiesGrid,
  );

  root.append(h("div", { class: "page-inner" }, hero, guideCards, stories));
  void loadStories(storiesGrid);
}

const STORY_IMAGE: Record<string, { src: string; alt: string }> = {
  "dogger-bank": {
    src: "/images/story-dogger-bank.png",
    alt: "Illustration of the Dogger Bank sandbank habitat in the North Sea",
  },
  seychelles: {
    src: "/images/story-seychelles.png",
    alt: "Illustration of Seychelles coral atolls and granite islands",
  },
  "sargasso-sea": {
    src: "/images/story-sargasso-sea.png",
    alt: "Illustration of golden Sargassum seaweed mats and marine life in the open Atlantic",
  },
  "torres-strait": {
    src: "/images/story-torres-strait.png",
    alt: "Illustration of Torres Strait seagrass meadows, dugongs, and reef passages",
  },
};

const TEASER_BLURB: Record<string, string> = {
  "dogger-bank":
    "More than half of this North Sea sandbank sits inside designated MPAs, yet industrial vessels still log heavy fishing and rules split across four countries.",
  seychelles:
    "Seychelles reached over 30% on paper via a debt-for-nature swap and blue bond — raising a key local question on how strict zoning is enforced in practice.",
  "sargasso-sea":
    "A vast high-seas hotspot mostly beyond national waters. Now that the UN High Seas Treaty (BBNJ) is in force, countries can propose binding high-seas MPAs.",
  "torres-strait":
    "Australia and Papua New Guinea jointly protect dugongs and turtles through a 1985 treaty and community rules that traditional MPA maps barely see.",
};

async function loadStories(grid: HTMLElement) {
  let briefs: BriefRow[];
  try {
    briefs = (await getBriefList()).briefs;
  } catch {
    clear(grid);
    grid.append(errorBox("Real-place Field Briefs could not be loaded right now."));
    return;
  }
  clear(grid);
  for (const b of briefs.slice(0, 4)) {
    const mapTarget = b.map ?? {};
    const img = STORY_IMAGE[b.id];
    grid.append(
      h(
        "article",
        { class: "card story-card", "data-teaser": b.id },
        img
          ? h(
              "div",
              { class: "story-media" },
              h("img", {
                src: img.src,
                alt: img.alt,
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
          h("span", { class: "brief-case" }, b.case_type),
          h("h3", {}, b.title),
          h("p", { class: "muted small" }, TEASER_BLURB[b.id] ?? b.question),
          h(
            "div",
            { class: "card-actions" },
            goLink(`/research?brief=${encodeURIComponent(b.id)}`, "Read Field Brief →", "btn btn-sm btn-primary", () =>
              navTo("research", { view: `brief:${b.id}` }),
            ),
            goLink(
              `/map?place=${encodeURIComponent(mapTarget.place ?? b.place_ids[0] ?? "")}`,
              "Open on Map →",
              "btn btn-sm",
              () => {
                document.dispatchEvent(
                  new CustomEvent("v2open", {
                    detail: {
                      place: mapTarget.place ?? b.place_ids[0] ?? null,
                      lens: mapTarget.lens ?? "gaps",
                      bbox: null,
                      site: mapTarget.site,
                    },
                  }),
                );
              },
            ),
          ),
        ),
      ),
    );
  }
}

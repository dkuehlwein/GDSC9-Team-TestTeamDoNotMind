// /methods: indicator definitions, assumptions, and data limits, with links to the machine-readable
// /api/indicators/{id}/explain endpoints (WWF office hours 2026-11-26).
// Reached from the Data & Methods section bar (datanav.ts, also on /data), the methodsButton
// (ui.ts) in the /map place details, and v1's Data tab.
// Diagrams: methods-diagrams.ts.
// Partner theme 4 (2026-12-14): sections can be deep-linked (/methods#m-important, e.g. from
// v1's Analysis tab; the page opens there), and "How to cite" gives the Cite-as line that every
// export carries (cite.ts) with a Copy button. One Methodology button per view, no per-figure
// links (2026-12-14: repeating it on every card is noise).
import { share } from "./format";
import { getProgress } from "./api";
import { protectionLadder } from "./ladder";
import { progressNotes } from "./progress-chart";
import { getHealth, getIndicators } from "../api";
import { citeAs } from "../cite";
import { clear } from "../dom";
import {
  eezDiagram,
  gapDiagram,
  gridDiagram,
  mpatlasDiagram,
  protectedDiagram,
  wiringDiagram,
} from "./methods-diagrams";
import { dataSectionNav } from "./datanav";
import { copyText, noteRelease, releases } from "./state";
import { h } from "./ui";

let built = false;

const api = (path: string, label: string) =>
  h("a", { href: path, target: "_blank", rel: "noopener", class: "methods-code-link" }, label);

/** A section; a diagram among its parts goes in a right-hand column beside the text (stacked
 *  on narrow screens), so text and figure share the section width. */
function section(id: string, title: string, ...body: (Node | string | null)[]) {
  const isFig = (n: Node | string | null) => n instanceof HTMLElement && n.classList.contains("methods-fig");
  const figs = body.filter(isFig) as Node[];
  const text = h("div", { class: "methods-text" }, ...body.filter((n) => !isFig(n)));
  return h(
    "section",
    { class: "methods-section", id, "aria-labelledby": `${id}-h` },
    h("h2", { id: `${id}-h` }, title),
    figs.length ? h("div", { class: "methods-split" }, text, ...figs) : text,
  );
}

const p = (...c: (Node | string)[]) => h("p", {}, ...c);
const formula = (...c: (Node | string)[]) => h("p", { class: "methods-formula" }, ...c);
const apiLine = (label: string, path: string, code: string) =>
  h("p", { class: "methods-api" }, `${label}: `, api(path, code));
const li = (...c: (Node | string)[]) => h("li", {}, ...c);

function globalFigures() {
  const breakdown = h("div", { class: "methods-fig" });
  const history = h("div", {});
  void getIndicators(["world"])
    .then(({ indicators }) => {
      const strong = indicators.find((r) => r.indicator === "pct_highly_protected");
      const ladder = protectionLadder(strong, { where: "the ocean", compact: true, id: "reality-ladder" });
      if (typeof strong?.data_coverage === "number") {
        breakdown.append(
          p(
            `MPAtlas provides a protection level for ${share(strong.data_coverage)} of the area recorded in either database.`,
          ),
        );
      }
      if (ladder) breakdown.append(ladder);
    })
    .catch(() => {
      breakdown.textContent = "Could not load the protection breakdown.";
    });
  void getProgress("world")
    .then((data) => {
      const paper = data.series.find((s) => s.group === "protected");
      if (paper?.today && paper.points.length) history.append(progressNotes(data, paper, false));
    })
    .catch(() => {
      history.textContent = "Could not load historical figures.";
    });
  return section(
    "m-global",
    "How to read the global figures",
    p(
      "Under the Kunming–Montreal agreement, countries aim to conserve at least 30% of the ocean by 2030. The first two figures both use the whole ocean as their starting point.",
    ),
    p(
      h("strong", {}, "Protected on paper. "),
      "We count marine protected areas and other conserved areas recorded in the World Database on Protected Areas (WDPA). Overlaps count once. For the high seas we use only international waters.",
    ),
    p(
      h("strong", {}, "Confirmed strong protection. "),
      "MPAtlas assesses how restrictive the rules are. We count only areas rated fully or highly protected. The figure is provisional because some areas lack an assessment or have conflicting records. The two sources cover different places, so strong protection can exceed protection on paper.",
    ),
    p(
      "A wildlife site counts as a gap when less than 0.1% of its area is protected on paper. Local protections may still exist. The shortlist estimates how much additional area would count on paper.",
    ),
    breakdown,
    p(
      "We reconstruct earlier years from parks listed today. The projection extends the average annual gain over the last five complete years to 2030. It shows what would happen if that pace continued.",
    ),
    history,
  );
}

export function renderMethods(el: HTMLElement) {
  if (built) return;
  built = true;
  clear(el);
  const toc: [string, string][] = [
    ["m-global", "How to read the global figures"],
    ["m-wiring", "Where the numbers come from"],
    ["m-area", "Country waters (EEZ)"],
    ["m-protected", "Protected area"],
    ["m-strict", "Strictly protected (MPAtlas)"],
    ["m-important", "Important areas & gaps"],
    ["m-species", "Marine wildlife"],
    ["m-fishing", "Fishing pressure"],
    ["m-drawn", "Drawn & uploaded areas"],
    ["m-missing", "Missing data & limits"],
    ["m-cite", "How to cite"],
  ];
  const inner = h("div", { class: "page-inner methods" });
  el.append(inner);
  inner.append(
    h(
      "header",
      { class: "hero" },
      h("span", { class: "eyebrow" }, "Data & Methods"),
      h("h1", { id: "methods-h" }, "Methodology"),
      h(
        "p",
        { class: "hero-text" },
        "The map, assistant, and API all read from the same precomputed data release. Every indicator is calculated directly from the published datasets. Below are the definitions, spatial rules, and known limits.",
      ),
    ),
    dataSectionNav("methods"),
    h(
      "nav",
      { class: "methods-toc", "aria-label": "On this page" },
      h("ul", {}, ...toc.map(([id, t]) => li(h("a", { href: `#${id}` }, t)))),
    ),
    globalFigures(),
    section(
      "m-wiring",
      "Where the numbers come from",
      p(
        "Public datasets are cleaned and combined offline into one versioned data release. One server reads that release and answers everything: the panels under the map, the assistant, MCP agents and your own tools all ask the same API, so they show the same figure for the same area.",
      ),
      p(
        h("strong", {}, "Which area a figure covers. "),
        "Pick a place (a country, its waters, a named sea) and every figure is for that place. Pick a single site on the map (a marine park, an important wildlife area, a seamount) and the site's own figures come first, under “Selected site”. Figures that only exist per place, such as governance or the list of unprotected areas nearby, follow under “Surrounding region” with the region's name. When a site has no figure of its own, it says “Not measured” rather than borrowing the region's number.",
      ),
      wiringDiagram(),
      apiLine("Release in use", "/api/datasets", "/api/datasets"),
    ),
    section(
      "m-area",
      "Country waters (EEZ)",
      p(
        "Country denominators use Exclusive Economic Zones (EEZs) from Marine Regions: waters extending up to 200 nautical miles from the coast. Each EEZ is clipped along IHO sea boundaries and measured geodesically in km² rather than projected map area.",
      ),
      eezDiagram(),
      h(
        "ul",
        {},
        li(
          h("strong", {}, "Overseas territories"),
          " are included under their sovereign state by default (for example, French Polynesia under France). Use the territories toggle to view metropolitan waters only.",
        ),
        li(
          h("strong", {}, "Joint regimes"),
          " (waters co-managed by two states) are counted in full for each participating country.",
        ),
        li(
          h("strong", {}, "Disputed waters"),
          " (overlapping claims such as the Falkland / Malvinas Islands or the Kuril Islands) are excluded from country totals by default and listed below the summary figures. You can include them via the toggle in the classic view. Where a territory's entire marine area is disputed (Taiwan, Ukraine, Western Sahara), it is retained with an explicit note.",
        ),
        li(
          h("strong", {}, "High seas"),
          " (areas beyond national jurisdiction) are never attributed to a country. Global totals count each marine area once.",
        ),
      ),
    ),
    section(
      "m-protected",
      "Protected area",
      formula(h("strong", {}, "% protected"), " = area inside any designated MPA or OECM (WDPA) ÷ total marine area"),
      p(
        "Overlapping MPAs and OECMs are dissolved before measuring, so each square kilometre of ocean is counted once.",
      ),
      protectedDiagram(),
      h(
        "ul",
        {},
        li(
          "MPAs and OECMs are reported separately beneath the headline figure; overlaps are deduplicated in the combined total.",
        ),
        li(
          "Proposed sites are excluded by default (toggleable in the classic view). Terrestrial portions of coastal sites are clipped out.",
        ),
        li(
          "WDPA sites recorded only as point coordinates are buffered into circles matching their reported marine area.",
        ),
      ),
      apiLine("Definition (JSON)", "/api/indicators/pct_protected/explain", "pct_protected"),
    ),
    section(
      "m-strict",
      "Strictly protected (MPAtlas)",
      p(
        "MPAtlas classifies MPA zones using The MPA Guide framework. Zones are grouped into three tiers: fully or highly protected, less protected (lightly, minimally, or incompatible with conservation), and not assessed (mapped in MPAtlas without a protection level).",
      ),
      formula(
        h("strong", {}, "% strictly protected"),
        " = area in fully or highly protected zones ÷ the place’s whole sea area",
      ),
      p(
        "MPAtlas rates protected areas, not open water, so there is one denominator: the whole sea area, as for % protected. Each location counts once at its best level: fully or highly protected, then unresolved, less protected, no level yet, and no MPAtlas record. We also report how much of the protection recorded in WDPA or MPAtlas has a known level (data coverage). A place whose protection has no known level at all is “not assessed”, never 0%. A place with no protection recorded in either source shows 0%: there is no record, which is not proof that no protection exists.",
      ),
      p(
        "Unresolved: a few MPAtlas zones share one identical shape but carry different levels, for example a no-take zone drawn with the boundary of its whole national park (the Schleswig-Holstein Wadden Sea in Germany, Bahía de Loreto in Mexico). The source cannot say which part is strictly protected, so that area is never counted as strictly protected and is shown apart with its size. MPAtlas and WDPA are measured independently: MPAtlas also records some strict zones the WDPA does not contain yet (for example the Azores network of Portugal), so a place can be more strictly protected than designated. World figures are provisional while these shape checks continue.",
      ),
      mpatlasDiagram(),
      apiLine("Definition (JSON)", "/api/indicators/pct_highly_protected/explain", "pct_highly_protected"),
    ),
    section(
      "m-important",
      "Important areas & gaps",
      p(
        "Important areas combine four expert-delineated layers: EBSAs (CBD), IMMAs (marine mammals), marine KBAs, and ISRAs (sharks and rays). Sites spanning multiple EEZs are apportioned to each by area; high-seas portions are not assigned to any country.",
      ),
      p(
        "A protection gap is an important area with effectively no overlapping MPA or OECM — less than 0.1% overlap, allowing a small tolerance for boundary slivers. Overlapping important areas are dissolved so each area is counted once.",
      ),
      gapDiagram(),
      apiLine("Definition (JSON)", "/api/indicators/pct_important_protected/explain", "pct_important_protected"),
    ),
    section(
      "m-species",
      "Marine wildlife",
      p("Wildlife records come from two separate sources:"),
      h(
        "ul",
        {},
        li(
          h("strong", {}, "Known for (IMMAs & ISRAs): "),
          "species explicitly cited by expert panels when designating an Important Marine Mammal Area (IMMA) or Important Shark and Ray Area (ISRA). Common names come from WoRMS (CC BY 4.0). ISRA species lists follow challenge-only licensing and are excluded from Ocean Case Files.",
        ),
        li(
          h("strong", {}, "Recorded here (OBIS + GBIF): "),
          "marine animal observations from surveys, fisheries research, museums, citizen science, and tagging, from the OBIS speciesgrids 20261014 snapshot (OBIS Oct 2023, GBIF May 2024, IUCN Red List 2023-1). Each record is placed on our 0.1° sea grid (about 11 km), and a place or important wildlife area (EBSA, IMMA, KBA, ISRA) counts every species recorded in a grid square it touches, so small sites are never missed but can include animals seen just outside them. Countries leave out disputed waters, like the protection figures. Where counts are available for protected areas, seamounts and vents, the same grid applies. A vent uses the cell containing its location. Custom drawn or uploaded polygons query the OBIS v3 checklist API live through our server cache and are labelled “Live from OBIS”.",
        ),
        li(
          h("strong", {}, "Survey effort & sampling bias: "),
          "observation records cluster heavily near coasts and well-funded research regions. A low species count usually reflects limited sampling rather than an absence of wildlife. Every count carries a survey-effort label (combining record volume and share of sea cells sampled), and species counts are never used in the ",
          h("a", { href: "/plan", "data-page": "plan" }, "Plan 30×30"),
          " ranking.",
        ),
        li(
          h("strong", {}, "Interpretation limits: "),
          "a recorded observation indicates at least one documented sighting, not continuous presence, and unlisted species are not necessarily absent. Single-record sightings from before 1950 are omitted from headline cards (retained in the full list). Red List categories (Critically Endangered, Endangered, Vulnerable) are global assessments from the IUCN Red List 2023-1 snapshot; individual species assessments may be older, so each card links directly to the IUCN Red List and OBIS.",
        ),
      ),
      apiLine("API endpoint", "/api/v2/species?place_id=iho:north-sea", "/api/v2/species"),
    ),
    section(
      "m-fishing",
      "Fishing pressure",
      p(
        "Fishing pressure measures Global Fishing Watch apparent fishing effort: annual fishing hours per km², averaged across 2020–2024 from vessel AIS broadcasts. It serves as an activity and risk indicator, not proof of ecological harm or illegal fishing.",
      ),
      p(
        "Most small-scale vessels do not broadcast AIS, and satellite reception has improved over time, so low values may reflect unmonitored effort rather than an absence of fishing.",
      ),
      apiLine("Definition (JSON)", "/api/indicators/pressure_level/explain", "pressure_level"),
    ),
    section(
      "m-drawn",
      "Drawn & uploaded areas",
      p(
        "Custom polygons (drawn on the map or uploaded as GeoJSON) are aggregated on a 0.1° marine grid (~11 km at the equator), so results are marked approximate. Any portion falling on land is excluded and its share is reported separately.",
      ),
      gridDiagram(),
    ),
    section(
      "m-missing",
      "Missing data & limits",
      h(
        "ul",
        {},
        li(
          "“Not measured” means the source has no value here. “No data” means the measure is unavailable. Neither means zero.",
        ),
        li("Lack of formal protection or assessment data does not imply low ecological value."),
        li(
          "All figures are indicative and derived from the current GDSC data release; they are not official government statistics or site-level conservation recommendations.",
        ),
        li(
          "Dataset licences, versions, and automated quality checks are published on ",
          h("a", { href: "/data" }, "Sources & Licences"),
          " and in ",
          api("/api/quality", "the quality reports"),
          ".",
        ),
      ),
    ),
    citeSection(),
  );
}

/** "How to cite": the same Cite-as line as the CSV/JSON exports, for the release in use, with a
 *  Copy button. The release comes from any API answer seen so far, else /health. */
function citeSection() {
  const text = h("p", { class: "methods-formula methods-cite", id: "cite-text" });
  const sync = () => (text.textContent = citeAs(releases.release, location.origin));
  sync();
  document.addEventListener("v2release", sync);
  if (!releases.release) void getHealth().then((r) => r && noteRelease(r));
  return section(
    "m-cite",
    "How to cite",
    p(
      "Every CSV, JSON and GeoJSON export carries this line with the data release it came from, so a figure in a report can be traced back and checked. Please also cite the original datasets, listed with their licences on ",
      h("a", { href: "/data" }, "Sources & Licences"),
      ".",
    ),
    text,
    h(
      "p",
      {},
      h(
        "button",
        {
          type: "button",
          class: "btn btn-sm",
          id: "cite-copy",
          onclick: () => void copyText(text.textContent ?? "", "Citation copied"),
        },
        "Copy citation",
      ),
    ),
  );
}

/** Scroll to the section a deep link names (/methods#m-strict) and move focus to its heading,
 *  so keyboard and screen-reader users land there too. No hash: the top of the page. */
export function revealMethodsSection(hash: string) {
  const id = hash.replace(/^#/, "");
  const target = id ? document.getElementById(id) : null;
  if (!target || !target.classList.contains("methods-section")) return;
  requestAnimationFrame(() => {
    target.scrollIntoView({ block: "start" });
    const heading = target.querySelector<HTMLElement>("h2");
    if (heading) {
      heading.tabIndex = -1;
      heading.focus({ preventScroll: true });
    }
  });
}

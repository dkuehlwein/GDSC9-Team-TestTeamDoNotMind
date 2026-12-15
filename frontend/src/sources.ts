// Data tab: data sources list, backend help text and the glossary.
import { byId, clear, h } from "./dom";
import { arrivalText, count, date } from "./format";
import { CATEGORY_LABELS, shortName } from "./layers";
import type { Dataset } from "./types";
import { available, catOf, importantAreasText, state, upcomingDatasets, type Cat } from "./state";
import { caveatLabel } from "./stats";
import { uploadLimitMb } from "./upload";
import { writeUrl } from "./url";

// ---------------------------------------------------------------- data sources

function qualitySummary(d: Dataset): string {
  const q = d.quality;
  if (!q) return "Not yet checked";
  let { checked, fixed = 0, flagged = 0, quarantined = 0 } = q;
  if (q.categories) {
    fixed = flagged = quarantined = 0;
    for (const c of Object.values(q.categories)) {
      fixed += c.fixed ?? 0;
      flagged += c.flagged ?? 0;
      quarantined += c.quarantined ?? 0;
    }
  }
  return `${checked !== undefined ? `${count(checked)} records checked: ` : ""}${count(fixed)} fixed, ${count(flagged)} flagged, ${count(quarantined)} set aside`;
}

/** A folded source row. The body (licence, citation, caveats) is built when the row first opens:
 *  folded text sits in the DOM before the map controls, so a text locator such as "Link" took
 *  the EEZ licence ("please link ...") as its first match instead of the map's Link button. */
function sourceRow(key: string, title: HTMLElement, meta: string, body: () => (HTMLElement | null)[]) {
  const box = h("div", { class: "source-body" });
  const det = h(
    "details",
    { id: `source-${key}` },
    h("summary", {}, title, h("span", { class: "source-meta" }, meta)),
    box,
  );
  const fill = () => {
    if (!box.childElementCount) box.append(...body().filter((el): el is HTMLElement => el !== null));
  };
  if (state.openSources.has(key)) {
    det.setAttribute("open", "");
    fill();
  }
  det.addEventListener("toggle", () => {
    if ((det as HTMLDetailsElement).open) {
      fill();
      state.openSources.add(key);
    } else state.openSources.delete(key);
    writeUrl();
  });
  return h("li", { class: "source", "data-dataset": key }, det);
}

export function renderSources(release: string | undefined) {
  const box = byId("sources-list");
  clear(box);
  if (release)
    byId("release-line").textContent = `Data release ${release}. Expand a row for licence, quality and caveats.`;
  const avail = state.datasets.filter(available);
  const upcoming = upcomingDatasets();
  const list = h("ul", { class: "sources", "aria-label": "Available datasets" });
  for (const d of avail) {
    const facts = () =>
      h(
        "dl",
        { class: "facts compact" },
        h("dt", {}, "Version"),
        h("dd", {}, d.version ?? "—"),
        h("dt", {}, "Release date"),
        h("dd", {}, date(d.release_date)),
        h("dt", {}, "Licence"),
        h("dd", {}, d.licence ?? "—"),
        ...(d.citation ? [h("dt", {}, "Cite as"), h("dd", {}, d.citation)] : []),
        h("dt", {}, "Records"),
        h("dd", {}, `${count(d.raw_count)} in source, ${count(d.kept_count)} kept`),
        h("dt", {}, "Data quality"),
        h("dd", {}, qualitySummary(d)),
        h("dt", {}, "Category"),
        h("dd", {}, CATEGORY_LABELS[catOf(d) as Cat] ?? "Other"),
      );
    const caveats = () =>
      d.caveats?.length
        ? h(
            "div",
            {},
            h("strong", { class: "facts" }, `Caveats (${d.caveats.length})`),
            h("ul", { class: "caveat-list" }, ...d.caveats.map((c) => h("li", { "data-caveat": c }, caveatLabel(c)))),
          )
        : null;
    const meta = [d.version, d.kept_count != null ? `${count(d.kept_count)} records` : null]
      .filter(Boolean)
      .join(" · ");
    list.append(
      sourceRow(d.dataset_id, h("h3", {}, shortName(d), h("span", { class: "full" }, `: ${d.title}`)), meta, () => [
        d.description ? h("p", { class: "source-desc" }, d.description) : null,
        facts(),
        caveats(),
        d.source_url && /^https?:\/\//.test(d.source_url)
          ? h("a", { href: d.source_url, target: "_blank", rel: "noopener noreferrer" }, "Source website")
          : null,
      ]),
    );
  }
  list.append(
    sourceRow(
      "boundaries",
      h("h3", {}, "Boundaries", h("span", { class: "full" }, ": EEZ, IHO seas, land")),
      "v5",
      () => [
        h(
          "p",
          {},
          "EEZ and IHO sea boundaries: Marine Regions Intersect_EEZ_IHO v5 (CC BY 4.0). Land: Natural Earth (public domain).",
        ),
      ],
    ),
  );
  box.append(list);
  // Until /api/help answers, define important areas from the datasets themselves.
  const defEl = document.getElementById("important-def");
  const imp = importantAreasText();
  if (defEl && !defEl.textContent && imp) defEl.textContent = `Important areas are ${imp}.`;
  if (upcoming.length) {
    box.append(
      h("h3", { class: "sub" }, "Upcoming datasets"),
      h(
        "ul",
        { class: "upcoming", "aria-label": "Upcoming datasets" },
        ...upcoming.map((d) => h("li", {}, h("strong", {}, shortName(d)), ` ${d.title}: ${upcomingWhen(d)}`)),
      ),
    );
  }
}

/** "available 5 Dec 2026", or "was due 28 Nov 2026, not in this data release yet". */
function upcomingWhen(d: Dataset): string {
  const when = arrivalText(d.release_date);
  return when.startsWith("was due") ? `${when}, not in this data release yet` : `available ${when}`;
}

/** Put the backend help (upload limit, important-area definition) into the UI once loaded. */
export function applyHelp() {
  const help = byId("upload-help");
  help.textContent = `Add your own regions to the map. GeoJSON only (.geojson or .json FeatureCollection, up to ${uploadLimitMb()} MB). No other file formats are accepted.`;
  const fromDatasets = importantAreasText();
  const defn =
    state.help?.definitions?.important_areas ?? (fromDatasets ? `Important areas are ${fromDatasets}.` : null);
  const defEl = document.getElementById("important-def");
  if (defEl && defn) defEl.textContent = defn;
  renderGlossary();
}

/** The glossary in the Data tab. Text comes from GET /api/help `glossary`
 *  (ocean_core/glossary.py), the same words as /llms.txt and MCP get_glossary. */
function renderGlossary() {
  const card = byId("glossary");
  const entries = state.help?.glossary ?? [];
  card.hidden = !entries.length;
  const dl = byId("glossary-list");
  clear(dl);
  for (const g of entries) {
    dl.append(h("div", { class: "glossary-entry", "data-term": g.id }, h("dt", {}, g.term), h("dd", {}, g.text)));
  }
}

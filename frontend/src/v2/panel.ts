// The shapes of the /map detail panel (#details), built in one place so every tab looks the same
// (docs/wiki/visual-identity.md "Detail panel"): section, folded section, stat card, metric row,
// site card, a list that shows the first 6 then "Show all N", and the footer notes.
// Styles: details.css (tokens only).
import { clear } from "../dom";
import { tr } from "../i18n";
import { errorBox, h } from "./ui";

type Child = Node | string | null | undefined | false;

/** A panel section: one heading style, an optional one-line muted note, an optional aside
 *  (e.g. the Methodology button) on the right of the heading. */
export function section(
  title: string,
  opts: {
    note?: string | null;
    aside?: Node | null;
    id?: string;
    headingId?: string;
    cls?: string;
    attrs?: Record<string, string>;
  } = {},
  ...children: Child[]
): HTMLElement {
  return h(
    "section",
    { class: `psec${opts.cls ? ` ${opts.cls}` : ""}`, id: opts.id, "aria-labelledby": opts.headingId, ...opts.attrs },
    sectionHead(title, opts.aside, opts.headingId),
    opts.note ? h("p", { class: "psec-note" }, opts.note) : null,
    ...children,
  );
}

function sectionHead(title: string, aside?: Node | null, headingId?: string) {
  return h("div", { class: "psec-head" }, h("h3", { class: "psec-title", id: headingId }, title), aside ?? null);
}

/** A folded section (<details>): the whole place under a selected site, "<place> as a whole". */
export function foldSection(
  title: string,
  opts: { note?: string | null; open?: boolean; attrs?: Record<string, string> } = {},
  ...children: Child[]
): HTMLElement {
  return h(
    "details",
    { class: "psec psec-fold", open: opts.open ?? false, ...opts.attrs },
    h("summary", { class: "psec-head" }, h("h3", { class: "psec-title" }, title)),
    opts.note ? h("p", { class: "psec-note" }, opts.note) : null,
    ...children,
  );
}

export type StatCardOpts = {
  title: string;
  /** One line. A missing value is its status in words ("Not measured"), never 0. */
  value: string;
  missing?: boolean;
  /** A level word ("High") shown as a pill beside the number, never inside it. */
  level?: string | null;
  levelTone?: "bad" | "warn" | "good" | null;
  /** Status pill, bar or other small row under the value. */
  extra?: Child[];
  /** At most two lines; the full text is also the card's title. */
  sub?: string | null;
  /** Longer explanation (tooltip). */
  help?: string | null;
  attrs?: Record<string, string>;
  /** A card that opens something is a button. */
  onClick?: () => void;
  id?: string;
  cls?: string;
};

/** A key-figure card (.stat): title on one line, value on one line, sub-line of at most two. */
export function statCard(o: StatCardOpts): HTMLElement {
  const tip =
    [o.help, o.sub]
      .filter(Boolean)
      .map((t) => tr(t as string))
      .join("\n\n") || undefined;
  const kids: Child[] = [
    h("div", { class: "stat-title", title: o.title }, o.title),
    h(
      "div",
      { class: "stat-value-row" },
      h("span", { class: `stat-value${o.missing ? " is-missing" : ""}` }, o.value),
      o.level ? h("span", { class: `pill stat-level${o.levelTone ? ` pill-${o.levelTone}` : ""}` }, o.level) : null,
    ),
    ...(o.extra ?? []),
    o.sub ? h("div", { class: "stat-sub" }, o.sub) : null,
  ];
  if (o.onClick)
    return h(
      "button",
      {
        type: "button",
        class: `stat stat-link${o.cls ? ` ${o.cls}` : ""}`,
        id: o.id,
        title: tip,
        onclick: o.onClick,
        ...o.attrs,
      },
      ...kids,
    );
  return h("div", { class: `stat${o.cls ? ` ${o.cls}` : ""}`, id: o.id, title: tip, ...o.attrs }, ...kids);
}

/** One grid of key-figure cards. */
export const statGrid = (...cards: Child[]) => h("div", { class: "stat-grid" }, ...cards);

export type MetricRowOpts = {
  label: string;
  value: Child;
  missing?: boolean;
  /** Bar under the label/value line. */
  bar?: Child;
  /** The one muted line: unit when long, source, year, rank. */
  sub?: string | null;
  help?: string | null;
  attrs?: Record<string, string>;
  /** Extra rows inside the metric (per-country values, a clue button). */
  extra?: Child[];
};

/** A measure: label left, value right (never wraps), optional bar, one muted line. */
export function metricRow(o: MetricRowOpts): HTMLLIElement {
  return h(
    "li",
    { class: "metric", title: o.help ?? undefined, ...o.attrs },
    h(
      "div",
      { class: "metric-top" },
      h("span", { class: "metric-label" }, o.label),
      h("span", { class: `metric-value${o.missing ? " is-missing" : ""}` }, o.value),
    ),
    o.bar ?? null,
    o.sub ? h("div", { class: "metric-sub" }, o.sub) : null,
    ...(o.extra ?? []),
  );
}

export type SiteCardOpts = {
  name: string;
  /** "type · size" and other short facts. */
  meta: string;
  pills: Child[];
  /** .btn-sm buttons, always in the same place (Show on map first, then + Shortlist). */
  actions: Child[];
  attrs?: Record<string, string>;
};

/** One card for gaps, seamounts, vents and sites in view. */
export function siteCard(o: SiteCardOpts): HTMLLIElement {
  const actions = o.actions.filter(Boolean);
  return h(
    "li",
    { class: "site", ...o.attrs },
    h("div", { class: "site-name" }, o.name),
    h("div", { class: "site-meta" }, o.meta),
    h("div", { class: "site-status" }, ...o.pills),
    actions.length ? h("div", { class: "site-actions" }, ...actions) : null,
  );
}

/** "Show on map" as a small button (visual-identity.md: actions are buttons). */
export const showOnMapButton = (onclick: () => void) =>
  h("button", { type: "button", class: "btn btn-sm", onclick }, "Show on map");

export const LIST_FIRST = 6;

/** A list of site cards: the first 6, then a "Show all N" button. `more` loads the rest on demand
 *  (lazy, so a place with 421 seamounts does not build 421 cards up front); without it, `items`
 *  already holds every card. */
export function cardList(items: HTMLElement[], total: number, more?: () => Promise<HTMLElement[]>): HTMLElement {
  const ul = h("ul", { class: "site-list" }, ...items.slice(0, LIST_FIRST));
  const wrap = h("div", { class: "site-list-wrap" }, ul);
  if (total <= LIST_FIRST) return wrap;
  const btn = h(
    "button",
    { type: "button", class: "btn btn-sm site-list-more" },
    `Show all ${total.toLocaleString("en-GB")}`,
  ) as HTMLButtonElement;
  btn.addEventListener("click", () => {
    btn.disabled = true;
    btn.textContent = "Loading…";
    const done = (all: HTMLElement[]) => {
      ul.replaceChildren(...all);
      btn.remove();
      if (all.length < total)
        wrap.append(
          h(
            "p",
            { class: "psec-note" },
            `Showing the first ${all.length.toLocaleString("en-GB")} of ${total.toLocaleString("en-GB")}; the API and CSV have them all.`,
          ),
        );
    };
    if (!more) return done(items);
    more().then(done, (e: Error) => {
      btn.remove();
      wrap.append(errorBox(`Could not load the rest: ${e.message}`));
    });
  });
  wrap.append(btn);
  return wrap;
}

/** The scope notes in the one footer block (#details-foot): overseas and disputed waters,
 *  countries touched, how measures are shown. The disclaimer after them is static. */
export function setFootNotes(notes: (string | HTMLElement)[]) {
  const slot = document.getElementById("details-notes");
  if (!slot) return;
  clear(slot);
  for (const n of notes) slot.append(typeof n === "string" ? h("p", {}, n) : n);
  slot.hidden = !notes.length;
}

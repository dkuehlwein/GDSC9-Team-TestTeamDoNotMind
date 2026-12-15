// One section bar for the Data & Methods area (/data, /methods, /data#api): the same three
// pill links on both pages, the current one filled, so Methodology reads as a sibling of
// Sources & Licences and API, MCP & GIS instead of a separate button above them.
// Links, not tabs: Methodology is its own page, and ctrl/middle-click opens any of them in a tab.
import { svgIcon } from "./pillars";
import { update, view, writeUrl } from "./state";
import { h } from "./ui";

export type DataSection = "sources" | "methods" | "api";

const SECTIONS: { id: DataSection; label: string; href: string; hint: string }[] = [
  { id: "sources", label: "Sources & Licences", href: "/data", hint: "Every dataset, its licence and quality checks" },
  { id: "methods", label: "Methodology", href: "/methods", hint: "How every figure is calculated" },
  { id: "api", label: "API, MCP & GIS", href: "/data#api", hint: "Connect an AI agent, script or GIS" },
];

/** The section bar. `onSamePage` switches /data's own tabs for a click that stays on /data. */
export function dataSectionNav(active: DataSection, onSamePage?: (s: DataSection) => void) {
  return h(
    "nav",
    { class: "subtabs data-sections", "aria-label": "Data & Methods sections" },
    ...SECTIONS.map((s) =>
      h(
        "a",
        {
          href: s.href,
          class: "subtab",
          id: `dtab-${s.id}`,
          "data-dtab": s.id,
          title: s.hint,
          "aria-current": s.id === active ? "page" : null,
          onclick: (e: Event) => {
            const me = e as MouseEvent;
            if (me.ctrlKey || me.metaKey || me.shiftKey || me.button === 1) return;
            e.preventDefault();
            const hash = s.id === "api" ? "#api" : "";
            if (s.id === "methods") update({ page: "methods" }, { hash: "" });
            else if (view.page === "data") {
              writeUrl(false, hash);
              onSamePage?.(s.id);
            } else update({ page: "data" }, { hash });
          },
        },
        s.id === "methods" ? svgIcon("methods", "ui-icon ui-icon-sm") : null,
        s.label,
      ),
    ),
  );
}

/** Mark the current section (the /data bar switches between Sources and API in place). */
export function markDataSection(bar: Element, active: DataSection) {
  for (const a of bar.querySelectorAll<HTMLAnchorElement>("[data-dtab]")) {
    if (a.dataset.dtab === active) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  }
}

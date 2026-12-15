// One self-made inline SVG set, keyed by indicator id (and a few shared UI concepts).
// No new dependency. Icons are decorative (aria-hidden) and use currentColor so dark mode works.
// Sizes default to 18px; callers may override. The text label always stays beside the icon.

// Each entry is the inner markup of a 24x24 viewBox (stroke-based, currentColor).
const PATHS: Record<string, string> = {
  // % protected — a shield (designated protection)
  pct_protected: '<path d="M12 3l7 3v5c0 4.5-3 7.5-7 9-4-1.5-7-4.5-7-9V6l7-3z"/>',
  // % highly/fully protected — a shield with a check (strong protection)
  pct_highly_protected: '<path d="M12 3l7 3v5c0 4.5-3 7.5-7 9-4-1.5-7-4.5-7-9V6l7-3z"/><path d="M9 11.5l2 2 4-4"/>',
  // % of important areas protected — a star (important area)
  pct_important_protected:
    '<path d="M12 4l2.3 4.7 5.2.8-3.75 3.65.9 5.15L12 15.9l-4.65 2.45.9-5.15L4.5 9.5l5.2-.8L12 4z"/>',
  // pressure — a fishing hook / line pressure
  pressure_level: '<path d="M14 4v8a4 4 0 1 1-4-4"/><circle cx="14" cy="4" r="1.3"/>',
  // gap — a broken ring / target with a gap (no overlapping protection)
  gap: '<path d="M12 4a8 8 0 1 1-5.6 2.3"/><path d="M12 8l0 4 3 2"/>',
  // compare — two bars of different height (ranking)
  compare: '<path d="M6 20V10"/><path d="M12 20V5"/><path d="M18 20v-7"/>',
  // territory — a globe (overseas territories / scope)
  territory: '<circle cx="12" cy="12" r="8"/><path d="M4 12h16"/><path d="M12 4a12 12 0 0 1 0 16 12 12 0 0 1 0-16z"/>',
  // area in km² — a bounded square (area measure)
  area: '<rect x="5" y="5" width="14" height="14" rx="1.5"/><path d="M9 9h6v6"/>',
};

/** Fallback for an unknown indicator id: a neutral circle. */
const FALLBACK = '<circle cx="12" cy="12" r="8"/>';

/**
 * Build a decorative SVG icon element for a key (indicator id or a shared concept above).
 * aria-hidden; stroke uses currentColor so it follows the text colour (incl. dark mode).
 */
export function indicatorIcon(key: string, size = 18): SVGSVGElement {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("width", String(size));
  svg.setAttribute("height", String(size));
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("focusable", "false");
  svg.setAttribute("fill", "none");
  svg.setAttribute("stroke", "currentColor");
  svg.setAttribute("stroke-width", "1.8");
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-linejoin", "round");
  svg.classList.add("ind-icon");
  svg.setAttribute("data-icon", key);
  svg.innerHTML = PATHS[key] ?? FALLBACK;
  return svg;
}

/** Button icons (Link, CSV/JSON download): sized by CSS, stroke 2, no indicator class. */
const UI_PATHS = {
  link: "M10 14a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-1 1M14 10a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7l1-1",
  down: "M12 4v11M7 10l5 5 5-5M5 20h14",
};
export function uiIcon(key: keyof typeof UI_PATHS): SVGSVGElement {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("fill", "none");
  svg.setAttribute("stroke", "currentColor");
  svg.setAttribute("stroke-width", "2");
  svg.setAttribute("stroke-linecap", "round");
  const p = document.createElementNS("http://www.w3.org/2000/svg", "path");
  p.setAttribute("d", UI_PATHS[key]);
  svg.append(p);
  return svg;
}

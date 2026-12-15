// Shared 3-pillar vocabulary and human-readable dataset groups (product-vision.md §1, §4, §7).
// Every page (/map, /plan, /research, /data, /) imports from here so names never drift.

export const PILLAR_NAMES = {
  wildlife: "Wildlife value",
  human: "Human use",
  governance: "Governance",
} as const;

export const PILLAR_DESCRIPTIONS = {
  wildlife:
    "Protection gaps, important wildlife habitats, recorded marine animals, coral reefs, seamounts, and under-protected ecosystems",
  human: "Fishing intensity, commercial shipping, seabed mining claims, and port distance",
  governance:
    "National rule-of-law and enforcement bands (with uncertainty) or international high-seas bodies (UN High Seas Treaty / BBNJ, regional fisheries, ISA)",
} as const;

export const HIGH_SEAS_GOVERNANCE = "International waters (UN High Seas Treaty / BBNJ, regional fisheries & ISA)";

export type DatasetGroup = "protection" | "ecology" | "pressure" | "governance" | "reference";

export const GROUP_LABELS: Record<DatasetGroup, string> = {
  protection: "Protection",
  ecology: "Wildlife value",
  pressure: "Human use",
  governance: "Governance",
  reference: "Reference",
};

/** Format any layer or dataset as "Plain English (Acronym)" when the acronym is not already in brackets. */
export function formatLayerLabel(name: string, aka?: string | null): string {
  if (!aka) return name;
  const trimmed = aka.trim();
  if (!trimmed || name.includes(`(${trimmed})`)) return name;
  return `${name} (${trimmed})`;
}

export type IconName =
  | "map"
  | "plan"
  | "play"
  | "research"
  | "data"
  | "wildlife"
  | "human"
  | "governance"
  | "sites"
  | "ecosystems"
  | "deep_sea"
  | "methods"
  | "external";

const ICON_PATHS: Record<IconName, string[]> = {
  map: ["M3 6l6-2 6 2 6-2v14l-6 2-6-2-6 2V6z", "M9 4v14", "M15 6v14"],
  plan: ["M4 6h16", "M4 12h10", "M4 18h14", "M18 10v8", "M15 15l3 3 3-3"],
  play: ["M8 5v14l11-7-11-7z"],
  research: ["M11 4a7 7 0 1 0 4.9 12l4.1 4.1", "M8 10h6", "M8 13h4"],
  data: [
    "M4 7c0-1.7 3.6-3 8-3s8 1.3 8 3-3.6 3-8 3-8-1.3-8-3z",
    "M4 7v10c0 1.7 3.6 3 8 3s8-1.3 8-3V7",
    "M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3",
  ],
  wildlife: ["M3 12c3.5-5 8-6 12-3 2 1.5 4 1.5 6 0-1.2 3-1.2 4.5 0 6-2-1.5-4-1.5-6 0-4 3-8.5 2-12-3z", "M9 11h.01"],
  human: ["M3 17l2-6h14l2 6", "M7 11V7h10v4", "M2 19c2 1 4 1 6 0s4-1 6 0 4 1 6 0"],
  governance: ["M12 3l8 4v5c0 5-3.5 8.5-8 10-4.5-1.5-8-5-8-10V7l8-4z", "M9 12l2 2 4-4"],
  sites: ["M12 21s-6-5.2-6-10a6 6 0 1 1 12 0c0 4.8-6 10-6 10z", "M12 11a2 2 0 1 0 0-4 2 2 0 0 0 0 4z"],
  ecosystems: ["M2 12c3-4 6-4 9 0s6 4 9 0", "M2 17c3-4 6-4 9 0s6 4 9 0", "M5 7c2-2 4-2 6 0s4 2 6 0"],
  deep_sea: ["M3 19l6-11 4 6 3-4 5 9H3z"],
  // An open book: Methodology (/methods).
  // An arrow out of a box: a link that opens another site in a new tab.
  external: ["M14 4h6v6", "M20 4l-9 9", "M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"],
  methods: ["M12 7a3 3 0 0 0-3-2H4v13h5a3 3 0 0 1 3 2", "M12 7a3 3 0 0 1 3-2h5v13h-5a3 3 0 0 0-3 2", "M12 7v13"],
};

/** Small inline SVG icon inheriting `currentColor` for light & dark themes. */
export function svgIcon(name: IconName, cls = "ui-icon"): SVGSVGElement {
  const NS = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(NS, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("class", cls);
  svg.setAttribute("aria-hidden", "true");
  for (const d of ICON_PATHS[name]) {
    const path = document.createElementNS(NS, "path");
    path.setAttribute("d", d);
    svg.append(path);
  }
  return svg;
}

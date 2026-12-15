// Self-made explanatory diagrams for /methods (no external images, so no licence questions).
//
// Layout rule (2026-12-13 rework: "do it properly"): the SVGs hold only geometry and
// small numbered markers; every word lives in an HTML key under the drawing. So no label ever
// crosses a line, text stays readable at any width (the SVG scales, the key reflows), and screen
// readers get real text. Neutral fills are theme tokens through .md-* classes in v2.css (dark
// mode follows); dataset fills use COLORS from layers.ts, fixed in both modes like on the map.
// The SVG markup is a fixed string with no data in it, so innerHTML is safe here.
import { COLORS } from "../layers";
import { V2_COLORS } from "./catalog";
import { h } from "./ui";

const NS = "http://www.w3.org/2000/svg";

function svg(viewBox: string, label: string, inner: string, cls = "md") {
  const el = document.createElementNS(NS, "svg");
  el.setAttribute("viewBox", viewBox);
  el.setAttribute("class", cls);
  el.setAttribute("role", "img");
  el.setAttribute("aria-label", label);
  el.innerHTML = inner;
  return el;
}

/** A numbered marker drawn on the art; the key below repeats the number with the words. */
const marker = (n: number, x: number, y: number) =>
  `<g class="md-marker" aria-hidden="true"><circle cx="${x}" cy="${y}" r="11"/><text x="${x}" y="${y + 4.5}" text-anchor="middle">${n}</text></g>`;

type KeyItem = { n?: number; swatch?: string; swatchClass?: string; title: string; text?: string };

function key(items: KeyItem[]) {
  return h(
    "ul",
    { class: "md-key" },
    ...items.map((it) =>
      h(
        "li",
        {},
        it.n !== undefined
          ? h("span", { class: "md-key-n", "aria-hidden": "true" }, String(it.n))
          : h("span", {
              class: `md-key-sw ${it.swatchClass ?? ""}`,
              style: it.swatch ? `--sw:${it.swatch}` : undefined,
              "aria-hidden": "true",
            }),
        h("span", {}, h("strong", {}, it.title), it.text ? ` ${it.text}` : ""),
      ),
    ),
  );
}

function figure(id: string, caption: string, ...parts: Node[]) {
  return h("figure", { class: "methods-fig", id }, ...parts, h("figcaption", {}, caption));
}

const hatch = (id: string, cls: string) =>
  `<pattern id="${id}" width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">` +
  `<line x1="0" y1="0" x2="0" y2="7" class="${cls}" stroke-width="2.6"/></pattern>`;

const arrow = (x1: number, x2: number, y: number) =>
  `<path d="M${x1} ${y} H${x2} M${x1} ${y} l6 -4 M${x1} ${y} l6 4 M${x2} ${y} l-6 -4 M${x2} ${y} l-6 4" class="md-arrow"/>`;

/** Country waters: EEZ to 200 nm, cut at an IHO sea boundary; the overlap with a neighbour's
 *  EEZ is disputed and left out of both; the high seas belong to no country. */
export function eezDiagram() {
  // Our coast on the left, our EEZ as a band 150 units wide; the neighbour's island on the
  // right with its own 200 nm circle, which overlaps our band in a lens (the disputed part).
  const coast = "M0 0 H48 C60 40 40 80 56 130 C70 180 44 220 58 260 H0Z";
  const eez = "M48 0 H198 C210 40 190 80 206 130 C220 180 194 220 208 260 H58 C44 220 70 180 56 130 C40 80 60 40 48 0Z";
  const nb = { cx: 300, cy: 86, r: 132 };
  const art = svg(
    "0 0 400 260",
    "Diagram: a country's waters reach 200 nautical miles from its coast and are split by a sea boundary. A neighbour's island has its own 200 nautical mile zone; where the two zones overlap, the waters are disputed and left out of both countries' figures. Waters outside every zone are the high seas.",
    `<defs>${hatch("md-h-dispute", "md-hatch-bad")}<clipPath id="md-clip-eez"><path d="${eez}"/></clipPath></defs>
<rect width="400" height="260" class="md-sea"/>
<circle cx="${nb.cx}" cy="${nb.cy}" r="${nb.r}" class="md-eez-other"/>
<path d="${eez}" class="md-eez"/>
<circle cx="${nb.cx}" cy="${nb.cy}" r="${nb.r}" class="md-dispute" clip-path="url(#md-clip-eez)"/>
<circle cx="${nb.cx}" cy="${nb.cy}" r="${nb.r}" fill="url(#md-h-dispute)" clip-path="url(#md-clip-eez)"/>
<circle cx="${nb.cx}" cy="${nb.cy}" r="${nb.r}" class="md-eez-other-line"/>
<path d="${eez}" class="md-eez-line"/>
<path d="${coast}" class="md-land"/>
<ellipse cx="${nb.cx}" cy="${nb.cy}" rx="30" ry="18" class="md-land"/>
<path d="M58 182 H204" class="md-border"/>
${arrow(62, 202, 236)}
${marker(1, 124, 112)}${marker(2, 300, 142)}${marker(3, 186, 86)}${marker(4, 340, 236)}${marker(5, 132, 182)}`,
  );
  return figure(
    "fig-eez",
    "Each piece of a country's waters is measured on the globe in km², not on the flat map.",
    art,
    key([
      {
        n: 1,
        title: "The country's waters (EEZ)",
        text: "reach up to 200 nautical miles (about 370 km) from its coast. They count for this country.",
      },
      { n: 2, title: "A neighbour's waters", text: "count for the neighbour, not for this country." },
      {
        n: 3,
        title: "Disputed waters",
        text: "are where both countries claim the same sea. They are left out of both countries' figures and named under the figures.",
      },
      { n: 4, title: "High seas", text: "are outside every country's waters and count for no country." },
      {
        n: 5,
        title: "Sea boundary (IHO)",
        text: "splits the country's waters into pieces, so a figure can be given per sea.",
      },
    ]),
  );
}

/** MPA and OECM overlap counted once. */
export function protectedDiagram() {
  const { mpa, oecm } = COLORS;
  const art = svg(
    "0 0 400 200",
    "Diagram: a marine protected area of 30 square kilometres and another conservation area of 20 overlap by 10. The protected area is 30 plus 20 minus 10, so 40, not 50.",
    `<defs>${hatch("md-h-overlap", "md-hatch-ink")}<clipPath id="md-clip-mpa"><circle cx="160" cy="100" r="66"/></clipPath></defs>
<rect x="1" y="1" width="398" height="198" rx="10" class="md-sea md-edge"/>
<circle cx="160" cy="100" r="66" fill="${mpa}"/>
<circle cx="246" cy="100" r="52" fill="${oecm}"/>
<circle cx="246" cy="100" r="52" fill="url(#md-h-overlap)" clip-path="url(#md-clip-mpa)"/>
<circle cx="160" cy="100" r="66" class="md-shape-line"/>
<circle cx="246" cy="100" r="52" class="md-shape-line"/>
${marker(1, 128, 100)}${marker(2, 272, 100)}${marker(3, 209, 100)}`,
  );
  return figure(
    "fig-protected",
    "Where protected areas overlap, that sea is counted once.",
    art,
    key([
      { n: 1, title: "Marine protected area (MPA):", text: "30 km²" },
      { n: 2, title: "Other conservation area (OECM):", text: "20 km²" },
      { n: 3, title: "Overlap:", text: "10 km², counted once" },
    ]),
    h(
      "p",
      { class: "md-result" },
      h("strong", {}, "Protected = 30 + 20 − 10 = 40 km²"),
      " (not 50). % protected = 40 km² ÷ the country's waters.",
    ),
  );
}

/** MPAtlas levels: overlapping zones count once at the strongest level; the resulting shares. */
export function mpatlasDiagram() {
  const { high, other, unassessed } = COLORS;
  const art = svg(
    "0 0 400 170",
    "Diagram: zones in a country's waters. A highly protected zone overlaps a less protected one; the overlap counts once, as highly protected. A third zone has no protection level yet.",
    `<rect x="1" y="1" width="398" height="168" rx="10" class="md-sea md-edge"/>
<rect x="28" y="30" width="170" height="96" rx="8" fill="${other}"/>
<rect x="138" y="56" width="128" height="88" rx="8" fill="${high}"/>
<rect x="296" y="40" width="80" height="80" rx="8" fill="${unassessed}" class="md-edge"/>
${marker(1, 70, 78)}${marker(2, 222, 100)}${marker(3, 168, 91)}${marker(4, 336, 80)}`,
  );
  const shares: [string, number, string, string][] = [
    ["Fully or highly protected", 12, high, ""],
    ["Less protected", 9, other, ""],
    ["No level yet", 5, unassessed, ""],
    ["Not in any zone", 74, "", "md-key-sw-sea"],
  ];
  const bar = h(
    "div",
    { class: "md-bar", role: "img", "aria-label": shares.map(([t, v]) => `${t} ${v}%`).join(", ") },
    ...shares.map(([, v, c, cls]) =>
      h("span", { class: `md-bar-seg ${cls}`, style: `width:${v}%;${c ? `--sw:${c}` : ""}` }),
    ),
  );
  return figure(
    "fig-mpatlas",
    "MPAtlas rates the zones inside protected areas with The MPA Guide. Only fully and highly protected zones count as strictly protected. Where no protection here has a known level, the figure says “not assessed”, never 0%.",
    art,
    key([
      { n: 1, title: "Less protected zone", text: "(lightly or minimally protected)" },
      { n: 2, title: "Highly protected zone" },
      { n: 3, title: "Overlap", text: "counts once, at the stronger level (here: highly protected)" },
      { n: 4, title: "Zone with no level yet", text: "(MPAtlas lists it but has not rated it)" },
    ]),
    h("p", { class: "md-sub" }, "Example result, as shares of the country's whole sea area:"),
    bar,
    key(shares.map(([t, v, c, cls]) => ({ swatch: c || undefined, swatchClass: cls, title: `${v}%`, text: t }))),
  );
}

/** Important areas: a gap, not a gap, and overlapping important areas counted once. */
export function gapDiagram() {
  const { mpa, ebsa, imma, gap } = COLORS;
  const panel = (title: string, text: string, label: string, inner: string) =>
    h(
      "div",
      { class: "md-panel" },
      svg("0 0 200 130", label, `<rect x="1" y="1" width="198" height="128" rx="10" class="md-sea md-edge"/>${inner}`),
      h("p", {}, h("strong", {}, title), h("br"), text),
    );
  const art = h(
    "div",
    { class: "md-panels" },
    panel(
      "Not a gap",
      "Part of the important area is inside a protected area.",
      "Diagram: an important area partly covered by a protected area.",
      `<ellipse cx="86" cy="66" rx="62" ry="40" fill="${ebsa}"/>
<rect x="118" y="38" width="58" height="56" rx="8" fill="${mpa}"/>
<rect x="118" y="38" width="58" height="56" rx="8" class="md-shape-line"/>`,
    ),
    panel(
      "Protection gap",
      "No protected area on it (under 0.1% covered).",
      "Diagram: an important area with no protected area on it; a protected area lies nearby.",
      `<ellipse cx="80" cy="70" rx="58" ry="40" fill="${gap}"/>
<rect x="152" y="18" width="34" height="34" rx="7" fill="${mpa}"/>`,
    ),
    panel(
      "Counted once",
      "Where two important areas overlap, that sea counts once.",
      "Diagram: two overlapping important areas.",
      `<ellipse cx="78" cy="66" rx="56" ry="40" fill="${ebsa}" fill-opacity="0.8"/>
<ellipse cx="124" cy="66" rx="56" ry="40" fill="${imma}" fill-opacity="0.8"/>`,
    ),
  );
  return figure(
    "fig-gaps",
    "Important areas are places experts marked as important for wildlife (EBSAs, IMMAs, KBAs, ISRAs).",
    art,
    key([
      { swatch: ebsa, title: "Important area", text: "with some protection" },
      { swatch: imma, title: "Another important area", text: "(a different expert list)" },
      { swatch: gap, title: "Important area with almost no protection", text: "(a gap)" },
      { swatch: mpa, title: "Protected area (MPA or OECM)" },
    ]),
  );
}

/** Drawn area on the 0.1° grid: whole cells inside, edge cells by their share, land left out. */
export function gridDiagram() {
  const drawn = V2_COLORS.drawn;
  const N = 12;
  const M = 10;
  const S = 24;
  // A smooth example shape and an island inside it, as polygons; each square's shading is the
  // share of it inside the shape, measured by sampling (so the picture matches the rule).
  const blob = (cx: number, cy: number, r: (t: number) => number, sx = 1): [number, number][] =>
    Array.from({ length: 72 }, (_, i) => {
      const t = (i / 72) * 2 * Math.PI;
      return [cx + Math.cos(t) * r(t) * sx, cy + Math.sin(t) * r(t)];
    });
  const shape = blob(144, 120, (t) => 92 + 10 * Math.sin(3 * t) + 6 * Math.cos(2 * t), 1.22);
  const island = blob(172, 126, (t) => 26 + 5 * Math.sin(2 * t), 1.3);
  const inside = (pts: [number, number][], x: number, y: number) => {
    let c = false;
    for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) {
      const [xi, yi] = pts[i];
      const [xj, yj] = pts[j];
      if (yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) c = !c;
    }
    return c;
  };
  const K = 6;
  let cells = "";
  for (let iy = 0; iy < M; iy++)
    for (let ix = 0; ix < N; ix++) {
      let inShape = 0;
      let onLand = 0;
      for (let a = 0; a < K; a++)
        for (let b = 0; b < K; b++) {
          const x = ix * S + ((a + 0.5) / K) * S;
          const y = iy * S + ((b + 0.5) / K) * S;
          if (inside(shape, x, y)) inShape++;
          if (inside(island, x, y)) onLand++;
        }
      const share = inShape / (K * K);
      const x = ix * S;
      const y = iy * S;
      if (onLand / (K * K) > 0.5) cells += `<rect x="${x}" y="${y}" width="${S}" height="${S}" class="md-land"/>`;
      else if (share > 0)
        cells += `<rect x="${x}" y="${y}" width="${S}" height="${S}" fill="${drawn}" fill-opacity="${(0.12 + share * 0.68).toFixed(2)}"/>`;
    }
  let grid = "";
  for (let i = 0; i <= N; i++) grid += `<path d="M${i * S} 0 V${M * S}" class="md-grid"/>`;
  for (let j = 0; j <= M; j++) grid += `<path d="M0 ${j * S} H${N * S}" class="md-grid"/>`;
  const W = N * S;
  const H = M * S;
  const path = (pts: [number, number][]) => `M${pts.map(([x, y]) => `${x.toFixed(1)} ${y.toFixed(1)}`).join(" L")}Z`;
  const c = (ix: number, iy: number) => [ix * S + S / 2, iy * S + S / 2] as const;
  const art = svg(
    `0 0 ${W} ${H}`,
    "Diagram: a drawn shape over a grid of small squares. Squares fully inside count whole, squares on the edge count by the share inside, and squares on land are left out.",
    `<rect width="${W}" height="${H}" class="md-sea"/>${cells}${grid}
<path d="${path(island)}" class="md-land-outline"/>
<path d="${path(shape)}" fill="none" stroke="${drawn}" stroke-width="3" stroke-linejoin="round"/>
${marker(1, ...c(3, 4))}${marker(2, ...c(10, 3))}${marker(3, ...c(7, 5))}`,
    "md md-grid-art",
  );
  return figure(
    "fig-grid",
    "Inside a square, protection and fishing are assumed to be spread evenly, so figures for a drawn or uploaded area are approximate.",
    art,
    key([
      { n: 1, title: "Square fully inside:", text: "counts whole" },
      { n: 2, title: "Square on the edge:", text: "counts by the share inside the shape" },
      { n: 3, title: "Land:", text: "left out; its share of the shape is reported" },
      { swatch: drawn, title: "Your shape.", text: "Each square is 0.1° (about 11 km across)." },
    ]),
  );
}

/** How the data is wired: public sources -> one versioned release built offline -> one API ->
 *  every client (map panels, assistant & MCP, your own tools). Same story as
 *  docs/wiki/architecture.md, in plain words. */
export function wiringDiagram() {
  const box = (x: number, y: number, w: number, hh: number, cls = "md-box") =>
    `<rect x="${x}" y="${y}" width="${w}" height="${hh}" rx="8" class="${cls}"/>`;
  const to = (x1: number, y1: number, x2: number, y2: number) =>
    `<path d="M${x1} ${y1} L${x2} ${y2}" class="md-arrow"/>` +
    `<path d="M${x2} ${y2} l-7 -4 M${x2} ${y2} l-7 4" class="md-arrow" transform="rotate(${(Math.atan2(y2 - y1, x2 - x1) * 180) / Math.PI} ${x2} ${y2})"/>`;
  // Sources stack on the left, release and API in the middle, the three clients on the right.
  const art = svg(
    "0 0 400 220",
    "Diagram: public datasets are built offline into one versioned data release. One server reads that release and answers the map, the assistant and MCP, and anyone's own tools through the same API, so every screen shows the same numbers.",
    `${box(8, 24, 70, 36, "md-box md-box-soft")}${box(14, 92, 70, 36, "md-box md-box-soft")}${box(8, 160, 70, 36, "md-box md-box-soft")}
${box(122, 76, 72, 68, "md-box md-box-strong")}
${box(228, 82, 56, 56, "md-box md-box-strong")}
${box(322, 20, 70, 44)}${box(322, 88, 70, 44)}${box(322, 156, 70, 44)}
${to(78, 42, 122, 96)}${to(84, 110, 122, 110)}${to(78, 178, 122, 124)}
${to(194, 110, 228, 110)}
${to(284, 100, 322, 44)}${to(284, 110, 322, 110)}${to(284, 120, 322, 176)}
${marker(1, 46, 110)}${marker(2, 158, 110)}${marker(3, 256, 110)}${marker(4, 357, 42)}${marker(5, 357, 110)}${marker(6, 357, 178)}`,
  );
  return figure(
    "fig-wiring",
    "One release, one API: every screen and agent reads the same numbers.",
    art,
    key([
      {
        n: 1,
        title: "Public datasets:",
        text: "WDPA, MPAtlas, EBSA, IMMA, KBA, ISRA, Global Fishing Watch, OBIS and more",
      },
      { n: 2, title: "Data release:", text: "built offline, checked, versioned (tables and map tiles)" },
      { n: 3, title: "One API:", text: "computes every figure from the release" },
      { n: 4, title: "Map and place details:", text: "the panels under the map" },
      { n: 5, title: "Assistant and MCP:", text: "the same functions as tools" },
      { n: 6, title: "Your own tools:", text: "REST, GeoJSON, CSV" },
    ]),
  );
}

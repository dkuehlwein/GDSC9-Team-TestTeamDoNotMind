// The v2 layer catalogue: every map layer in plain English, grouped in five pillars, plus the
// Quick Views (lenses). Dataset colours are fixed in both themes, like COLORS in layers.ts.
import { CB_COLORS, COLORS, PRESSURE_COLORS } from "../layers";

export type Pillar = "protection" | "ecology" | "pressure" | "governance" | "reference";
export type Origin = "official" | "v2";
export type Shape = "poly" | "point" | "outline" | "grid" | "shade" | "hatch";

export interface LayerDef {
  id: string;
  name: string;
  /** Official / source name, shown in brackets. */
  aka: string;
  pillar: Pillar;
  origin: Origin;
  desc: string;
  shape: Shape;
  /** How the layer is drawn. */
  source:
    | { type: "dataset"; dataset: string }
    | { type: "gaps" }
    | { type: "tiles"; tiles: string; filter?: { prop: string; value: string } }
    | { type: "shade"; metric: string }
    | { type: "regions" };
  /** The v2 datasets row for the Data & Sources link and stats (v1 rows use `dataset`). */
  datasetId?: string;
  badge?: string;
  color: () => string;
  /** Default opacity in percent. */
  opacity: number;
}

/** Fixed colours of the v2 layers (both themes). Chosen away from the gap orange, the MPA
 *  greens and the important-area blue/pink/olive. */
export const V2_COLORS = {
  seamounts: "#7c4ddb",
  vents: "#f28c18",
  ventsLine: "#5a2d00",
  nodules: "#b8860b",
  sulfides: "#a0522d",
  crusts: "#6b4f2a",
  apei: "#0f9488",
  bioregions: "#1aa7a0",
  coral: "#e0449a",
  ports: "#4b5b6e",
  /** Shipping density, light to dark (lv 0-4). */
  shipping: ["#cdeffa", "#8fd3ef", "#46ade0", "#1f78b4", "#0b3f73"],
  /** Country shade classes 0-4 (low to high), a colour-blind safe sequential ramp. */
  shade: ["#fde9c9", "#fdbb84", "#fc8d59", "#e34a33", "#a8231a"],
  shadeBetter: ["#dbeaf6", "#a6cbe8", "#6aa4d4", "#3a78b8", "#164b8a"],
  shadeMissing: "#9aa4ad",
  drawn: "#00a9c7",
  /** Shark & ray areas: a slate blue apart from the OECM teal it used to share (UX review
   *  2026-12-14); a wine red in the colour-blind palette, apart from its sky-blue OECMs. */
  isra: "#5e7d96",
  israCb: "#882255",
};

const c = (v: string) => () => v;

export const PILLARS: { id: Pillar; label: string }[] = [
  { id: "protection", label: "Protection" },
  { id: "ecology", label: "Wildlife value" },
  { id: "pressure", label: "Human use" },
  { id: "governance", label: "Governance" },
  { id: "reference", label: "Reference" },
];

export const LAYERS: LayerDef[] = [
  // 1. Protection
  {
    id: "wdpa-mpa",
    name: "Marine protected areas",
    aka: "WDPA MPA",
    pillar: "protection",
    origin: "official",
    desc: "Legally designated marine parks and reserves. They count toward % protected.",
    shape: "poly",
    source: { type: "dataset", dataset: "wdpa-mpa" },
    color: () => COLORS.mpa,
    opacity: 80,
  },
  {
    id: "wdpa-oecm",
    name: "Other conserved areas",
    aka: "WDPA OECM",
    pillar: "protection",
    origin: "official",
    desc: "Areas managed in ways that conserve nature outside formal parks. They count too.",
    shape: "poly",
    source: { type: "dataset", dataset: "wdpa-oecm" },
    color: () => COLORS.oecm,
    opacity: 80,
  },
  {
    id: "mpatlas",
    name: "How strongly parks are protected",
    aka: "MPAtlas",
    pillar: "protection",
    origin: "official",
    desc: "Whether a reserve is fully or highly protected, or only lightly restricted.",
    shape: "poly",
    source: { type: "dataset", dataset: "mpatlas" },
    color: () => COLORS.high,
    opacity: 75,
  },
  {
    id: "gaps",
    name: "Protection gaps",
    aka: "important areas under 0.1% protected",
    pillar: "protection",
    origin: "official",
    desc: "Important wildlife areas with almost no protection (under 0.1% covered by MPAs or OECMs).",
    shape: "poly",
    source: { type: "gaps" },
    color: () => COLORS.gap,
    opacity: 85,
  },
  {
    id: "isa-apei",
    name: "Deep-sea mining buffers",
    aka: "ISA APEIs",
    pillar: "protection",
    origin: "v2",
    desc: "Seabed areas set aside from mining in the Pacific. Not counted in % protected.",
    badge: "No-mining zone, not a marine park",
    shape: "outline",
    source: { type: "tiles", tiles: "isa-apei" },
    datasetId: "isa-apei",
    color: c(V2_COLORS.apei),
    opacity: 85,
  },
  // 2. Ecology
  {
    id: "ebsa",
    name: "Ecologically significant areas",
    aka: "EBSA",
    pillar: "ecology",
    origin: "official",
    desc: "Ocean areas scientists flagged under the UN biodiversity convention for unique marine life.",
    shape: "poly",
    source: { type: "dataset", dataset: "ebsa" },
    color: () => COLORS.ebsa,
    opacity: 70,
  },
  {
    id: "imma",
    name: "Marine mammal habitats",
    aka: "IMMA",
    pillar: "ecology",
    origin: "official",
    desc: "Key breeding, feeding and migration waters for whales, dolphins and seals.",
    shape: "poly",
    source: { type: "dataset", dataset: "imma" },
    color: () => COLORS.imma,
    opacity: 70,
  },
  {
    id: "kba",
    name: "Key biodiversity areas",
    aka: "KBA",
    pillar: "ecology",
    origin: "official",
    desc: "Globally important sites for threatened species (only their part at sea).",
    shape: "poly",
    source: { type: "dataset", dataset: "kba" },
    color: () => COLORS.kba,
    opacity: 70,
  },
  {
    id: "isra",
    name: "Shark & ray areas",
    aka: "ISRA",
    pillar: "ecology",
    origin: "official",
    desc: "Critical habitats for sharks, rays and chimaeras.",
    shape: "poly",
    source: { type: "dataset", dataset: "isra" },
    color: () => (COLORS === CB_COLORS ? V2_COLORS.israCb : V2_COLORS.isra),
    opacity: 70,
  },
  {
    id: "seamounts",
    name: "Underwater mountains",
    aka: "Seamounts",
    pillar: "ecology",
    origin: "v2",
    desc: "Submerged volcanoes that act as oases for deep-sea corals and fish.",
    shape: "poly",
    source: { type: "tiles", tiles: "seamounts" },
    datasetId: "seamounts",
    color: c(V2_COLORS.seamounts),
    opacity: 75,
  },
  {
    id: "vents",
    name: "Deep-sea hot springs",
    aka: "Hydrothermal vents",
    pillar: "ecology",
    origin: "v2",
    desc: "Volcanic seabed chimneys with species found nowhere else.",
    shape: "point",
    source: { type: "tiles", tiles: "vents" },
    datasetId: "vents",
    color: c(V2_COLORS.vents),
    opacity: 100,
  },
  {
    id: "coral-reefs",
    name: "Warm-water coral reefs",
    aka: "UNEP-WCMC v4.1",
    pillar: "ecology",
    origin: "v2",
    desc: "Shallow tropical reefs, home to about a quarter of all marine species.",
    shape: "poly",
    source: { type: "tiles", tiles: "coral-reefs" },
    datasetId: "coral-reefs",
    color: c(V2_COLORS.coral),
    opacity: 90,
  },
  {
    id: "meow-ppow",
    name: "Ocean ecosystem zones",
    aka: "MEOW & PPOW bioregions",
    pillar: "ecology",
    origin: "v2",
    desc: "Outlines of the 269 coastal and open-ocean ecosystems.",
    shape: "outline",
    source: { type: "tiles", tiles: "meow-ppow" },
    datasetId: "meow-ppow",
    color: c(V2_COLORS.bioregions),
    opacity: 80,
  },
  // 3. Pressure
  {
    id: "gfw",
    name: "Industrial fishing activity",
    aka: "Global Fishing Watch",
    pillar: "pressure",
    origin: "official",
    desc: "Hours of tracked industrial fishing per km² per year (2020–2024).",
    shape: "grid",
    source: { type: "dataset", dataset: "gfw" },
    color: c(PRESSURE_COLORS[2]),
    opacity: 70,
  },
  {
    id: "isa-nodules",
    name: "Seabed nodule mining claims",
    aka: "ISA nodules",
    pillar: "pressure",
    origin: "v2",
    desc: "Exploration contracts for battery-metal nodules on the seafloor. Exploration, not mining.",
    shape: "hatch",
    source: { type: "tiles", tiles: "isa", filter: { prop: "layer_id", value: "isa.nodules" } },
    datasetId: "isa-nodules",
    color: c(V2_COLORS.nodules),
    opacity: 65,
  },
  {
    id: "isa-sulfides",
    name: "Seabed sulfide mining claims",
    aka: "ISA sulfides",
    pillar: "pressure",
    origin: "v2",
    desc: "Exploration blocks on volcanic ridges, where deep-sea vents are.",
    shape: "hatch",
    source: { type: "tiles", tiles: "isa", filter: { prop: "layer_id", value: "isa.sulfides" } },
    datasetId: "isa-sulfides",
    color: c(V2_COLORS.sulfides),
    opacity: 65,
  },
  {
    id: "isa-crusts",
    name: "Seamount crust mining claims",
    aka: "ISA crusts",
    pillar: "pressure",
    origin: "v2",
    desc: "Exploration blocks for cobalt-rich crusts on seamount slopes.",
    shape: "hatch",
    source: { type: "tiles", tiles: "isa", filter: { prop: "layer_id", value: "isa.crusts" } },
    datasetId: "isa-crusts",
    color: c(V2_COLORS.crusts),
    opacity: 65,
  },
  {
    id: "shipping",
    name: "Cargo & commercial shipping",
    aka: "World Bank / IMF AIS",
    pillar: "pressure",
    origin: "v2",
    desc: "Merchant shipping density, light to dark (fishing vessels excluded).",
    shape: "grid",
    source: { type: "tiles", tiles: "shipping" },
    datasetId: "shipping",
    color: c(V2_COLORS.shipping[3]),
    opacity: 65,
  },
  {
    id: "ports",
    name: "Commercial ports",
    aka: "World Port Index",
    pillar: "pressure",
    origin: "v2",
    desc: "Seaports, used to measure how remote a place is.",
    shape: "point",
    source: { type: "tiles", tiles: "ports" },
    datasetId: "ports",
    color: c(V2_COLORS.ports),
    opacity: 95,
  },
  // 4. Governance: country shades on the EEZ tiles, one at a time
  {
    id: "shade-dark",
    name: "Unmonitored fishing share",
    aka: "Satellite radar (SAR)",
    pillar: "governance",
    origin: "v2",
    desc: "Share of radar-detected fishing boats not broadcasting a public position (AIS). Not proof of illegal fishing.",
    badge: "Shades national waters, one at a time",
    shape: "shade",
    source: { type: "shade", metric: "dark.dark_fleet_share" },
    datasetId: "dark-sar",
    color: c(V2_COLORS.shade[3]),
    opacity: 70,
  },
  {
    id: "shade-iuu",
    name: "Illegal fishing risk",
    aka: "IUU Fishing Risk Index",
    pillar: "governance",
    origin: "v2",
    desc: "Country risk of illegal, unreported and unregulated fishing (1 best, 5 worst).",
    badge: "Shades national waters, one at a time",
    shape: "shade",
    source: { type: "shade", metric: "iuu.overall" },
    datasetId: "iuu-index",
    color: c(V2_COLORS.shade[2]),
    opacity: 70,
  },
  {
    id: "shade-wgi",
    name: "Rule of law",
    aka: "World Bank WGI",
    pillar: "governance",
    origin: "v2",
    desc: "How well laws are enforced in the country that governs these waters.",
    badge: "Shades national waters, one at a time",
    shape: "shade",
    source: { type: "shade", metric: "wgi.rl" },
    datasetId: "wgi",
    color: c(V2_COLORS.shadeBetter[3]),
    opacity: 70,
  },
  {
    id: "shade-ohi",
    name: "Ocean health score",
    aka: "Ocean Health Index",
    pillar: "governance",
    origin: "v2",
    desc: "Overall health of coastal waters, fisheries and livelihoods (0–100).",
    badge: "Shades national waters, one at a time",
    shape: "shade",
    source: { type: "shade", metric: "ohi.index" },
    datasetId: "ohi",
    color: c(V2_COLORS.shadeBetter[2]),
    opacity: 70,
  },
  // 5. Reference
  {
    id: "world-regions",
    name: "Continents & ocean basins",
    aka: "World regions",
    pillar: "reference",
    origin: "official",
    desc: "Outlines and names of the major ocean basins and continents.",
    shape: "outline",
    source: { type: "regions" },
    color: c("#7a5c2e"),
    opacity: 90,
  },
];

export const byLayerId = new Map(LAYERS.map((l) => [l.id, l]));
export const SHADE_IDS = new Set(LAYERS.filter((l) => l.source.type === "shade").map((l) => l.id));
export const isLayerId = (id: string) => byLayerId.has(id);

export interface Lens {
  id: string;
  name: string;
  desc: string;
  layers: string[];
  opacity?: Record<string, number>;
  /** Place to focus when the lens is picked from a page without a place. */
  place?: string;
}

export const LENSES: Lens[] = [
  {
    id: "gaps",
    name: "Protection gaps",
    desc: "Important wildlife areas with protection gaps",
    layers: ["gaps", "wdpa-mpa", "wdpa-oecm", "ebsa", "imma", "kba", "isra"],
    // Outlines carry the wildlife areas; with the gaps on, map.ts fades their fill to a tint.
    opacity: { ebsa: 70, imma: 70, kba: 70, isra: 70 },
  },
  {
    id: "mining",
    name: "Deep-sea mining",
    desc: "Mining claims vs. underwater mountains and vents",
    layers: ["vents", "seamounts", "isa-nodules", "isa-sulfides", "isa-crusts", "isa-apei", "ebsa"],
    opacity: { ebsa: 40 },
  },
  {
    id: "reefs",
    name: "Coral reefs & traffic",
    desc: "Coral reefs under fishing and cargo shipping",
    layers: ["coral-reefs", "wdpa-mpa", "gfw", "shipping"],
    opacity: { "wdpa-mpa": 60, gfw: 50, shipping: 55 },
  },
  {
    id: "enforcement",
    name: "Unmonitored fishing",
    desc: "Hidden fishing fleets and distance from ports",
    layers: ["ports", "wdpa-mpa", "gfw", "shade-dark"],
    opacity: { "wdpa-mpa": 65, gfw: 50, "shade-dark": 45 },
  },
];

export const byLensId = new Map(LENSES.map((l) => [l.id, l]));

// Pure formatting helpers for v2 (no DOM): metric values by unit, statuses, plain names.
// A missing value always shows its status in words, never 0.
import { t } from "../i18n";
import type { BriefNumber, Metric, Status } from "./api";

export const STATUS_TEXT: Record<string, string> = {
  load_error: "Could not load",
  available: "",
  ok: "",
  not_assessed: "Not measured",
  not_applicable: "Not applicable here",
  not_available_yet: "No data",
  multi_country: "Multiple countries",
  partial: "Partial coverage",
};

export function statusLabel(status: Status | null | undefined): string {
  if (!status) return "No data";
  if (status in STATUS_TEXT) return STATUS_TEXT[status] || "Available";
  return status.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
}

/** Longer plain-English explanation of a status, for notes under a value. */
export function statusHelp(status: Status | null | undefined): string {
  switch (status) {
    case "not_assessed":
      return "The source has no value for this place. Missing does not mean zero.";
    case "not_applicable":
      return "This measure is about countries, so it does not apply here (for example on the high seas).";
    case "not_available_yet":
      return "The dataset does not provide this measure.";
    case "multi_country":
      return "This area spans several countries: see each country's value.";
    case "partial":
      return "MPAtlas has assessed only part of the recorded protection.";
    default:
      return "";
  }
}

export const isMissing = (v: unknown) => v === null || v === undefined || (typeof v === "number" && Number.isNaN(v));

const nf = (digits: number) =>
  new Intl.NumberFormat("en-GB", { maximumFractionDigits: digits, minimumFractionDigits: 0 });

/** 1234567 -> "1.23M", 12345 -> "12,345". */
export function compact(v: number): string {
  const a = Math.abs(v);
  if (a >= 1e9) return `${nf(2).format(v / 1e9)}B`;
  if (a >= 1e6) return `${nf(2).format(v / 1e6)}M`;
  if (a >= 1e4) return nf(0).format(v);
  if (a >= 100) return nf(0).format(v);
  if (a >= 1) return nf(2).format(v);
  return nf(3).format(v);
}

/** A share 0..1 as "34.1%", "<0.1%" for tiny positive values (never a flat 0.0%). */
export function share(v: number): string {
  const p = v * 100;
  if (p > 0 && p < 0.1) return "<0.1%";
  return `${p.toFixed(1)}%`;
}

export const km2 = (v: number) => `${compact(v)} km²`;

/** Tracked fishing in hours per km² per year, rounded the same everywhere (Summary, Full
 *  context, a site): "0.16 h/km²/yr", "<0.01 h/km²/yr", "124 h/km²/yr". */
export function fishingRate(v: number): string {
  const num = v > 0 && v < 0.01 ? "<0.01" : v >= 100 ? v.toFixed(0) : v.toFixed(2);
  return `${num} h/km²/yr`;
}

/** Unit text as people write it: km² (never km2). */
export const plainUnit = (u: string) => u.replace(/\bkm2\b/g, "km²").replace(/_/g, " ");

const FISHING_UNITS = new Set(["hours/km2/year", "hours per km2 per year", "hours_per_km2_per_year", "h/km²/yr"]);

/** Units short enough to sit in the value ("12.3%", "2,656 km²", "81 / 100"); any other unit
 *  goes to the metric's muted line, so a long unit never wraps the label (visual-identity.md). */
export function metricParts(m: Pick<Metric, "value" | "unit" | "status">): { value: string; unit: string | null } {
  const unit = (m.unit ?? "").trim();
  const full = metricValue(m);
  if (isMissing(m.value) || typeof m.value === "string" || !unit) return { value: full, unit: null };
  const shown = `${compact(m.value as number)} ${plainUnit(unit)}`;
  // metricValue's fallback appends the raw unit; split that off into the muted line.
  // Short units (km², km, t) stay in the value; only a long one moves to the muted line.
  if (full === shown && plainUnit(unit).length > 8) return { value: compact(m.value as number), unit: plainUnit(unit) };
  return { value: full, unit: null };
}

/** A metric's value in its own unit, or its status in words when it has none. */
export function metricValue(m: Pick<Metric, "value" | "unit" | "status">): string {
  if (isMissing(m.value)) return statusLabel(m.status === "available" ? "not_assessed" : m.status);
  if (typeof m.value === "string") return m.value;
  const v = m.value as number;
  const unit = (m.unit ?? "").toLowerCase();
  if (FISHING_UNITS.has(unit)) return fishingRate(v);
  if (unit.startsWith("share")) return share(v);
  if (unit.startsWith("% ") || unit === "%" || unit.startsWith("percent")) return `${nf(1).format(v)}%`;
  if (unit.startsWith("score (0-100)")) return `${nf(0).format(v)} / 100`;
  if (unit.startsWith("estimate")) return `${v >= 0 ? "+" : "−"}${Math.abs(v).toFixed(2)}`;
  if (unit.startsWith("mean score (1 best")) return `${v.toFixed(2)} / 5`;
  if (unit.includes("us$")) return `US$${nf(0).format(v)}`;
  if (unit === "1 = yes, 0 = no") return v >= 0.5 ? "Yes" : "No";
  if (unit === "metric tons" || unit === "tonnes" || unit === "t") return `${compact(v)} t`;
  if (unit === "km2" || unit === "km²") return km2(v);
  if (unit === "km") return `${compact(v)} km`;
  if (unit === "people") return compact(v);
  if (unit === "count" || unit === "") return compact(v);
  return `${compact(v)} ${plainUnit(m.unit ?? "")}`;
}

/** "Better than 61% of 216 countries" style line from percentile + n_ranked + direction. */
export function percentileText(m: Pick<Metric, "percentile" | "n_ranked" | "direction">): string {
  if (isMissing(m.percentile) || !m.n_ranked) return "";
  const p = Math.round(m.percentile as number);
  return `Higher than ${p}% of ${m.n_ranked} ranked places`;
}

/** Position 0..100 of a WGI-style estimate on its -2.5..+2.5 scale. */
export const wgiPos = (v: number) => Math.max(0, Math.min(100, ((v + 2.5) / 5) * 100));

export const isEstimate = (m: Pick<Metric, "unit" | "metric_id">) =>
  (m.unit ?? "").toLowerCase().startsWith("estimate") || m.metric_id.startsWith("wgi.");

/** Plain-English names for metrics; the official label stays visible as a tooltip/subtitle. */
export const PLAIN_METRIC: Record<string, string> = {
  "seamounts.count": "Underwater mountains (seamounts)",
  "seamounts.km2": "Seamount area",
  "seamounts.protected_share": "Seamount area protected",
  "seamounts.mining_share": "Seamount area inside mining claims",
  "vents.count_active": "Active deep-sea hot springs (vents)",
  "vents.count_inactive": "Inactive vents",
  "vents.protected_count": "Vents inside protected areas",
  "vents.in_mining_claim": "Vents inside mining claims",
  "coral.km2": "Warm-water coral reefs",
  "coral.protected_share": "Coral reefs protected",
  "bioregions.count": "Ocean ecosystems (bioregions) here",
  "bioregions.under_10pct": "Ecosystems under 10% protected",
  "isa.claims_km2": "Seabed mining exploration claims",
  "isa.claims_share": "Share inside mining claims",
  "isa.apei_km2": "No-mining buffer zones (APEIs)",
  "shipping.per_year_median": "Cargo shipping density",
  "ports.distance_km_median": "Distance to nearest port",
  pressure_level: "Tracked industrial fishing",
  "wgi.rl": "Rule of law",
  "wgi.ge": "Government effectiveness",
  "wgi.rq": "Regulatory quality",
  "wgi.cc": "Control of corruption",
  "wgi.pv": "Political stability",
  "wgi.va": "Voice and accountability",
  "iuu.overall": "Illegal fishing risk (overall)",
  "iuu.response": "Illegal fishing: enforcement response",
  "iuu.vulnerability": "Illegal fishing: vulnerability",
  "iuu.prevalence": "Illegal fishing: prevalence",
  "iuu.coastal": "Illegal fishing: coastal state duties",
  "iuu.flag": "Illegal fishing: flag state duties",
  "iuu.port": "Illegal fishing: port state duties",
  "iuu.general": "Illegal fishing: general",
  "dark.dark_fleet_share": "Unmonitored fishing share (satellite radar)",
  "dark.norm_unmatched_likely_fishing_share": "Unmonitored fishing share, coverage-adjusted",
  "dark.dark_fleet_share_2017_2025": "Unmonitored fishing share, 2017–2025",
  "dark.dark_per_1000km2_eez": "Unmonitored fishing boats per 1,000 km²",
  "dark.fish_supply_kg_capita": "Fish eaten per person",
  "dark.un_sids": "Small island developing state",
  "ohi.index": "Ocean Health Index",
  "ohi.bd": "Biodiversity score (OHI)",
  "ohi.hab": "Habitat condition (OHI)",
  "ohi.fis": "Wild fisheries score (OHI)",
  "ohi.ao": "Artisanal fishing opportunity (OHI)",
  "wdi.capture_fisheries_t": "Wild fish catch",
  "wdi.aquaculture_t": "Fish farming",
  "wdi.population": "Population",
  "wdi.gdp_per_capita_usd": "Income per person (GDP)",
  "wdi.mpa_pct_territorial_waters": "Protected territorial waters (World Bank)",
};

export const plainMetric = (m: Pick<Metric, "metric_id" | "label" | "plain_label">) =>
  PLAIN_METRIC[m.metric_id] ?? m.plain_label ?? m.label;

/** Metrics shown first in each card (the rest sit under "More measures"). Order matters; seven per
 *  card so the three Full context columns run about the same length (visual-identity.md). */
export const FEATURED: Record<string, string[]> = {
  ecological_value: [
    "seamounts.count",
    "seamounts.protected_share",
    "vents.count_active",
    "coral.km2",
    "coral.protected_share",
    "bioregions.under_10pct",
    "ohi.index",
  ],
  use_pressure: [
    "pressure_level",
    "isa.claims_km2",
    "isa.claims_share",
    "shipping.per_year_median",
    "ports.distance_km_median",
    "dark.dark_fleet_share_2017_2025",
    "wdi.capture_fisheries_t",
  ],
  governance: ["wgi.rl", "wgi.ge", "wgi.rq", "wgi.cc", "iuu.overall", "iuu.response", "dark.dark_fleet_share"],
};

/** Split metrics into featured (in FEATURED order) and the rest (as given). */
export function splitFeatured<T extends { metric_id: string }>(card: string, metrics: T[]): [T[], T[]] {
  const order = FEATURED[card] ?? [];
  const featured = order.map((id) => metrics.find((m) => m.metric_id === id)).filter((m): m is T => !!m);
  const rest = metrics.filter((m) => !featured.includes(m));
  if (!featured.length) return [rest.slice(0, 6), rest.slice(6)];
  return [featured, rest];
}

/** CSV cell: quotes when needed, no formula injection. */
export function csvCell(v: unknown): string {
  if (v === null || v === undefined) return "";
  let s = String(v);
  if (/^[=+\-@]/.test(s) && !/^-?\d/.test(s)) s = `'${s}`;
  return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

export const csvRow = (cells: unknown[]) => cells.map(csvCell).join(",");

/** Geodesic-ish polygon area in km² (spherical excess on a 6371 km sphere), for the
 *  not_available_yet fallback when the server sends no area. */
export function ringAreaKm2(ring: [number, number][]): number {
  const R = 6371.0088;
  const rad = Math.PI / 180;
  let sum = 0;
  for (let i = 0; i < ring.length; i++) {
    const [x1, y1] = ring[i];
    const [x2, y2] = ring[(i + 1) % ring.length];
    sum += (x2 - x1) * rad * (2 + Math.sin(y1 * rad) + Math.sin(y2 * rad));
  }
  return Math.abs((sum * R * R) / 2);
}

// ---------------------------------------------------------------- research briefs

/** A checked number in its unit, e.g. "55.8%", "67,054 km²", "100,122 hours a year". */
export function briefValue(n: Pick<BriefNumber, "value" | "unit">, local = false): string {
  const v = n.value;
  if (v === null || v === undefined) return "not available";
  if (typeof v === "string") return v;
  switch (n.unit) {
    case "share":
      return share(v);
    case "km2":
      return km2(v);
    case "hours_per_year":
      return local ? t("{n} hours a year", { n: compact(v) }) : `${compact(v)} hours a year`;
    case "hours_per_km2_per_year":
      return local ? t("{n} hours per km² a year", { n: compact(v) }) : `${compact(v)} hours per km² a year`;
    default:
      return compact(v);
  }
}

/** Replace {num:id} with the checked figure; unknown ids stay visible so a broken brief shows.
 *  local: units in the page language (Ocean Case Files, PT-6); briefs stay as written. */
export function fillNumbers(
  text: string,
  numbers: Pick<BriefNumber, "id" | "value" | "unit">[],
  local = false,
): string {
  const by = new Map(numbers.map((n) => [n.id, n]));
  return text.replace(/\{num:([a-z0-9_]+)\}/g, (m, id: string) => {
    const n = by.get(id);
    return n ? briefValue(n, local) : m;
  });
}

/** Strict protection (MPAtlas fully or highly protected) for / and /map, so both say the same
 * thing. Since release 2026-12-15.1 there is ONE denominator, the place's sea area: `share` is
 * the indicator's own value. `coverage` (0–1) is the share of the place's recorded protection
 * (WDPA or MPAtlas) whose MPAtlas level is known; `unresolvedKm2` is area whose level could not
 * be placed (MPAtlas zones sharing one shape with conflicting levels, never counted as strict);
 * `outsideWdpaKm2` is strict area MPAtlas records outside every WDPA site (e.g. a network the
 * WDPA does not list yet). `areaKm2` is kept for older servers (share = numerator / area). */
export function strictShares(
  high:
    | {
        value: unknown;
        numerator_km2?: number | null;
        data_coverage?: number | null;
        unresolved_km2?: number | null;
        breakdown?: Record<string, number> | null;
      }
    | undefined,
  areaKm2?: number | null,
): { share: number | null; coverage: number | null; unresolvedKm2: number; outsideWdpaKm2: number } {
  const share =
    typeof high?.value === "number"
      ? high.value
      : typeof high?.numerator_km2 === "number" && areaKm2
        ? high.numerator_km2 / areaKm2
        : null;
  const coverage = typeof high?.data_coverage === "number" ? high.data_coverage : null;
  const unresolvedKm2 = typeof high?.unresolved_km2 === "number" ? high.unresolved_km2 : 0;
  const outsideWdpaKm2 = typeof high?.breakdown?.other_s === "number" ? high.breakdown.other_s : 0;
  return { share, coverage, unresolvedKm2, outsideWdpaKm2 };
}

/** The sentences under (or behind) a "strictly protected" figure: what it is a share of, how
 * much of the recorded protection has a known MPAtlas level, the unresolved area, and strict
 * zones MPAtlas records that WDPA does not contain. Each sentence translates on its own. */
export function strictSentences(s: ReturnType<typeof strictShares>, area = "the ocean"): string[] {
  const out: string[] = [];
  if (s.share === null) out.push(`No MPAtlas level is known for the protection recorded in ${area}.`);
  else if (s.coverage === null || s.coverage >= 0.999)
    out.push(`Fully or highly protected zones (MPAtlas), as a share of all of ${area}.`);
  else
    out.push(
      `Share of all of ${area}. MPAtlas gives a level for ${share(s.coverage)} of its recorded protection; the rest is not confirmed.`,
    );
  if (s.unresolvedKm2 > 0)
    out.push(
      `${km2(s.unresolvedKm2)} could not be placed: MPAtlas zones there share one shape but have conflicting levels.`,
    );
  if (s.outsideWdpaKm2 > 0)
    out.push(`MPAtlas records ${km2(s.outsideWdpaKm2)} of strict protection that the WDPA does not contain.`);
  return out;
}

/** strictSentences joined (English); callers that translate use strictSentences one by one. */
export function strictSentence(s: ReturnType<typeof strictShares>, area = "the ocean"): string {
  return strictSentences(s, area).join(" ");
}

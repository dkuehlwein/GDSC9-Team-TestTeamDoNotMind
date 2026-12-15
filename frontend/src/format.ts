import type { IndicatorResult } from "./types";

export const INDICATOR_LABELS: Record<string, string> = {
  pct_protected: "% protected",
  pct_highly_protected: "% highly/fully protected",
  pct_important_protected: "% of important areas protected",
  pressure_level: "Pressure level",
};
export const INDICATOR_ORDER = ["pct_protected", "pct_highly_protected", "pct_important_protected", "pressure_level"];

export const INDICATOR_HELP: Record<string, string> = {
  pct_protected: "Share of the sea area covered by designated MPAs and OECMs (proposed sites not counted).",
  pct_highly_protected: "Share of the sea area in fully or highly protected zones (MPAtlas, MPA Guide levels).",
  // The UI replaces this with the release's own list (state.importantAreasText).
  pct_important_protected:
    "Share of important areas (the important-area datasets in this release) that overlaps a protected area.",
  pressure_level:
    "Fishing pressure: AIS-tracked fishing hours per km² per year (Global Fishing Watch). Vessels without AIS are missing, so low values are not proof of no fishing.",
};

export const CAVEATS: Record<string, string> = {
  status_missing_not_unimportant: "A missing protection status does not mean an area isn't important.",
  indicative_only: "Findings are indicative only, not a recommendation to protect an area.",
  mpatlas_partial_coverage: "MPAtlas rates only part of the recorded protection; the rest has no known level.",
  wdpa_points_excluded: "WDPA sites recorded only as points (no boundary) are not drawn or counted.",
  proposed_not_counted: "Proposed MPAs are drawn but not counted as protected.",
};

export const caveatText = (code: string) => CAVEATS[code] ?? code.replace(/_/g, " ");

export function statusText(status: string): string {
  switch (status) {
    case "not_assessed":
      return "Not assessed";
    case "not_available_yet":
      return "Not available yet";
    case "partial":
      return "Partial coverage";
    case "ok":
      return "";
    default:
      return status ? status.replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase()) : "No data";
  }
}

/** Main value shown for an indicator. Null values show their status text, never 0. */
export function indicatorValue(r: IndicatorResult): string {
  if (r.value === null || r.value === undefined || Number.isNaN(r.value)) {
    return statusText(r.status) || "No data";
  }
  if (typeof r.value === "string") return r.value.replace(/^./, (c) => c.toUpperCase());
  if (r.indicator === "pressure_level") return pressureText(r);
  return pct(r.value);
}

const PRESSURE_LEVELS: Record<string, string> = { low: "Low", medium: "Medium", high: "High", very_high: "Very high" };

/** "High" for a report row's pressure_class; "" when absent. */
export const pressureLevel = (cls: string | null | undefined) => (cls ? (PRESSURE_LEVELS[cls] ?? cls) : "");

/** "High · 1.24 h/km²/yr": the level, then AIS fishing hours per km² per year (ADR 0006). */
export function pressureText(r: IndicatorResult): string {
  const { level, amount } = pressureParts(r);
  return `${level ? `${level} · ` : ""}${amount}`;
}

/** The two halves of pressureText: the level word ("High", "" when absent) and the number with
 *  its unit. The stat card shows the level as a pill beside the number. */
export function pressureParts(r: IndicatorResult): { level: string; amount: string } {
  const v = Number(r.value);
  const num = v > 0 && v < 0.01 ? "<0.01" : v >= 100 ? v.toFixed(0) : v.toFixed(2);
  const level = r.level ? (PRESSURE_LEVELS[r.level] ?? r.level) : "";
  return { level, amount: `${num} h/km²/yr` };
}

/** Under the pressure value: where the fishing happens and over which years, e.g.
 *  "12.0% of it in protected areas · 2020–2024". Empty when there is nothing to add. */
export function pressureSub(r: IndicatorResult): string {
  const parts: string[] = [];
  if (typeof r.share_in_protected === "number") parts.push(`${pct(r.share_in_protected)} of it in protected areas`);
  if (typeof r.share_in_highly_protected === "number" && r.share_in_highly_protected > 0)
    parts.push(`${pct(r.share_in_highly_protected)} in fully/highly protected`);
  if (Array.isArray(r.window) && r.window.length === 2) parts.push(`${r.window[0]}–${r.window[1]}`);
  return parts.join(" · ");
}

// One decimal place everywhere — "2.0%", "2.5%", "100.0%" — except a tiny positive
// value, shown as "<0.1%" so it never reads as a flat 0.0%.
export function pct(v: number): string {
  const p = v * 100;
  if (p > 0 && p < 0.1) return "<0.1%";
  return `${p.toFixed(1)}%`;
}

export const km2 = (v: number | null | undefined) =>
  v === null || v === undefined ? "—" : `${Math.round(v).toLocaleString("en-GB")} km²`;

export const count = (v: number | null | undefined) =>
  v === null || v === undefined ? "—" : v.toLocaleString("en-GB");

export function date(iso: string | null | undefined): string {
  if (!iso) return "—";
  const d = new Date(`${iso.slice(0, 10)}T00:00:00Z`);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
}

/**
 * When an unreleased dataset arrives, from its release_date: "5 Dec 2026" ("5 Dec" with short).
 * Once that date has passed and the release still lists it as upcoming, say so instead of
 * showing a past date as if it were still ahead: "was due 28 Nov 2026".
 */
export function arrivalText(iso: string | null | undefined, opts: { short?: boolean; today?: Date } = {}): string {
  if (!iso) return "date not announced";
  const d = new Date(`${iso.slice(0, 10)}T00:00:00Z`);
  if (Number.isNaN(d.getTime())) return iso;
  const text = opts.short
    ? d.toLocaleDateString("en-GB", { day: "numeric", month: "short", timeZone: "UTC" })
    : date(iso);
  const today = (opts.today ?? new Date()).toISOString().slice(0, 10);
  return iso.slice(0, 10) < today ? `was due ${text}` : text;
}

/** "EBSA", "EBSA and IMMA", "EBSA, IMMA and KBA". */
export function listAnd(items: string[]): string {
  return items.length <= 1 ? (items[0] ?? "") : `${items.slice(0, -1).join(", ")} and ${items[items.length - 1]}`;
}

export const KIND_LABELS: Record<string, string> = {
  country: "Country",
  eez: "EEZ",
  iho: "Sea (IHO)",
  region: "Region",
  subregion: "Sub-region",
  highseas: "High seas",
};
export const kindLabel = (k: string) => KIND_LABELS[k] ?? k;

/** "MPAs 9.7% · OECMs 0.3%" under % protected (WWF: report MPAs and OECMs apart), or "". */
export function mpaOecmSub(r: { share_mpa?: number | null; share_oecm?: number | null } | undefined): string {
  if (!r || typeof r.share_mpa !== "number" || typeof r.share_oecm !== "number") return "";
  const p = (v: number) => `${(v * 100).toFixed(v > 0 && v < 0.001 ? 2 : 1)}%`;
  return `MPAs ${p(r.share_mpa)} · OECMs ${p(r.share_oecm)}`;
}

/** "Falkland / Malvinas Islands" from "Overlapping claim Falkland / Malvinas Islands: United Kingdom / Argentina". */
export const claimName = (eez: string) =>
  eez
    .replace(/^Overlapping claim:?\s*/, "")
    .replace(/:.*$/, "")
    .trim() || eez;

/** Plain note on disputed waters for a place's figures (WWF office hours: left out by default). */
export function disputedNote(excluded?: string[], included?: string[], includeAll?: boolean): string | null {
  const names = (l: string[]) => [...new Set(l.map(claimName))].join(", ");
  if (excluded?.length)
    return `Disputed waters left out: ${names(excluded)}. More than one country claims them, so no country is credited with them.`;
  if (included?.length && !includeAll)
    return "All of this place's waters are also claimed by another country; they count here and for the other claimant.";
  return null;
}

/** "Less protected 4.1% · no level yet 2.0%" (+ " · unresolved 0.3%" when there is some) under % highly/fully
 *  protected (MPAtlas groups, shares of the whole scope), or "". */
export function mpatlasGroupsSub(
  r:
    | { share_less_protected?: number | null; share_unassessed?: number | null; share_unresolved?: number | null }
    | undefined,
): string {
  if (!r || typeof r.share_less_protected !== "number" || typeof r.share_unassessed !== "number") return "";
  const p = (v: number) => `${(v * 100).toFixed(v > 0 && v < 0.001 ? 2 : 1)}%`;
  const base = `Less protected ${p(r.share_less_protected)} · no level yet ${p(r.share_unassessed)}`;
  // Unresolved (one shape, conflicting levels; never counted as strict) only where there is some.
  return typeof r.share_unresolved === "number" && r.share_unresolved > 0
    ? `${base} · unresolved ${p(r.share_unresolved)}`
    : base;
}

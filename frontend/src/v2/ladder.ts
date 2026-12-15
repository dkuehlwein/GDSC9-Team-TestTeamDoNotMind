// The protection ladder (scientific remediation 2026-12-15, work package 3): one stacked bar that
// splits a place's whole sea area by its best recorded protection, from the 10-cell `breakdown`
// of pct_highly_protected (GET /api/indicators, the same function for drawn areas). One
// denominator, the place's sea area, so the steps add up to 100% and the first step is the
// "strictly protected" figure itself. The browser only groups the API's cells and divides by
// their total; it never estimates a cell. Shown on the /map Summary, Methodology and the
// drawn-area panel. Pattern: docs/wiki/visual-identity.md "Charts" (protection ladder).
import { km2, share } from "./format";
import { h } from "./ui";

export interface StrictResultLike {
  value?: unknown;
  breakdown?: Record<string, number> | null;
  unresolved_km2?: number | null;
  unresolved_records?: number | null;
  denominator_km2?: number | null;
}

/** The seven steps, in order (best level first), with the API cells each one groups. The words
 *  are the team's (2026-12-15): never "unprotected" or "checked waters"; absence of a record is not
 *  proof that no protection exists. */
export const LADDER_STEPS: { id: string; label: string; cells: string[] }[] = [
  { id: "strict", label: "Fully or highly protected (MPAtlas)", cells: ["wdpa_s", "other_s"] },
  { id: "lower", label: "Designated, lower protection", cells: ["wdpa_l"] },
  { id: "unknown", label: "Designated, level unknown", cells: ["wdpa_u"] },
  { id: "nompatlas", label: "Designated, not in MPAtlas", cells: ["wdpa_n"] },
  { id: "mpatlasonly", label: "Other MPAtlas areas outside WDPA", cells: ["other_l", "other_u"] },
  { id: "unresolved", label: "Level unresolved (zones share one shape)", cells: ["wdpa_r", "other_r"] },
  { id: "none", label: "No protection recorded in either source", cells: ["other_n"] },
];

export interface LadderStep {
  id: string;
  label: string;
  km2: number;
  /** Share of the place's sea area (0–1). */
  share: number;
}

/** The steps with their km² and share of the sea area, or null when the API sent no breakdown
 *  (an older server) or the cells add up to nothing. */
export function ladderSteps(r: StrictResultLike | null | undefined): LadderStep[] | null {
  const b = r?.breakdown;
  if (!b) return null;
  const cell = (k: string) => (typeof b[k] === "number" && Number.isFinite(b[k]) ? Math.max(0, b[k]) : 0);
  const total = Object.keys(b).reduce((s, k) => s + cell(k), 0);
  if (total <= 0) return null;
  return LADDER_STEPS.map((st) => {
    const v = st.cells.reduce((s, k) => s + cell(k), 0);
    return { id: st.id, label: st.label, km2: v, share: v / total };
  });
}

/** "MPAtlas records 150,190 km² of strict protection WDPA does not contain yet (…)": the source
 *  difference, said plainly where other_s > 0 (Portugal: the Azores network, 2024). */
export function sourceDifference(r: StrictResultLike | null | undefined): string | null {
  const o = r?.breakdown?.other_s;
  if (typeof o !== "number" || o <= 0) return null;
  return `MPAtlas records ${km2(o)} of full or high protection that the WDPA does not contain yet: the two sources are compiled separately and do not list the same areas.`;
}

/** "4,316 km² (3 MPAtlas zones) could not be placed: …", where the level is unresolved. */
export function unresolvedNote(r: StrictResultLike | null | undefined): string | null {
  const u = r?.unresolved_km2;
  if (typeof u !== "number" || u <= 0) return null;
  const n = r?.unresolved_records ?? 0;
  return n > 0
    ? `${km2(u)} (${n} MPAtlas zone${n === 1 ? "" : "s"}) could not be placed: the zones share one shape but have conflicting levels, so this area is not counted as fully or highly protected.`
    : `${km2(u)} could not be placed: MPAtlas zones there share one shape but have conflicting levels, so this area is not counted as fully or highly protected.`;
}

/** The figure for a strict share that is never a bare 0% when area is unresolved:
 *  "0.0% confirmed · 4,316 km² unresolved". Null when nothing is unresolved. */
export function confirmedUnresolved(shareValue: number | null, unresolvedKm2: number): string | null {
  if (unresolvedKm2 <= 0 || shareValue === null) return null;
  return `${share(shareValue)} confirmed · ${km2(unresolvedKm2)} unresolved`;
}

/** The ladder card: heading, one stacked bar (100% = the sea area), a legend with each step's
 *  share and km², and the source-difference and unresolved notes. `compact` drops the km² column
 *  (Methodology). Null without a breakdown. */
const headId = (id?: string) => `${id ?? "ladder"}-h`;
export function protectionLadder(
  r: StrictResultLike | null | undefined,
  opts: { where?: string; compact?: boolean; id?: string } = {},
): HTMLElement | null {
  const steps = ladderSteps(r);
  if (!steps) return null;
  const where = opts.where ?? "this area";
  // The bar repeats the list below it for the eye; screen readers read the list.
  const barEl = h("div", { class: "ladder-bar", "aria-hidden": "true" });
  for (const s of steps)
    if (s.km2 > 0)
      barEl.append(
        h("span", {
          class: `ladder-seg ls-${s.id}`,
          style: `width:${(100 * s.share).toFixed(4)}%`,
          "data-step": s.id,
          "data-share": String(s.share),
        }),
      );
  const list = h("ul", {
    class: `ladder-list${opts.compact ? " is-compact" : ""}`,
    "aria-labelledby": headId(opts.id),
  });
  for (const s of steps)
    list.append(
      h(
        "li",
        { class: `ladder-row${s.km2 > 0 ? "" : " is-empty"}`, "data-step": s.id, "data-share": String(s.share) },
        h("i", { class: `ladder-key ls-${s.id}`, "aria-hidden": "true" }),
        h("span", { class: "ladder-label" }, s.label),
        h("span", { class: "ladder-value" }, share(s.share)),
        opts.compact ? null : h("span", { class: "ladder-km2 muted" }, km2(s.km2)),
      ),
    );
  const notes: [string, string | null][] = [
    ["source", sourceDifference(r)],
    ["unresolved", unresolvedNote(r)],
  ];
  return h(
    "div",
    { class: `ladder${opts.compact ? " is-compact" : ""}`, id: opts.id, "data-ladder": "" },
    h(
      "div",
      { class: "ladder-head" },
      h("h4", { id: headId(opts.id) }, "Protection ladder"),
      h("span", { class: "muted small" }, `All of ${where} = 100%, each spot once at its best recorded level`),
    ),
    barEl,
    list,
    ...notes.map(([kind, t]) => (t ? h("p", { class: "ladder-note muted small", "data-note": kind }, t) : null)),
  );
}

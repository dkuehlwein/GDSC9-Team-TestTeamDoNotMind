// Package 5: the place sentences of the progress chart (km² a year, never "N times faster").
import { describe, expect, it, vi } from "vitest";

vi.hoisted(() => {
  if (typeof globalThis.location === "undefined") {
    Object.defineProperty(globalThis, "location", {
      value: { origin: "https://example.org", pathname: "/map", search: "", hash: "" },
      configurable: true,
    });
  }
});

import type { ProgressPace, ProgressSeries } from "./api";
import { aboutKm2, placeSentences } from "./progress-chart";

const pace = (o: Partial<ProgressPace>): ProgressPace => ({
  from_year: 2020,
  to_year: 2025,
  per_year: 0.000188,
  projected_share: 0.046156,
  projected_year: 2030,
  needed_per_year: 0.063649,
  on_track: false,
  times_faster_needed: 337.84,
  per_year_km2: 325.0,
  needed_per_year_km2: 110031.2,
  remaining_km2: 440126.8,
  since_to_year_share: 0,
  since_to_year_km2: 0,
  ...o,
});
const series = (group: "protected" | "highly", today: number | null, p: ProgressPace | null): ProgressSeries => ({
  group,
  label: group,
  indicator: group,
  status: today === null ? "not_assessed" : "ok",
  today: today === null ? null : { share: today, km2: today * 1728718 },
  no_year_share: today === null ? null : 0,
  points: [],
  pace: p,
});

describe("progress chart, place sentences", () => {
  it("does not infer success from a missing pace or remaining area", () => {
    for (const p of [null, pace({ remaining_km2: undefined })]) {
      expect(placeSentences(series("protected", 0.045, p), undefined)[0]).toContain("25.5 points to 30%");
    }
    expect(placeSentences(series("protected", 0.3, null), undefined)[0]).toContain("at or above");
  });
  it("rounds km² a year to three significant figures", () => {
    expect(aboutKm2(325.0)).toBe("325 km²");
    expect(aboutKm2(110031.2)).toBe("110,000 km²");
    expect(aboutKm2(0)).toBe("0 km²");
  });

  it("Portugal-like: points and km² to 30%, the pace in km² a year, no ratio", () => {
    const strict = series(
      "highly",
      0.095091,
      pace({ per_year: 0, per_year_km2: 0, since_to_year_share: 0.093483, since_to_year_km2: 161605 }),
    );
    const out = placeSentences(series("protected", 0.045403, pace({})), strict);
    expect(out[0]).toBe("4.5% designated · 25.5 points (440,127 km²) to 30%.");
    expect(out[1]).toBe(
      "Recent growth (2020–2025) about 325 km² a year; 30% by 2030 would need about 110,000 km² a year.",
    );
    expect(out).toContain("Confirmed fully or highly protected: 9.5% today.");
    expect(out).toContain(
      "After 2025: +9.3 points confirmed fully or highly protected (161,605 km²), not in the recent pace.",
    );
    expect(out.join(" ")).not.toMatch(/times faster|×/);
  });

  it("no growth and strict not assessed say so, never 0", () => {
    const out = placeSentences(
      series("protected", 0.009436, pace({ per_year: 0, per_year_km2: 0 })),
      series("highly", null, null),
    );
    expect(out[1]).toMatch(/^No new designated area dated 2020–2025; 30% by 2030 would need about/);
    expect(out).toContain("Confirmed fully or highly protected: not assessed here.");
  });
});

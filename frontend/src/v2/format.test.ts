import { describe, expect, it } from "vitest";
import { byLayerId, LAYERS, LENSES, SHADE_IDS } from "./catalog";
import {
  briefValue,
  csvCell,
  fillNumbers,
  fishingRate,
  metricParts,
  csvRow,
  metricValue,
  percentileText,
  ringAreaKm2,
  statusLabel,
  wgiPos,
} from "./format";

describe("v2 formatting", () => {
  it("never shows a missing value as 0", () => {
    expect(metricValue({ value: null, unit: "share (0-1)", status: "not_applicable" })).toBe(
      statusLabel("not_applicable"),
    );
    expect(metricValue({ value: null, unit: "count", status: "available" })).toBe(statusLabel("not_assessed"));
    expect(metricValue({ value: null, unit: "count", status: "not_available_yet" })).not.toContain("0");
  });

  it("formats each unit in its own terms", () => {
    expect(metricValue({ value: 0.25, unit: "share (0-1)", status: "available" })).toMatch(/25/);
    expect(metricValue({ value: -0.42, unit: "estimate (about -2.5 to +2.5)", status: "available" })).toBe("−0.42");
    expect(metricValue({ value: 0.4, unit: "estimate (about -2.5 to +2.5)", status: "available" })).toBe("+0.40");
    expect(metricValue({ value: 71, unit: "score (0-100)", status: "available" })).toBe("71 / 100");
    expect(metricValue({ value: 1, unit: "1 = yes, 0 = no", status: "available" })).toBe("Yes");
  });

  it("rounds fishing and writes units the same in every tab", () => {
    expect(fishingRate(0.1648)).toBe("0.16 h/km²/yr");
    expect(fishingRate(0.004)).toBe("<0.01 h/km²/yr");
    expect(metricValue({ value: 0.1648, unit: "hours/km2/year", status: "available" })).toBe("0.16 h/km²/yr");
    // A long unit leaves the value short and goes to the muted line, as km² (never km2).
    expect(metricParts({ value: 11241, unit: "AIS positions per km2 per year", status: "available" })).toEqual({
      value: "11,241",
      unit: "AIS positions per km² per year",
    });
    expect(metricParts({ value: 0.5, unit: "share (0-1)", status: "available" })).toEqual({
      value: "50.0%",
      unit: null,
    });
    expect(metricParts({ value: null, unit: "km2", status: "not_assessed" }).unit).toBeNull();
  });

  it("explains percentiles and places WGI on its scale", () => {
    expect(percentileText({ percentile: 62.4, n_ranked: 180, direction: "higher_is_better" })).toBe(
      "Higher than 62% of 180 ranked places",
    );
    expect(percentileText({ percentile: null, n_ranked: null, direction: "neutral" })).toBe("");
    expect(wgiPos(-2.5)).toBe(0);
    expect(wgiPos(0)).toBe(50);
    expect(wgiPos(9)).toBe(100);
  });

  it("guards CSV cells against formula injection and quotes commas", () => {
    expect(csvCell("=HYPERLINK(1)")).toBe("'=HYPERLINK(1)");
    expect(csvCell(-3)).toBe("-3");
    expect(csvCell(null)).toBe("");
    expect(csvRow(["a,b", 'say "hi"'])).toBe('"a,b","say ""hi"""');
  });

  it("measures a 1°x1° square at the equator as about 12,300 km²", () => {
    const a = ringAreaKm2([
      [0, 0],
      [1, 0],
      [1, 1],
      [0, 1],
      [0, 0],
    ]);
    expect(a).toBeGreaterThan(12000);
    expect(a).toBeLessThan(12500);
  });
});

describe("v2 catalogue", () => {
  it("has unique layer ids and lenses that point at real layers", () => {
    expect(new Set(LAYERS.map((l) => l.id)).size).toBe(LAYERS.length);
    for (const lens of LENSES) for (const id of lens.layers) expect(byLayerId.has(id), `${lens.id}: ${id}`).toBe(true);
  });
  it("has no composite score layer and shade layers are country measures", () => {
    expect(LAYERS.some((l) => /composite|score_total/i.test(l.id))).toBe(false);
    for (const id of SHADE_IDS) expect(byLayerId.get(id)?.source.type).toBe("shade");
  });
});

describe("research brief numbers", () => {
  const nums = [
    { id: "p", value: 0.558377, unit: "share" },
    { id: "a", value: 67053.7, unit: "km2" },
    { id: "h", value: 100122, unit: "hours_per_year" },
    { id: "z", value: 0, unit: "share" },
  ];
  it("formats each unit", () => {
    expect(briefValue(nums[0])).toBe("55.8%");
    expect(briefValue(nums[1])).toBe("67,054 km²");
    expect(briefValue(nums[2])).toBe("100,122 hours a year");
    expect(briefValue({ value: null, unit: "share" })).toBe("not available");
  });
  it("fills {num:id} and leaves unknown ids visible", () => {
    expect(fillNumbers("{num:p} of {num:a}; {num:z}; {num:x}", nums)).toBe("55.8% of 67,054 km²; 0.0%; {num:x}");
  });
});

describe("strict protection (one denominator, 2026-12-15)", () => {
  it("names the whole area, the known-level share, the unresolved km² and MPAtlas-only strict area", async () => {
    const { strictShares, strictSentences } = await import("./format");
    const full = strictShares({ value: 0.05, numerator_km2: 50, data_coverage: 1 }, 1000);
    expect(full.share).toBe(0.05);
    expect(strictSentences(full, "this area")).toEqual([
      "Fully or highly protected zones (MPAtlas), as a share of all of this area.",
    ]);
    const s = strictShares(
      {
        value: 0.0219,
        numerator_km2: 125,
        data_coverage: 0.4,
        unresolved_km2: 4602.3,
        breakdown: { other_s: 157987 },
      },
      5700,
    );
    const out = strictSentences(s);
    expect(out[0]).toBe(
      "Share of all of the ocean. MPAtlas gives a level for 40.0% of its recorded protection; the rest is not confirmed.",
    );
    expect(out[1]).toMatch(/^4,602 km² could not be placed/);
    expect(out[2]).toBe("MPAtlas records 157,987 km² of strict protection that the WDPA does not contain.");
    expect(out.join(" ")).not.toMatch(/checked/);
    // not_assessed: no level known, never an unqualified 0
    expect(strictSentences(strictShares({ value: null, data_coverage: 0 }, 100), "this area")[0]).toBe(
      "No MPAtlas level is known for the protection recorded in this area.",
    );
  });
});

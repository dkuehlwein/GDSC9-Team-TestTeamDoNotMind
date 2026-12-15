// The protection ladder (ladder.ts): the 10 API cells grouped into 7 steps that add up to the
// whole sea area, with the source-difference and unresolved notes. Cells are made up here (not
// a release's numbers): the shape of the contract is what is tested.
import { describe, expect, it } from "vitest";
import { confirmedUnresolved, LADDER_STEPS, ladderSteps, sourceDifference, unresolvedNote } from "./ladder";

const cells = (o: Partial<Record<string, number>>) => ({
  wdpa_s: 0,
  wdpa_r: 0,
  wdpa_l: 0,
  wdpa_u: 0,
  wdpa_n: 0,
  other_s: 0,
  other_r: 0,
  other_l: 0,
  other_u: 0,
  other_n: 0,
  ...o,
});

describe("v2/ladder", () => {
  it("groups every API cell exactly once", () => {
    const all = LADDER_STEPS.flatMap((s) => s.cells).sort();
    expect(all).toEqual(Object.keys(cells({})).sort());
  });

  it("steps add up to 100% of the sea area and strict is s inside plus outside WDPA", () => {
    const b = cells({ wdpa_s: 10, other_s: 30, wdpa_l: 20, wdpa_u: 5, wdpa_n: 5, other_l: 10, wdpa_r: 0, other_n: 20 });
    const steps = ladderSteps({ breakdown: b })!;
    expect(steps.map((s) => s.id)).toEqual([
      "strict",
      "lower",
      "unknown",
      "nompatlas",
      "mpatlasonly",
      "unresolved",
      "none",
    ]);
    expect(steps.reduce((t, s) => t + s.share, 0)).toBeCloseTo(1, 9);
    expect(steps[0].share).toBeCloseTo(0.4, 9);
    expect(steps.find((s) => s.id === "mpatlasonly")!.km2).toBe(10);
  });

  it("is null without a breakdown (older server) or an empty one", () => {
    expect(ladderSteps({ value: 0.1 })).toBeNull();
    expect(ladderSteps({ breakdown: cells({}) })).toBeNull();
  });

  it("says the source difference only where MPAtlas has strict area outside WDPA", () => {
    expect(sourceDifference({ breakdown: cells({ other_s: 0 }) })).toBeNull();
    expect(sourceDifference({ breakdown: cells({ other_s: 150190 }) })).toMatch(
      /^MPAtlas records 150,190 km² of full or high protection that the WDPA does not contain yet/,
    );
  });

  it("never shows a bare 0% where area is unresolved", () => {
    expect(confirmedUnresolved(0, 4316.251)).toBe("0.0% confirmed · 4,316 km² unresolved");
    expect(confirmedUnresolved(0, 0)).toBeNull();
    expect(unresolvedNote({ unresolved_km2: 4316.251, unresolved_records: 3 })).toMatch(
      /^4,316 km² \(3 MPAtlas zones\) could not be placed/,
    );
    expect(unresolvedNote({ unresolved_km2: 0 })).toBeNull();
  });
});

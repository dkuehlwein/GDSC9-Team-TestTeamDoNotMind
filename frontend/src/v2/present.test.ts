import { describe, expect, it, vi } from "vitest";

vi.hoisted(() => {
  if (typeof globalThis.location === "undefined") {
    Object.defineProperty(globalThis, "location", {
      value: { origin: "https://example.org", pathname: "/map", search: "", hash: "" },
      configurable: true,
    });
  }
});

import { CURATED_STORY, snapshotCurrentView, viewUrlFor } from "./present";
import { DEFAULT_STATE } from "./urlstate";

describe("v2/present", () => {
  it("curated story has valid stops with titles, notes, and layers", () => {
    expect(CURATED_STORY.length).toBeGreaterThanOrEqual(4);
    for (const stop of CURATED_STORY) {
      expect(stop.title.trim().length).toBeGreaterThan(0);
      expect(stop.note.trim().length).toBeGreaterThan(0);
      expect(stop.layers.length).toBeGreaterThan(0);
    }
  });

  it("snapshots current view state cleanly with fallback title", () => {
    const snap = snapshotCurrentView(
      "  ",
      " Board note ",
      {
        ...DEFAULT_STATE,
        page: "map",
        place: "country:SYC",
        layers: ["wdpa-mpa", "kba"],
        opacity: { kba: 60 },
      },
      [55.45, -4.62, 5.5],
    );
    expect(snap.title).toBe("Saved map view");
    expect(snap.note).toBe("Board note");
    expect(snap.place).toBe("country:SYC");
    expect(snap.layers).toEqual(["wdpa-mpa", "kba"]);
    expect(snap.opacity).toEqual({ kba: 60 });
    expect(snap.at).toEqual([55.45, -4.62, 5.5]);
  });

  it("serializes a saved view into a shareable /map URL", () => {
    const url = viewUrlFor(CURATED_STORY[2]);
    expect(url).toContain("/map?");
    expect(url).toContain("place=country:SYC");
    expect(url).toContain("layers=wdpa-mpa,mpatlas,kba");
  });
});

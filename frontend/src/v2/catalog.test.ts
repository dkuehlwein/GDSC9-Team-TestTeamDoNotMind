import { afterEach, describe, expect, it } from "vitest";
import { COLORS, setPalette } from "../layers";
import { byLayerId, LENSES } from "./catalog";

describe("v2 layer colours (UX review 2026-12-14)", () => {
  afterEach(() => setPalette("default"));

  it("shark & ray areas no longer share the OECM teal, in either palette", () => {
    const isra = byLayerId.get("isra")!;
    for (const p of ["default", "cb"] as const) {
      setPalette(p);
      expect(isra.color().toLowerCase(), p).not.toBe(COLORS.oecm.toLowerCase());
      expect(isra.color().toLowerCase(), p).not.toBe(COLORS.gap.toLowerCase());
    }
  });

  it("the gaps quick view draws the wildlife areas as outlines (their fill fades in map.ts)", () => {
    const gaps = LENSES.find((l) => l.id === "gaps")!;
    expect(gaps.layers[0]).toBe("gaps");
    for (const id of ["ebsa", "imma", "kba", "isra"]) expect(gaps.opacity?.[id]).toBe(70);
  });
});

import { readFileSync } from "node:fs";
import { featureFilter } from "@maplibre/maplibre-gl-style-spec";
import type { ExpressionSpecification } from "maplibre-gl";
import { describe, expect, it } from "vitest";
import {
  categoryOf,
  GAP_MAX_SHARE,
  gapExpr,
  gapLayers,
  gapTypesForLayers,
  isGapShare,
  matchesLayerName,
  overlapAllExpr,
  overlapCountExpr,
  overlapOpacity,
  shortName,
  styleFor,
} from "./layers";
import type { Dataset } from "./types";

const ds = (dataset_id: string, extra: Partial<Dataset> = {}): Dataset => ({
  dataset_id,
  title: dataset_id,
  status: "available",
  ...extra,
});

/** Evaluate a map filter the way MapLibre does, against one feature's properties. */
const matches = (expr: ExpressionSpecification, properties: Record<string, unknown>) =>
  featureFilter(expr, "layers[0].filter").filter({ zoom: 4 }, { type: 3, properties } as never);

describe("gap rule", () => {
  it("matches the backend's GAP_MAX_SHARE", () => {
    const py = readFileSync(new URL("../../ocean_core/release.py", import.meta.url), "utf8");
    const m = py.match(/^GAP_MAX_SHARE\s*=\s*([0-9.e-]+)/m);
    expect(m).not.toBeNull();
    expect(Number(m![1])).toBe(GAP_MAX_SHARE);
  });

  it("isGapShare: under the share is a gap, at or over it is not", () => {
    expect(isGapShare(0)).toBe(true);
    expect(isGapShare(0.0009)).toBe(true);
    expect(isGapShare(GAP_MAX_SHARE)).toBe(false);
    expect(isGapShare(0.5)).toBe(false);
    expect(isGapShare("0.0002")).toBe(true);
    expect(isGapShare(0.2, undefined, 0.3)).toBe(true);
    expect(isGapShare(0.3, undefined, 0.3)).toBe(false);
  });

  it("isGapShare: without a share, falls back to the is_gap flag", () => {
    expect(isGapShare(undefined, true)).toBe(true);
    expect(isGapShare(null, "true")).toBe(true);
    expect(isGapShare("", 1)).toBe(true);
    expect(isGapShare(undefined, false)).toBe(false);
    expect(isGapShare(undefined)).toBe(false);
    // A real share wins over the flag.
    expect(isGapShare(0.4, true)).toBe(false);
  });

  it("gapExpr filters tiles by protected_share like isGapShare", () => {
    const official = gapExpr(GAP_MAX_SHARE);
    expect(matches(official, { protected_share: 0 })).toBe(true);
    expect(matches(official, { protected_share: 0.0005 })).toBe(true);
    expect(matches(official, { protected_share: 0.001 })).toBe(false);
    expect(matches(official, { protected_share: 0.6 })).toBe(false);
    const strict = gapExpr(0.3);
    expect(matches(strict, { protected_share: 0.2 })).toBe(true);
    expect(matches(strict, { protected_share: 0.3 })).toBe(false);
  });

  it("gapExpr uses is_gap only for the official rule", () => {
    expect(matches(gapExpr(GAP_MAX_SHARE), { is_gap: true })).toBe(true);
    expect(matches(gapExpr(GAP_MAX_SHARE), { is_gap: false })).toBe(false);
    // is_gap was computed with the official rule, so a stricter rule cannot reuse it.
    expect(matches(gapExpr(0.3), { is_gap: true })).toBe(false);
  });

  it("gapLayers start hidden (filter matches nothing until a view sets one)", () => {
    const [fill, line] = gapLayers("ebsa", "src", "ebsa");
    expect(fill.id).toBe("gap-ebsa-fill");
    expect(line.id).toBe("gap-ebsa-line");
    expect(matches((fill as { filter: ExpressionSpecification }).filter, { protected_share: 0 })).toBe(false);
  });
});

describe("overlap filters", () => {
  it("overlapCountExpr counts dataset flags", () => {
    const two = overlapCountExpr(["ebsa", "imma", "kba"]);
    expect(matches(two, { ebsa: 1 })).toBe(false);
    expect(matches(two, { ebsa: 1, imma: 1 })).toBe(true);
    expect(matches(overlapCountExpr(["ebsa", "imma", "kba"], 3), { ebsa: 1, imma: 1 })).toBe(false);
    expect(matches(overlapCountExpr(["ebsa"], 1), { ebsa: 1 })).toBe(true);
    expect(matches(overlapCountExpr([]), { ebsa: 1, imma: 1 })).toBe(false);
  });

  it("overlapAllExpr needs a flag from every group", () => {
    const expr = overlapAllExpr([["wdpa-mpa", "wdpa-oecm"], ["ebsa"]]);
    expect(matches(expr, { "wdpa-oecm": 1, ebsa: 1 })).toBe(true);
    expect(matches(expr, { "wdpa-mpa": 1, "wdpa-oecm": 1 })).toBe(false);
    expect(matches(overlapAllExpr([["ebsa"]]), { ebsa: 1 })).toBe(false);
  });

  it("overlapOpacity is flat below three types", () => {
    expect(overlapOpacity(["ebsa", "imma"])).toBe(0.6);
    expect(Array.isArray(overlapOpacity(["ebsa", "imma", "kba"]))).toBe(true);
  });
});

describe("dataset styles", () => {
  it("known datasets keep their short names and categories", () => {
    expect(shortName(ds("wdpa-mpa"))).toBe("MPA");
    expect(shortName(ds("ebsa"))).toBe("EBSA");
    expect(shortName(ds("gfw"))).toBe("GFW");
    expect(categoryOf(ds("mpatlas"))).toBe("protected");
    expect(categoryOf(ds("imma"))).toBe("important");
  });

  it("the backend's short_name and category win", () => {
    expect(shortName(ds("ebsa", { short_name: "EBSAs" }))).toBe("EBSAs");
    expect(categoryOf(ds("ebsa", { category: "other" }))).toBe("other");
  });

  it("unknown datasets get a category from their id and a generic style", () => {
    expect(categoryOf(ds("isra"))).toBe("important");
    expect(categoryOf(ds("gfw-fishing-effort"))).toBe("pressure");
    expect(categoryOf(ds("something-else"))).toBe("other");
    expect(categoryOf(ds("eez", { category: "reference" as never }))).toBe("other");
    expect(shortName(ds("isra"))).toBe("ISRA");
    const s = styleFor(ds("gfw-fishing-effort"));
    expect(s.category).toBe("pressure");
    expect(s.legend).toEqual([{ color: expect.stringMatching(/^#[0-9a-f]{6}$/), label: "GFW-FISHING-EFFORT" }]);
    expect(s.layers("src", undefined).map((l) => l.id)).toEqual([
      "ds-gfw-fishing-effort-fill",
      "ds-gfw-fishing-effort-line",
    ]);
  });

  it("an unknown important dataset is not drawn in the gap orange", () => {
    const s = styleFor(ds("isra"));
    expect(s.category).toBe("important");
    expect(s.legend[0].color).not.toBe("#e2562b");
  });

  it("the MPA style draws proposed sites in their own colour", () => {
    const [fill] = styleFor(ds("wdpa-mpa")).layers("src", "wdpa-mpa");
    expect(fill.id).toBe("ds-wdpa-mpa-fill");
    expect((fill as { "source-layer"?: string })["source-layer"]).toBe("wdpa-mpa");
    expect(JSON.stringify((fill as { paint: object }).paint)).toContain("proposed");
  });

  it("styleFor returns the same object for the same dataset", () => {
    expect(styleFor(ds("kba"))).toBe(styleFor(ds("kba")));
  });
});

describe("matchesLayerName (?layers= and chat set_filters)", () => {
  it("matches the dataset id, a layer id or the short name, in any case", () => {
    const ebsa = ds("ebsa", { layers: ["ebsa-areas"] });
    for (const name of ["ebsa", "EBSA", " Ebsa ", "ebsa-areas", "EBSA-AREAS"])
      expect(matchesLayerName(ebsa, name)).toBe(true);
    expect(matchesLayerName(ds("wdpa-mpa"), "MPA")).toBe(true);
    expect(matchesLayerName(ds("wdpa-mpa"), "Wdpa-MPA")).toBe(true);
  });
  it("does not match other names or an empty one", () => {
    expect(matchesLayerName(ds("wdpa-mpa"), "oecm")).toBe(false);
    expect(matchesLayerName(ds("wdpa-mpa"), "mp")).toBe(false);
    expect(matchesLayerName(ds("wdpa-mpa"), "")).toBe(false);
    expect(matchesLayerName(ds("wdpa-mpa"), "  ")).toBe(false);
  });
});

describe("fishing pressure style (ADR 0006)", () => {
  const fill = () => {
    const [layer, ...rest] = styleFor(ds("gfw", { category: "pressure" })).layers("src-gfw", "gfw");
    expect(rest).toEqual([]); // fill only: no grid of cell outlines
    return layer as { id: string; paint: { "fill-color": ExpressionSpecification } };
  };
  it("is a pressure layer with four levels and the GFW attribution", () => {
    const st = styleFor(ds("gfw", { category: "pressure" }));
    expect(st.category).toBe("pressure");
    expect(st.legend.map((l) => l.label)).toEqual([
      "Low fishing",
      "Medium fishing",
      "High fishing",
      "Very high fishing",
    ]);
    expect(fill().id).toBe("ds-gfw-fill");
  });
  it("colours each cell by its tile level lv", () => {
    const expr = fill().paint["fill-color"] as unknown[];
    const colours = styleFor(ds("gfw", { category: "pressure" })).legend.map((l) => l.color);
    // match on lv: 1, 2, 3 and the default (0, low)
    expect([expr[3], expr[5], expr[7], expr[8]]).toEqual([colours[1], colours[2], colours[3], colours[0]]);
  });
});

describe("gapTypesForLayers (eval 2026-12-07b map-important-area-type-selector t3)", () => {
  const imp = ["ebsa", "imma", "kba", "isra"];
  const set = (...x: string[]) => new Set(x);
  it("unticking a shown type takes it out of the gap count", () => {
    expect(gapTypesForLayers(imp, null, set("ebsa", "imma"), set("imma"))).toEqual(set("imma", "kba", "isra"));
  });
  it("ticking never narrows the count, and puts a type back that was out", () => {
    expect(gapTypesForLayers(imp, null, set("wdpa-mpa"), set("wdpa-mpa", "ebsa"))).toBeUndefined();
    expect(gapTypesForLayers(imp, set("imma", "kba", "isra"), set(), set("ebsa"))).toBeNull();
  });
  it("leaves the count alone for other layers, and never counts no type", () => {
    expect(gapTypesForLayers(imp, null, set("wdpa-mpa", "ebsa"), set("ebsa"))).toBeUndefined();
    expect(gapTypesForLayers(imp, set("ebsa"), set("ebsa"), set())).toBeUndefined();
  });
});

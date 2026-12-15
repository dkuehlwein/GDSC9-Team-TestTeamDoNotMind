import { describe, expect, it } from "vitest";
import {
  choosesLayers,
  DEFAULT_STATE,
  MAP_DEFAULT_LAYERS,
  moveLayer,
  parseSiteParam,
  parseState,
  pathForPage,
  serializeState,
  serializeUrl,
  siteKey,
  withLayer,
} from "./urlstate";

describe("v2 URL state (real routes)", () => {
  it("parses real paths and legacy ?page= links", () => {
    expect(parseState("", "/")).toMatchObject({ page: "home" });
    expect(parseState("", "/map")).toMatchObject({ page: "map" });
    expect(parseState("", "/plan")).toMatchObject({ page: "plan" });
    expect(parseState("", "/research")).toMatchObject({ page: "research" });
    expect(parseState("", "/data")).toMatchObject({ page: "data" });

    const s = parseState(
      "?page=priorities&place=eez:8325&layers=gaps,seamounts&lens=mining&tab=context&at=178,-17,4.5&site=seamounts:S1&opacity=gaps:40&mode=overlap&view=ecosystems",
    );
    expect(s).toMatchObject({
      page: "plan",
      place: "eez:8325",
      layers: ["gaps", "seamounts"],
      lens: "mining",
      tab: "context",
      at: [178, -17, 4.5],
      site: "seamounts:S1",
      opacity: { gaps: 40 },
      mode: "overlap",
      view: "ecosystems",
    });
    expect(parseState("?page=nope&tab=bad&at=1,2", "/map")).toMatchObject({ page: "map", tab: "summary", at: null });
  });

  it("round-trips and keeps ':' and ',' readable", () => {
    const s = {
      ...DEFAULT_STATE,
      page: "map" as const,
      place: "eez:8325",
      layers: ["gaps", "wdpa-mpa"],
      opacity: { gaps: 55, other: 20 },
    };
    const q = serializeState(s);
    expect(q).toBe("?place=eez:8325&layers=gaps,wdpa-mpa&opacity=gaps:55");
    expect(serializeUrl(s)).toBe("/map?place=eez:8325&layers=gaps,wdpa-mpa&opacity=gaps:55");
    expect(parseState(q, "/map")).toMatchObject({
      place: "eez:8325",
      layers: ["gaps", "wdpa-mpa"],
      opacity: { gaps: 55 },
    });
    expect(serializeState(DEFAULT_STATE)).toBe("");
    expect(pathForPage("home")).toBe("/");
  });

  it("keeps an open research brief on /research only", () => {
    expect(serializeUrl({ ...DEFAULT_STATE, page: "research", view: "brief:seychelles" })).toBe(
      "/research?brief=seychelles",
    );
    expect(serializeState({ ...DEFAULT_STATE, page: "map", view: "brief:seychelles" })).toBe("?layers=");
    expect(parseState("?brief=seychelles", "/research").view).toBe("brief:seychelles");
    expect(parseState("?page=agents&view=brief:seychelles").view).toBe("brief:seychelles");
  });

  it("keeps a deliberately empty map apart from a map with no layer choice (UX review 2026-12-14)", () => {
    const empty = { ...DEFAULT_STATE, page: "map" as const, layers: [] };
    const q = serializeState(empty);
    expect(q).toBe("?layers=");
    expect(choosesLayers(q)).toBe(true);
    expect(parseState(q, "/map").layers).toEqual([]);
    // A bare /map, a place link or a camera chooses no layers: the default may apply.
    expect(choosesLayers("")).toBe(false);
    expect(choosesLayers("?place=country:PRT&at=1,2,3")).toBe(false);
    expect(choosesLayers("?lens=mining")).toBe(true);
    expect(choosesLayers("?case=fiji")).toBe(true);
    // Other pages never carry layers.
    expect(serializeState({ ...DEFAULT_STATE, page: "plan" })).toBe("");
    expect(MAP_DEFAULT_LAYERS).toEqual(["gaps", "wdpa-mpa", "wdpa-oecm"]);
  });

  it("clamps opacity and drops duplicate layers", () => {
    const s = parseState("?layers=a,a,b&opacity=a:0,b:500", "/map");
    expect(s.layers).toEqual(["a", "b"]);
    expect(s.opacity).toEqual({ a: 10, b: 100 });
  });

  it("puts a new layer on top and keeps exclusive layers one at a time", () => {
    const ex = new Set(["shade-wgi", "shade-iuu"]);
    expect(withLayer(["gaps"], "seamounts", ex)).toEqual(["seamounts", "gaps"]);
    expect(withLayer(["shade-wgi", "gaps"], "shade-iuu", ex)).toEqual(["shade-iuu", "gaps"]);
  });

  it("keeps the 30×30 shortlist and its scope (scope only with a shortlist)", () => {
    const s = parseState("?short=ebsa:WC_13,imma:X,ebsa:WC_13&scope=country:AUS", "/plan");
    expect(s.short).toEqual(["ebsa:WC_13", "imma:X"]);
    expect(s.scope).toBe("country:AUS");
    expect(serializeUrl(s)).toBe("/plan?short=ebsa:WC_13,imma:X&scope=country:AUS");
    expect(serializeUrl({ ...s, short: [] })).toBe("/plan");
    const many = Array.from({ length: 40 }, (_, i) => `kba:${i}`).join(",");
    expect(parseState(`?short=${many}`, "/plan").short).toHaveLength(25);
  });

  it("keeps the #fragment only where it means something: /data tabs and /methods sections (PT-4.1)", () => {
    expect(serializeUrl({ ...DEFAULT_STATE, page: "methods" }, "#m-strict")).toBe("/methods#m-strict");
    expect(serializeUrl({ ...DEFAULT_STATE, page: "data" }, "#api")).toBe("/data#api");
    expect(serializeUrl({ ...DEFAULT_STATE, page: "map" }, "#m-strict")).toBe("/map?layers=");
  });

  it("moves layers within bounds", () => {
    expect(moveLayer(["a", "b", "c"], "b", -1)).toEqual(["b", "a", "c"]);
    expect(moveLayer(["a", "b"], "a", -1)).toEqual(["a", "b"]);
  });
});

describe("site keys (?site=)", () => {
  it("keys a map feature by its layer so the site can be looked up", () => {
    expect(siteKey("ebsa", "ebsa:WC_13")).toBe("ebsa:WC_13");
    expect(siteKey("kba", "48")).toBe("kba:48");
    // WDPA tiles carry "wdpa:<id>" for MPAs and OECMs alike (2026-12-13: the Saguenay marine
    // park opened the Canadian EEZ because "wdpa:555637887" was not a known site key).
    expect(siteKey("wdpa-mpa", "wdpa:555637887")).toBe("wdpa-mpa:555637887");
    expect(siteKey("wdpa-oecm", "wdpa:68005")).toBe("wdpa-oecm:68005");
    expect(siteKey("seamounts", "seamount:12")).toBe("seamount:12");
    expect(siteKey("kba", undefined)).toBeNull();
  });
  it("every key siteKey makes for a clickable layer parses back", () => {
    for (const [ds, id] of [
      ["ebsa", "ebsa:WC_13"],
      ["imma", "imma:08NEATLO232424IMMA"],
      ["kba", "kba:48"],
      ["isra", "isra:ISRA1ATA0711"],
      ["wdpa-mpa", "wdpa:555637887"],
      ["wdpa-oecm", "wdpa:68005"],
      ["seamounts", "seamount:12"],
      ["vents", "vent:3"],
    ]) {
      const p = parseSiteParam(siteKey(ds, id));
      expect(p, `${ds} ${id}`).not.toBeNull();
      expect(p!.dataset).toBe(ds);
    }
    expect(parseSiteParam("wdpa-mpa:555637887")).toMatchObject({ dataset: "wdpa-mpa", id: "555637887" });
  });
});

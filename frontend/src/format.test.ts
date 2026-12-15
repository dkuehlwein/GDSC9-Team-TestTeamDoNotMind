import { describe, expect, it } from "vitest";
import {
  arrivalText,
  caveatText,
  count,
  date,
  indicatorValue,
  kindLabel,
  km2,
  listAnd,
  pct,
  pressureSub,
  statusText,
} from "./format";

describe("pct", () => {
  it("shows one decimal place", () => {
    expect(pct(0.02)).toBe("2.0%");
    expect(pct(0.025)).toBe("2.5%");
    expect(pct(1)).toBe("100.0%");
    expect(pct(0)).toBe("0.0%");
  });
  it("shows a tiny positive share as <0.1%, never 0.0%", () => {
    expect(pct(0.0000001)).toBe("<0.1%");
    expect(pct(0.000999)).toBe("<0.1%");
    expect(pct(0.001)).toBe("0.1%");
  });
});

describe("km2 and count", () => {
  it("round and group with en-GB separators", () => {
    expect(km2(1234567.6)).toBe("1,234,568 km²");
    expect(count(12345)).toBe("12,345");
  });
  it("show a dash for missing values, not 0", () => {
    expect(km2(null)).toBe("—");
    expect(km2(undefined)).toBe("—");
    expect(count(null)).toBe("—");
    expect(km2(0)).toBe("0 km²");
  });
});

describe("date", () => {
  it("formats an ISO date or timestamp in UTC", () => {
    expect(date("2026-12-05")).toBe("5 Dec 2026");
    expect(date("2026-12-05T23:30:00-05:00")).toBe("5 Dec 2026");
  });
  it("passes through text it cannot parse and dashes empty values", () => {
    expect(date("soon")).toBe("soon");
    expect(date(null)).toBe("—");
    expect(date("")).toBe("—");
  });
});

describe("statusText and indicatorValue", () => {
  it("names known statuses and humanises unknown ones", () => {
    expect(statusText("not_assessed")).toBe("Not assessed");
    expect(statusText("not_available_yet")).toBe("Not available yet");
    expect(statusText("ok")).toBe("");
    expect(statusText("waiting_for_data")).toBe("Waiting for data");
    expect(statusText("")).toBe("No data");
  });
  it("shows the status for a null value, never 0", () => {
    expect(indicatorValue({ indicator: "pct_protected", value: null, status: "not_assessed" })).toBe("Not assessed");
    expect(indicatorValue({ indicator: "pct_protected", value: null, status: "ok" })).toBe("No data");
    expect(indicatorValue({ indicator: "pct_protected", value: Number.NaN, status: "ok" })).toBe("No data");
  });
  it("formats shares as percentages, pressure levels and strings as they are", () => {
    expect(indicatorValue({ indicator: "pct_protected", value: 0.0812, status: "ok" })).toBe("8.1%");
    expect(indicatorValue({ indicator: "pressure_level", value: 3, status: "ok" })).toBe("3.00 h/km²/yr");
    expect(indicatorValue({ indicator: "pressure_level", value: 1.234, level: "very_high", status: "ok" })).toBe(
      "Very high · 1.23 h/km²/yr",
    );
    expect(indicatorValue({ indicator: "pressure_level", value: 0.004, level: "low", status: "ok" })).toBe(
      "Low · <0.01 h/km²/yr",
    );
    expect(indicatorValue({ indicator: "pressure_level", value: "high", status: "ok" })).toBe("High");
  });
});

describe("labels", () => {
  it("fall back to readable text for unknown codes", () => {
    expect(caveatText("indicative_only")).toMatch(/^Findings are indicative only/);
    expect(caveatText("some_new_caveat")).toBe("some new caveat");
    expect(kindLabel("eez")).toBe("EEZ");
    expect(kindLabel("lagoon")).toBe("lagoon");
  });
});

describe("pressureSub", () => {
  it("names the protected shares and the years", () => {
    expect(
      pressureSub({
        indicator: "pressure_level",
        value: 1,
        status: "ok",
        share_in_protected: 0.12,
        share_in_highly_protected: 0.004,
        window: [2020, 2024],
      }),
    ).toBe("12.0% of it in protected areas · 0.4% in fully/highly protected · 2020–2024");
  });
  it("leaves out what is missing or zero", () => {
    expect(pressureSub({ indicator: "pressure_level", value: 0, status: "ok", share_in_highly_protected: 0 })).toBe("");
  });
});

describe("pressureParts", () => {
  it("splits the level word from the number, so the card can show the level as a pill", async () => {
    const { pressureParts } = await import("./format");
    expect(pressureParts({ indicator: "pressure_level", value: 0.164, level: "high", status: "ok" })).toEqual({
      level: "High",
      amount: "0.16 h/km²/yr",
    });
    expect(pressureParts({ indicator: "pressure_level", value: 3, status: "ok" })).toEqual({
      level: "",
      amount: "3.00 h/km²/yr",
    });
  });
});

describe("arrivalText", () => {
  const today = new Date("2026-11-29T10:00:00Z");
  it("shows a future release date as is", () => {
    expect(arrivalText("2026-12-05", { today })).toBe("5 Dec 2026");
    expect(arrivalText("2026-12-05", { today, short: true })).toBe("5 Dec");
  });
  it("says a past date was due instead of showing it as still ahead", () => {
    expect(arrivalText("2026-11-28", { today, short: true })).toBe("was due 28 Nov");
    expect(arrivalText("2026-11-29", { today })).toBe("29 Nov 2026");
  });
  it("handles a missing date", () => {
    expect(arrivalText(null)).toBe("date not announced");
  });
});

describe("listAnd", () => {
  it("joins with commas and a final and", () => {
    expect(listAnd([])).toBe("");
    expect(listAnd(["EBSA"])).toBe("EBSA");
    expect(listAnd(["EBSA", "IMMA"])).toBe("EBSA and IMMA");
    expect(listAnd(["EBSA", "IMMA", "KBA"])).toBe("EBSA, IMMA and KBA");
  });
});

describe("office hours 2026-12-12", () => {
  it("reports MPAs and OECMs apart, or nothing without the split", async () => {
    const { mpaOecmSub } = await import("./format");
    expect(mpaOecmSub({ share_mpa: 0.0966, share_oecm: 0.0031 })).toBe("MPAs 9.7% · OECMs 0.3%");
    expect(mpaOecmSub({ share_mpa: 0.0966 })).toBe("");
    expect(mpaOecmSub(undefined)).toBe("");
  });
});

describe("disputed waters note", () => {
  it("names the claims left out in plain words", async () => {
    const { claimName, disputedNote } = await import("./format");
    expect(claimName("Overlapping claim Falkland / Malvinas Islands: United Kingdom / Argentina")).toBe(
      "Falkland / Malvinas Islands",
    );
    expect(claimName("Overlapping claim: South China Sea")).toBe("South China Sea");
    expect(disputedNote(["Overlapping claim Kuril Islands: Japan / Russia"])).toMatch(
      /^Disputed waters left out: Kuril Islands\./,
    );
    expect(disputedNote([], ["Overlapping claim Taiwan: Taiwan / China"], false)).toMatch(/also claimed/);
    expect(disputedNote([], [], false)).toBeNull();
  });
});

describe("MPAtlas groups", () => {
  it("shows less protected and no-level shares only when the release has them", async () => {
    const { mpatlasGroupsSub } = await import("./format");
    expect(mpatlasGroupsSub({ share_less_protected: 0.041, share_unassessed: 0.02 })).toBe(
      "Less protected 4.1% · no level yet 2.0%",
    );
    expect(mpatlasGroupsSub({})).toBe("");
    // 2026-12-15: the unresolved share (one shape, conflicting levels) shows only when there is some.
    expect(mpatlasGroupsSub({ share_less_protected: 0.041, share_unassessed: 0.02, share_unresolved: 0 })).toBe(
      "Less protected 4.1% · no level yet 2.0%",
    );
    expect(mpatlasGroupsSub({ share_less_protected: 0.041, share_unassessed: 0.02, share_unresolved: 0.081 })).toBe(
      "Less protected 4.1% · no level yet 2.0% · unresolved 8.1%",
    );
  });
});

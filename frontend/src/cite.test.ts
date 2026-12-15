import { describe, expect, it } from "vitest";
import { citeAs } from "./cite";

describe("citeAs (PT-4.2)", () => {
  it("names the release, the methods and sources pages, and the day", () => {
    expect(citeAs("2026-12-13.2", "https://example.org/", new Date("2026-12-14T10:00:00Z"))).toBe(
      "Ocean Protection Gaps, data release 2026-12-13.2, https://example.org/methods (accessed 2026-12-14). " +
        "Original datasets and licences: https://example.org/data.",
    );
  });
  it("says unknown rather than inventing a release", () => {
    expect(citeAs(undefined, "https://example.org")).toContain("data release unknown,");
  });
});

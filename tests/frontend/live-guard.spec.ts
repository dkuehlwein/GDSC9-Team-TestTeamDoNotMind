// The live tier is read-only for the shared evidence record (fixtures.ts). These checks prove the
// guard blocks writes and that no spec can step around it. Safe on every tier: the explicit guard
// below aborts the POSTs in the browser before they reach any server.
import { readdirSync, readFileSync } from "node:fs";
import { blockRecordWrites, expect, isLiveTarget, test } from "./fixtures";

test.describe("live record guard", { tag: "@smoke" }, () => {
  test("only loopback BASE_URLs may write", () => {
    expect(isLiveTarget("")).toBe(false);
    expect(isLiveTarget("http://127.0.0.1:4173")).toBe(false);
    expect(isLiveTarget("http://localhost:8766")).toBe(false);
    expect(isLiveTarget("https://d31hwvaa0dwkwk.cloudfront.net")).toBe(true);
    expect(isLiveTarget("http://hk-core-participant-543877587.eu-west-3.elb.amazonaws.com")).toBe(true);
  });

  test("writes to /evidence and /board are blocked, reads pass", async ({ page, context }) => {
    const blocked: string[] = [];
    await blockRecordWrites(context, blocked);
    await page.goto("/health");
    const result = await page.evaluate(async () => {
      const send = async (method: string, path: string) => {
        try {
          const r = await fetch(path, {
            method,
            headers: { "Content-Type": "application/json" },
            body: method === "GET" ? undefined : "{}",
          });
          return r.status;
        } catch {
          return "blocked";
        }
      };
      return {
        stats: await send("GET", "/evidence/stats"),
        question: await send("POST", "/evidence/questions"),
        review: await send("POST", "/evidence/findings/f_seed_x/reviews"),
        remove: await send("DELETE", "/evidence/findings/f_seed_x"),
        register: await send("POST", "/board/register"),
      };
    });
    expect(result).toEqual({
      stats: 200,
      question: "blocked",
      review: "blocked",
      remove: "blocked",
      register: "blocked",
    });
    expect(blocked).toEqual([
      "POST /evidence/questions",
      "POST /evidence/findings/f_seed_x/reviews",
      "DELETE /evidence/findings/f_seed_x",
      "POST /board/register",
    ]);
  });

  test("every spec runs under the guard and none writes through the API client", () => {
    const specs = readdirSync(import.meta.dirname).filter((f) => f.endsWith(".spec.ts"));
    for (const f of specs) {
      const src = readFileSync(`${import.meta.dirname}/${f}`, "utf8");
      expect(src, `${f} must import test from "./fixtures"`).not.toMatch(
        /^import [^;]*from "@playwright\/test"/m,
      );
      // page.request / request bypass browser routing, so they may not write to the record.
      expect(src, `${f} writes to the record through the API client`).not.toMatch(
        /request\.(post|put|patch|delete|fetch)\(\s*[`"'][^`"']*\/(evidence|board)\b/,
      );
    }
  });
});

// Every spec imports `test` and `expect` from here, not from "@playwright/test" (live-guard.spec.ts
// checks that). On a deployed site the live tier is read-only for the shared evidence record: an
// auto fixture blocks every non-GET request to /evidence or /board and fails the test that sent it,
// so a test can never add synthetic questions, findings, reviews or agents to the public record
// (P0 package 1, 2026-12-14). The mock and e2e_local.py (a throwaway EVIDENCE_DB_PATH) may write.
import { test as base, type BrowserContext } from "@playwright/test";

export * from "@playwright/test";

const LOOPBACK = new Set(["127.0.0.1", "localhost", "[::1]"]);

/** True when BASE_URL points at a deployed site, not the mock or a local throwaway server. */
export function isLiveTarget(baseUrl = process.env.BASE_URL): boolean {
  return !!baseUrl && !LOOPBACK.has(new URL(baseUrl).hostname);
}

const RECORD_PATH = /^\/(evidence|board)(\/|$)/;
const READ_METHODS = new Set(["GET", "HEAD", "OPTIONS"]);

/** Abort every write to /evidence or /board in this context and record it in `blocked`. */
export async function blockRecordWrites(context: BrowserContext, blocked: string[]) {
  // shortcut: routing disables Chromium's HTTP cache for this context, so the live tier refetches
  // tiles; fine for one post-deploy run, revisit if the live suite gets slow or flaky.
  await context.route(
    (url) => RECORD_PATH.test(url.pathname),
    (route) => {
      const req = route.request();
      if (READ_METHODS.has(req.method())) return route.fallback();
      blocked.push(`${req.method()} ${new URL(req.url()).pathname}`);
      return route.abort("blockedbyclient");
    },
  );
}

export const test = base.extend<{ liveRecordGuard: void }>({
  liveRecordGuard: [
    async ({ context }, use) => {
      if (!isLiveTarget()) return use();
      const blocked: string[] = [];
      await blockRecordWrites(context, blocked);
      await use();
      if (blocked.length)
        throw new Error(
          `The live tier must not write to the evidence record; blocked: ${blocked.join(", ")}`,
        );
    },
    { auto: true },
  ],
});

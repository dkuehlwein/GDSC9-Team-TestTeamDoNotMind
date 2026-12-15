import { defineConfig } from "vitest/config";

// Unit tests for pure helpers (ADR 0008). Node environment: no DOM, no map, no backend.
// Browser behaviour stays in Playwright (tests/frontend).
export default defineConfig({
  test: {
    include: ["src/**/*.test.ts"],
    environment: "node",
  },
});

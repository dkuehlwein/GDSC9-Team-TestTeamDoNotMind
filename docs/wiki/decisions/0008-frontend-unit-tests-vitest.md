# 0008: Pure frontend helpers get Vitest unit tests

- Status: Accepted
- Date: 2026-11-29
- Source: [Ours]

## Context

Until now every frontend check was a Playwright test: build the app, start a server, open
Chromium, draw the WebGL map in software. That is the right tool for what a user sees, but it
is slow (the mock suite alone is ~1 min on the laptop and much longer in a cloud container) and
a wrong number in a formatting helper or the gap rule only shows up as a failed screenshot-level
assertion several layers away. After the `main.ts` split the pure helpers sit in their
own modules (`format.ts`, `layers.ts`) and can be tested directly.

## Decision

- **Vitest** in `frontend/` (pinned in `package.json`, config in `frontend/vitest.config.ts`,
  Node environment, no DOM). It reuses Vite's TypeScript handling, so no extra build setup.
- Tests sit next to the code as `frontend/src/<module>.test.ts`. They are type-checked by
  `tsc` but never bundled (nothing imports them).
- Scope: functions with no DOM, map or network: number/date/label formatting, the gap rule
  (`isGapShare`, `gapExpr`), overlap filters and dataset styles. Map filters are evaluated with
  MapLibre's own `featureFilter` from `@maplibre/maplibre-gl-style-spec` (a direct dev
  dependency, same version MapLibre uses), so the test checks what the map will draw.
- One test reads `GAP_MAX_SHARE` from `ocean_core/release.py`, so the frontend and backend gap
  rule cannot drift apart silently.
- `npm test` (in `frontend/`) runs them; `scripts/check.sh` runs it right after the backend
  tests, before Playwright, in every tier.
- Anything that needs a page, the map or the backend stays in Playwright (`tests/frontend`).

## Consequences

- A new pure helper should get a unit test here rather than a Playwright test.
- The test tiers themselves (which suites run when) are ADR 0009's subject.

## How we check it still holds

`(cd frontend && npm test)` passes on `main` in about a second. If unit tests start needing
DOM mocks or a fake map, that code belongs in Playwright instead.

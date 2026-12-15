# 0009: Three test tiers: per change, before merge, before deploy

- Status: Accepted by 2026-11-29
- Date: 2026-11-29
- Source: [Ours]
- Amends: [0002](0002-one-command-test-and-deploy.md) (adds `check.sh --fast`; the deploy gate is unchanged)

## Context

`scripts/check.sh` ran everything for every change: pipeline and backend pytest (~10 s), then
the 134 Playwright tests on the contract mock, then the same 134 against the real app. In a
4-core cloud container that is 4.9 min for the mock run and ~7 min for the real one; on the
16-core laptop ~2 min in all. Checked in a cloud container, a one-line fix cost ~12 min.

Measured 2026-11-29 (cloud, 4 cores):
- The suite is CPU-bound, not test-count bound: every test draws the WebGL map in software
  (SwiftShader), and the CPU sits at 98% for the whole run. Median test 3.7 s; the frontend
  build is only 5 s.
- Playwright's default is one worker per two cores. One per core: 4.9 → 3.7 min, no new
  failures. On the laptop 8 workers already fill 16 cores, so more would not help there.
- Deleting tests would save time in proportion (20% fewer tests ≈ 20% faster), and each spec
  records a requirement or a feedback round, so we keep them all and run fewer per change.
- The real-app run repeats the mock suite but is not redundant: it catches drift between the
  mock and the real release (it caught the lost UN regions after the 2026-11-14.2 rebuild).
- `--only-changed` in Playwright does not help: specs do not import frontend code, so a
  frontend change selects nothing.

## Decision

| Tier | Command | What runs | Cloud (4 cores) |
|---|---|---|---|
| Per change | `scripts/check.sh --fast` | pipeline, backend + board, frontend lint + unit tests, Playwright on the mock: tests tagged `@smoke` plus every spec file changed against `BASE_REF` (default `origin/main`) | ~1 min |
| Before merging a frontend PR | `scripts/check.sh --quick` | the same, with the full mock suite | ~4 min |
| Before deploy | `scripts/check.sh` | everything on the mock; records the passed tree for `deploy.sh`. Amended 2026-12-14: no real-app run before deploy; real-app tests run after it against the live site (`--live`). `--real` adds the local real-app run when wanted | ~4 min |

- `@smoke` (27 tests, Playwright `{ tag: "@smoke" }`) covers one path through each core flow:
  map and EEZs drawn, search, country panel, zoom, layers, filters, data sources, map click,
  upload, link state, layout, chat open/send/set_filters, gap view, world headline, overlap
  mode, `?at=` camera, drawing an area, CSV export, theme tokens, tabs, phone layout, PMTiles.
- A new test is tagged `@smoke` only if it is the first test of a new core flow. Feedback-round
  tests stay untagged; they run whenever their spec file changes and in the other two tiers.
- Workers: one per core up to 8, then half the cores (`playwright.config.ts`).
- "screenshots for review" asserts nothing; it runs only with `SCREENSHOTS=1`.
- `deploy.sh` still runs the full `check.sh` (or skips it for a tree that already passed it),
  then `check.sh --live`. Only a full pass is recorded.

## Consequences

- A per-change check no longer waits for the whole suite. A regression outside the smoke set
  and outside the edited spec files is caught at `--quick` before merge, or at the latest by
  the full run before deploy.
- More workers means more CPU contention per test; two timing races showed up under it
  (search typed faster than the list updated; an `idle` listener added after the event) and
  were fixed in the tests.

## How we check it

Timings live in [../testing-deploy.md](../testing-deploy.md). If `--fast` grows past ~2 min in
the cloud, prune the `@smoke` set; if a bug reaches `--quick` that the smoke set should have
caught, tag a test for that flow.

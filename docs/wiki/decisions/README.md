# Decision records (ADRs)

One file per decision that changes how we build, test, host or deploy. [product-vision.md](../product-vision.md) says
*what* we build; these say *why* we chose one way over another, so we don't re-argue it.

| # | Decision | Status | Date |
|---|---|---|---|
| [0001](0001-tiles-on-s3.md) | PMTiles live on S3 behind CloudFront, not in git or the image | Accepted | 2026-11-14 |
| [0003](0003-ai-chat-on-bedrock-via-mcp.md) | Chat is an AI agent on Bedrock using our MCP tools; no rule-based chat | Accepted (task role exists since 2026-11-18) | 2026-11-14 |
| [0004](0004-overlap-precomputed-in-build.md) | Overlap areas ship as `overlap.pmtiles` from the build; the browser worker is only a fallback | Accepted | 2026-11-29 |
| [0005](0005-cdn-caches-public-gets.md) | CloudFront caches public API GETs, hashed assets and STAC for as long as the app's `Cache-Control` says | Accepted | 2026-11-29 |
| [0006](0006-gfw-pressure-in-build.md) | Fishing pressure (GFW) is precomputed per face in the build; pressure_level = AIS fishing hours/km²/year | Accepted | 2026-11-29 |
| [0007](0007-frontend-eslint-prettier.md) | Frontend code is linted by ESLint and formatted by Prettier (`npm run lint` in `check.sh`) | Accepted | 2026-11-29 |
| [0008](0008-frontend-unit-tests-vitest.md) | Pure frontend helpers get Vitest unit tests in `frontend/src/*.test.ts`; Playwright keeps the browser behaviour | Accepted | 2026-11-29 |
| [0009](0009-test-tiers.md) | Three test tiers: `check.sh --fast` per change (`@smoke` + changed specs), `--quick` before merge, full before deploy | Accepted | 2026-11-29 |
| [0011](0011-chat-replay-cache.md) | The chat replays the model's own earlier reply for a repeated question (in-memory cache, warm-up at start); amends 0003, no rules | Accepted | 2026-12-06 |
| [0013](0013-v2-layers-split-v1-faces.md) | v2 data lives in `release/v2/`; ISA, APEI and seamount layers split the v1 faces one layer at a time (`faces.py --add-layer`); country tables are separate metrics, no composite | Accepted | 2026-12-11 |
| [0014](0014-shared-sea-grid.md) | Shipping density and distance to port use one 0.1° sea grid (GFW convention), not H3 | Accepted | 2026-12-11 |
| [0015](0015-evidence-record.md) | The shared evidence record lives under `/evidence` with its own SQLite file, board identity and sync; numbers recomputed with `ocean_core`, quotes verified offline, status derived | Proposed | 2026-12-12 |
| [0016](0016-disputed-waters-excluded.md) | Disputed waters ("Overlapping claim" pieces) are left out of country figures by default; `include_disputed=true` counts them for every claimant; an all-disputed place keeps them | Accepted | 2026-12-12 |

## How to add one

Copy the shape of 0001: Context, Decision, Consequences, and how we check it still holds.
Number it next, add a row above, tag the source ([Ours] / [Official]). To change a
decision, write a new ADR that supersedes the old one and mark the old one
`Superseded by NNNN`. Never edit history away.

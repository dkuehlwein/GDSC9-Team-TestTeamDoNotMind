# 0005: CloudFront caches public GETs for as long as the app says

- Status: Accepted by 2026-11-29. Applied with `scripts/app_cdn_caching.sh` on 2026-11-29 15:20 UTC (distribution `Deployed`)
- Date: 2026-11-29
- Source: [Ours], architecture review

## Context

The app runs on one 0.25 vCPU / 512 MB task, shared with the board, and evaluation runs
three agents in parallel against it. Its CloudFront distribution  used the
managed `CachingDisabled` policy for everything, so every request reached the task, although
`plan.md` says "Cache all GETs at CloudFront" and the app already sends
`Cache-Control: public, max-age=300` on cacheable `/api` GETs. Answers only change with a
new release or a new image, so most of that traffic is repeat work.

## Decision

- A custom cache policy `gdsc-app-origin-headers` (`scripts/app-cdn-cache-policy.json`):
  TTL from the origin's `Cache-Control` (min 0, default 0, max 1 h), cache key = path plus
  **every** query string, no headers or cookies, gzip/brotli normalised.
- Used only for `/api/*`, `/assets/*` and `/stac*`. Everything else (`/`, `/board`, `/mcp`,
  `/health`, `/llms.txt`) stays on `CachingDisabled`. Only GET/HEAD are ever cached.
- The app decides what is cacheable. Because the default TTL is 0, a response without
  `Cache-Control` is never cached: `/api/upload` sends none, `/api/chat*` send `no-store`.
  Vite's content-hashed `/assets/` files now get `max-age=31536000, immutable`.
- The `/api` ETag is `"<release>.<code hash>"`, so a deploy that changes answers without a new
  release is never answered with a 304 for an old body. `deploy.sh` also invalidates `/api/*`
  and `/stac*` after the rollout.
- `scripts/app_cdn_caching.sh` creates the policy, shows the diff to the live config, asks,
  applies it and writes the result to `scripts/app-cdn-config.json`. `--undo` reverts.

## Consequences

- Repeat GETs (indicators, gaps, places, datasets, report) are answered at the edge and never
  touch the task, so parallel evaluation runs share the work.
- Up to 5 minutes of staleness after a deploy if the invalidation fails.
- Any new `/api` GET that is per-visitor must send no `Cache-Control` (or `no-store`). The
  middleware in `backend/api/main.py` adds the 5 min header to every other `/api` GET.

## How we check it

`tests/backend/test_contract.py` checks the headers and ETag. After applying, a second
`curl -sI https://d19d9phi488164.cloudfront.net/api/datasets` shows `x-cache: Hit from cloudfront`,
and `POST /api/chat` and `GET /api/upload?upload_id=…` show `Miss` or no cache.

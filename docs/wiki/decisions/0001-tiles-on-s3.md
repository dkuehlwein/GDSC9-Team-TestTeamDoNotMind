# 0001: PMTiles live on S3 behind CloudFront

- Status: Accepted
- Date: 2026-11-14
- Source: [Ours]

## Context

The first release (2026-11-14.1) put 155 MB of PMTiles in git and baked them into the app
image, against `plan.md` (Hosting), which already said release files go to S3 behind
CloudFront. More datasets are coming (IMMA 11-14, KBA 11-21, ISRA 11-28, GFW + new WDPA
12-05), so the image would keep growing. The container has no task role, so it cannot read
a private bucket; the browser must fetch tiles directly.

## Decision

- Bucket `gdsc-ocean-tiles-<account-id>` (eu-west-3, private, public access blocked).
- CloudFront `<distribution-id>` (https://di2ufrgjpvm1c.cloudfront.net) reads it with OAC
  `E1YHZ62KY5YIQE`. The bucket policy (`scripts/tiles-bucket-policy.json`) only allows that
  distribution. Managed policies: CachingOptimized, CORS-S3Origin, CORS-With-Preflight
  (Range requests from any origin). PriceClass_100.
- Key layout: `releases/<release>/tiles/<layer>.pmtiles`, immutable
  (`Cache-Control: max-age=31536000, immutable`). A new release gets a new prefix, so old
  releases stay pinnable and caches never go stale.
- `release/manifest.json` carries `tiles_base_url`. `GET /api/tiles.json` returns local
  `/tiles/` when the release folder has PMTiles (dev, tests), else that URL. The UI reads it;
  `/tiles/<name>` answers 307 to the CDN for agents and old links.
- **[Ours]** 2026-11-24: `GET /api/tiles.json` also returns `layers`, the tile layers the
  release has (the `tiles/*.pmtiles` entries of `manifest.json` "files", or the local
  folder). The UI only requests listed layers, so a layer missing from a release (such as
  `overlap`) is never fetched from the CDN, which answers 403 for missing keys.
- **[Ours]** 2026-12-11: v2 tiles (`release/v2/tiles/`, listed in `release/v2/manifest.json`
  "tiles") go to the same `releases/<release>/tiles/` prefix; their names never clash with v1
  layers (`publish_tiles.sh` refuses a clash). `/api/tiles.json` lists both.
- Tiles are not in git (`release/tiles/` ignored) and not in the image (`.dockerignore`).
  Small tables (Parquet, JSON) stay in the image: the server needs them and they are ~3 MB.
- Uploads are done by hand with `scripts/publish_tiles.sh`.

## Consequences

- Image and CodeBuild context shrink by ~155 MB; adding datasets no longer grows them.
- Publish order matters: run `scripts/publish_tiles.sh` **before** `scripts/deploy.sh`, or
  the live map has no layers. `deploy.sh` checks this (v1 and, since 2026-12-13, v2 tiles).
- Costs: S3 storage cents per month; CloudFront within its 1 TB/month free tier.
- Old git history still holds the first tiles (~118 MB pack). We don't rewrite history.

## How we check it

- `scripts/publish_tiles.sh` prints `206` per file through CloudFront.
- `scripts/deploy.sh` checks each v1 and v2 tile on the CDN before pushing, then runs Playwright
  against the live site (layers must render).
- Speed: see measurements in [../testing-deploy.md](../testing-deploy.md).

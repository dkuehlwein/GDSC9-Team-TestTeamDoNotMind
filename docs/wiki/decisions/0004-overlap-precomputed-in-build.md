# 0004: Overlap areas are precomputed in the data build, not in the browser

- Status: Accepted
- Date: 2026-11-29
- Source: [Ours] (2026-11-29)

## Context

the team reported that clicking "overlap only" (Layers tab) takes a long time. Cause, from the
code and `release/manifest.json`:

- The map has two ways to draw overlap areas (`frontend/src/mapview.ts`, `addOverlap`):
  1. **Tiles**: `overlap.pmtiles`, built by `pipeline/tiles/build_tiles.py` (`layer_overlap`)
     from the faces (`faces_geom.parquet`). Each face carries a 1-flag per dataset, so
     "overlap only" and "types overlap" are just a `setFilter`: instant, at every zoom.
  2. **Client fallback**: `frontend/src/overlap-worker.ts` unions and intersects the polygons
     of every dataset tile in view with `polygon-clipping`, after hidden "probe" layers have
     loaded those datasets' tiles (WDPA is the heaviest). It reruns on every pan and zoom,
     and gives up above `OVERLAP_MAX_VERTICES` ("zoom in to draw it").
- Release `2026-11-21.1` has no `tiles/overlap.pmtiles` (it was built step by step and only
  the KBA tile layer was rebuilt). Since 2026-11-24 the UI only asks for listed layers, so
  production always uses the slow client fallback.

## Decision

- The overlap layer is a build product: every release ships `tiles/overlap.pmtiles`, built
  from the same faces as the statistics, so the map and the numbers always agree.
- `pipeline/build_release.sh` fails if `release/tiles/overlap.pmtiles` is missing after the
  tiles step. A step-by-step build must run `pipeline/tiles/build_tiles.sh --layers overlap`
  whenever faces are rebuilt (it reads `.build-cache/gdsc-build/faces-work/faces_geom.parquet`).
- The client worker stays only as a fallback for dev and for releases built before this ADR.

## Consequences

- "Overlap only" becomes a filter change on already loaded tiles, with no waiting for hidden
  layers and no geometry maths in the browser.
- One more tile file per release to publish.
- Needs a machine with the build cache (or the raw datasets) to produce it.

## How we check it still holds

- `release/manifest.json` "files" lists `tiles/overlap.pmtiles`.
- In the live UI, the legend shows no "zoom in to draw it" note for overlap views.

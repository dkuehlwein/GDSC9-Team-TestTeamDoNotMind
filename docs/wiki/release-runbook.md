# Data release runbook (build a release from the raw data)

**[Ours]** 2026-12-13, edited for the public repo 2026-12-15. How to build the data release
the app reads. Formats (what the files contain) are in [contracts.md](contracts.md). Where to
download each dataset is in the [repo README](../../README.md#data-that-is-not-in-this-repo).

## What goes where

| Output | Built by | Lives in | Reaches users via |
|---|---|---|---|
| `release/` (v1 tables, manifest, quality) | `pipeline/build_release.sh` | `release/` | read by the server from local disk |
| `release/v2/` (v2 tables incl. species, caveats, quality) | `pipeline/build_release_v2.sh` | `release/v2/` | read by the server from local disk |
| `release/tiles/*.pmtiles` (12 v1 layers) | `build_release.sh` | gitignored | served from `/tiles/` locally, or from a CDN ([ADR 0001](decisions/0001-tiles-on-s3.md)) |
| `release/v2/tiles/*.pmtiles` (8 v2 layers) | `build_release_v2.sh` | gitignored | same as v1 |

In this public repo the tables (`*.parquet`) are **not** included because of the dataset
licences; the JSON metadata (manifests, `datasets.json`, quality reports) is. The server serves
tiles from `/tiles/` when `release/tiles/` holds any `.pmtiles`, otherwise from
`tiles_base_url` in `release/manifest.json`.

There is **one release id** (`RELEASE_ID`, e.g. `2026-12-13.1`) for v1 and v2. It is a
convention: pass the same value to both build scripts. v2 has no id of its own
(`release/v2/manifest.json` holds only `tiles`), so the v2 UI shows the v2 build date as
"extra datasets <date>".

## Prerequisites (once per machine)

| Need | Where | How |
|---|---|---|
| v1 data (EEZ, WDPA, MPAtlas, EBSA, IMMA, KBA, ISRA) | `../resources/Datasets/` (`GDSC_RAW_DIR`) | download by hand, see the repo README; no script |
| GFW fishing effort (13 zips, 1.14 GB) | `.build-cache/gdsc-build/raw/GFW` | Zenodo 10.5281/zenodo.14982712 by hand. A normal build **reuses the cached** `gfw/cells_monthly.parquet` and prints "zips not found, skipped". Set `GDSC_GFW_DIR=$PWD/.build-cache/gdsc-build/raw/GFW` only to re-read the zips. |
| v2 data (13 datasets, ~3.2 GB incl. 2.1 GB OBIS) | `../resources/<folder>/` (`GDSC_V2_RAW_DIR`) | `pipeline/download_v2_data.sh` (`all`, `tiles`, `species`, `<name>`; `--verify`, `--list`) |
| Tools: tippecanoe, pmtiles | `.build-cache/tools/bin` | [pipeline/tiles/README.md](../../pipeline/tiles/README.md) |
| Build cache (curated units, faces, layers) | `.build-cache/gdsc-build` (`GDSC_BUILD_DIR`) | made by step 2; kept between builds |

Natural Earth land/marine polygons download themselves on the first tile build.

## The steps

Run from the repo root. Times: M-series Mac, warm build cache, raw data on disk (2026-12-12/13).

| # | Step | Command | Time |
|---|---|---|---|
| 1 | Raw data present | `pipeline/download_v2_data.sh --verify` (download what is missing) | — |
| 2 | v1 build | `RELEASE_ID=<id> pipeline/build_release.sh` | 23.1 min (tiles 9.3) |
| 3 | Commit v1 | commit `release/` (the v2 build checks no v1 file changed) | — |
| 4 | v2 build | `SHIPPING=1 SPECIES=1 RELEASE_ID=<id> pipeline/build_release_v2.sh` | ~15 min plus species |
| 5 | Brief and case numbers | `python scripts/record_brief_numbers.py local` and `... --cases local`; re-read any brief whose number moved | ~2 s |
| 6 | All tests | `scripts/check.sh` | a few min |

What each script does:
- **`build_release.sh`**: v1 adapters (eez, wdpa, mpatlas, ebsa, imma, kba, isra, gfw if its zips
  are found) → places → faces → sites → pressure → 12 tiles (`TILE_LAYERS=a,b` for some) → stops
  if `overlap.pmtiles` is missing ([ADR 0004](decisions/0004-overlap-precomputed-in-build.md)) →
  manifest → `pytest tests/pipeline`.
- **`build_release_v2.sh`**: stops at once if the raw v2 data or `faces_geom.parquet` is
  missing. Then v2 adapters → shipping (`SHIPPING=1`, the 9.8 GB raster; needed for the shipping
  tile under a new release prefix) → v2 faces `--rebuild`
  ([ADR 0013](decisions/0013-v2-layers-split-v1-faces.md)) → deep-sea → bioregions → coral →
  context → grid ([ADR 0014](decisions/0014-shared-sea-grid.md); also writes the species site
  cells for MPAs, OECMs, seamounts and vents) → recorded species (`SPECIES=1`, OBIS speciesgrids
  on the 0.1° grid, see [architecture.md](architecture.md)) → 8 tiles (`TILES=0` skips) →
  `pytest -k v2` → fails if a v1 file changed (so commit the v1 files first, step 3).
Environment variables: `RELEASE_ID` (default today's date `.1`), `WORKERS` (CPUs − 2),
`TILE_LAYERS`, `SHIPPING` (0), `SPECIES` (0), `TILES` (1), `GDSC_BUILD_DIR`, `GDSC_RAW_DIR`, `GDSC_V2_RAW_DIR`,
`GDSC_RELEASE_DIR`, `GDSC_GFW_DIR`, `GDSC_M49_CSV` (default the tracked `pipeline/data/m49.csv`).

## Smaller rebuilds

| What changed | Do |
|---|---|
| One v1 tile layer's styling | `TILE_LAYERS=<layer> pipeline/build_release.sh`, or `pipeline/tiles/build_tiles.sh --layers <layer>` + `python -m pipeline.build.manifest --release-id <id>` |
| Anything that changes the faces (a new layer, a new face bit) | the two full scripts: faces, sites, pressure, overlap tiles and v2 faces all depend on them |
| Only the country neighbours table (same release id, no tiles; 2026-12-14) | `uv run --project pipeline python -m pipeline.v2.build.neighbours` (reads `release/v2/tables/grid_cells.parquet`, ~10 s; a full v2 build writes it with the grid's area tables); commit `release/v2/tables/unit_neighbours.parquet` and `grid_meta.json` |
| Only the protection-by-year table (same release id, no tiles; 2026-12-14) | `uv run --project pipeline python -m pipeline.v2.build.progress` (reads `release/v2/tables/grid_cells.parquet`, `release/tables/combos.parquet` and the curated `wdpa-mpa`, `wdpa-oecm`, `mpatlas` geometries in `$GDSC_BUILD_DIR/curated`; a full v2 build runs it after the grid; 3.4 min and ~11 GB peak memory on the M-series Mac, 2026-12-14); then `pytest tests/backend/test_progress.py`; commit `release/v2/tables/progress_units.parquet` and `grid_meta.json`. Without it `/` shows an estimate |
| Only the shortlist site pieces (same release id, no tiles; 2026-12-14) | `uv run --project pipeline python -m pipeline.v2.build.site_pieces` (reads `$GDSC_BUILD_DIR/faces-work/faces_geom.parquet`, `release/tables/{combos,units,sites}.parquet` and the curated `ebsa`, `imma`, `kba`, `isra` geometries; a full v2 build runs it after the progress step; must rerun after any faces rebuild; 127 s and ~9.5 GB peak with 14 workers on the M-series Mac, release 2026-12-13.2); then `pytest tests/backend/test_shortlist.py`; commit `release/v2/tables/site_pieces.parquet`, `site_piece_index.parquet` and `grid_meta.json` (`site_pieces` checks). Without it the shortlist falls back to the approximate grid |
| Only species (same release id, no tiles) | `uv run --project pipeline python -m pipeline.v2.build.grid --only species-sites`, then `uv run --project pipeline python -m pipeline.v2 adapters species`, then `pytest tests/backend/test_species.py tests/pipeline -k species`; commit `release/v2/tables/species_*` |
| GFW re-ingest | `GDSC_GFW_DIR=$PWD/.build-cache/gdsc-build/raw/GFW uv run --project pipeline python -m pipeline.adapters gfw`, then `pipeline.build.pressure`, gfw tiles, manifest |

A single-adapter v2 run keeps the other datasets' rows in `release/v2/datasets.json`, but
`metrics.json` rows come only from the adapters that ran: after a single adapter, check
`git diff release/v2/metrics.json` (rerun `adapters all` if rows dropped).

## Releases so far

| Release | What it added |
|---|---|
| 2026-11-14.2 | IMMA |
| 2026-11-21.1 | KBA |
| 2026-11-29.1 | GFW fishing pressure |
| 2026-12-05.1 | ISRA |
| 2026-12-08.1 | WDPA Dec 2026; first v2 build |
| 2026-12-13.1 | MPAtlas `unassessed` layer; v2 with shipping; species tables (added 2026-12-13 under the same id: tables only, no tiles) |
| 2026-12-13.2 | Species counts for MPAs, OECMs, seamounts and vent fields |
| 2026-12-15.1 | Strict-protection remediation: `mpatlas.unresolved` layer, face-based strict share and site MPAtlas levels, `tables/mpatlas_unresolved.parquet`  |
## History (measured builds)

- **2026-11-14** (`2026-11-14.2`, adds IMMA): full v1 build 18 min 40 s: adapters (5 then)
  ~3.5 min, places/faces/sites ~4 min, tiles (8 layers then) ~11 min. Keeping the build cache
  and tools in `.build-cache/` avoids rebuilding everything.
- **2026-11-21** (`2026-11-21.1`, adds KBA), step by step, 6.5 min: KBA adapter 1 min (sea clip
  of 16.5k sites into ≤ 2,000-vertex pieces, `common.sea_parts`), faces + sites 4.7 min, KBA
  tiles 35 s, manifest 1 s. The overlap tiles were forgotten, hence ADR 0004's guard.
- **2026-11-29** (`2026-11-29.1`, adds GFW): download 1 min, GFW adapter 42 s (123,167,746
  rows; ~6.6 GB peak RAM), pressure 2.1 min (84.5M h/yr, 99.99% assigned), gfw tiles 44 s
  (later rebuilt sharper: ~95 s, 14.6 MB).
- **2026-12-12** (`2026-12-13.1`): v1 23.1 min (tiles 9.3 min, 262 MB), v2 with `SHIPPING=1`
  14.7 min (8 tiles, 54 tests), brief numbers ~2 s: ~38 min.
- **2026-12-13** species (OBIS speciesgrids on the 0.1° grid, release 2026-12-13.1): 174,561
  species across 5,477 places and sites ([v2-app.md](v2-app.md)); build time not recorded.
- The UN M49 table is tracked (`pipeline/data/m49.csv`): a 2026-11-14 rebuild once lost it from
  a temporary dir and silently dropped every UN region. The build now fails without it.

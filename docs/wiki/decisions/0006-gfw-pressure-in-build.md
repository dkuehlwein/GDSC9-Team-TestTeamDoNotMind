# 0006: Fishing pressure (GFW) is precomputed per face in the data build

- Status: Accepted. Build and numbers in, map layer in (both merged 2026-11-29). First release with it: 2026-11-29.1 (built on the laptop 2026-11-29, see testing-deploy.md).
- Date: 2026-11-29
- Source: [Ours] (2026-11-29). Data: GFW AIS apparent fishing effort v3.0.0 (the organizers' PDF points to the same dataset [Official], 2026-11-29)

## Context

- `pressure_level` is `not_available_yet` everywhere (`ocean_core/indicators.py`, `catalog.py`, `datasets.json` row `gfw`). The FAQ date (12-05) is outdated: the GFW data instructions arrived 2026-11-29. WDPA refresh still 12-05.
- Data on hand (`../resources/global-fishing-watch/fishing-effort-v3/`, next to `resources/Datasets`; `SOURCE.md` there has licence and checksums): `fleet-monthly-csvs-10-v3-{2012..2024}.zip`. One CSV per month, columns `date, year, month, cell_ll_lat, cell_ll_lon, flag, geartype, hours, fishing_hours, mmsi_present`, on a 0.1° grid (lower-left corner). 2024 is provisional. Licence CC BY-NC 4.0.
- plan.md already says: continuous values go in a per-unit/per-cell values table, not in faces; time step by month; the H3 grid comes later.
- ADR 0004: anything the map and the numbers must agree on is built offline, never in the browser.

## Decision (proposed)

1. **Adapter `pipeline/adapters/gfw.py`.** It reads the zips from local `resources/` the way the other adapters read their raw files. On the first run it converts them once to a cell × month Parquet in `.build-cache/` (minutes). Later builds read that Parquet in seconds. The raw files don't go on S3, because the build runs on the laptop (`build_release.sh`), and S3 is only for the published outputs (ADR 0001). It sums `fishing_hours` per cell per month, keeping `geartype` and dropping `flag`, because MID flag errors make flag unreliable (see `README-known-issues-v3.txt`). It writes `gfw_cells.parquet` to the build cache with these columns: `cell_lat, cell_lon, year, month, geartype, fishing_hours`. Quality report: row counts, cells on land or outside the units, provisional year, and negative or NaN hours.
2. **Default window: 2020–2024 (5 years), as mean hours per year.** Monthly values stay available for a time slider later. The window is one constant in `pipeline/build/pressure.py`, so the organizers can change it.
3. **Build step `pipeline/build/pressure.py`, after faces.** It treats each 0.1° cell's hours as spread evenly over the cell's sea area, then intersects cells with `faces_geom.parquet`. The output is `release/tables/pressure_faces.parquet` with these columns: `unit_id, combo_id, year, geartype, fishing_hours`. Because it is keyed like `faces.parquet`, the existing bitmask queries answer "fishing inside protected / important / gaps" with no new geometry at request time. The H3 version reuses the same cell weights later.
4. **Indicator `pressure_level` (in `ocean_core/indicators.py`).** One result, no new indicator names:
   - `value`: fishing hours per km² per year over the scope, the headline metric (agreed with 2026-11-29). `unit` = `hours/km2/year`; `fishing_hours_per_year` is the total.
   - `level`: low / medium / high / very_high, from area-weighted quantiles of per-unit intensity (0.5, 0.75, 0.9). The thresholds are written into the release (`pressure_meta.json`), so a level means the same thing for every place.
   - `share_in_protected`: the share of the scope's fishing inside the selected protected layers. `share_in_highly_protected`: the same inside MPAtlas full/high zones, which flags fishing in areas meant to be no-take.
   - A scope with AIS coverage but no recorded fishing is `0` with caveat `gfw_no_fishing_recorded` (a measured value, not missing data); a release without the pressure tables stays `not_available_yet`.
   - Every result carries caveats: `ais_coverage` (most small vessels carry no AIS, so 0 means "no AIS-tracked fishing", not "no fishing"), `gfw_2024_provisional` and `gfw_apparent_fishing` (modelled).
5. **Sites.** `pressure_sites.parquet` holds `fishing_hours` (per year) and `fishing_intensity` per important-area site; the server joins them onto the site rows. That enables the new gap view "important, unprotected and fished", which is the site's own contribution.
6. **Map (second PR, after the main.ts split).** New tile layer `gfw.pmtiles`, built by `pipeline/tiles/build_tiles.py` from `gfw/pressure_cells.parquet` (written by the pressure step: hours per year and sea km² per 0.1° cell, the same spread the numbers use). Each square carries `lv`, its level by the same thresholds as `pressure_level`, so the map colours and the stats row always agree. Lower zooms use coarser squares (2°, 1°, 0.4°) whose intensity is their hours over their sea area, which keeps tiles small without coalescing (that would recolour cells). Drawn as a fill with four colours, off by default, in the "Pressure" category. *(2026-11-29: implemented this way, not as log bins of raw intensity, so the legend matches the levels.)* *(2026-11-29, [Ours], after the team found the layer blurry: the 2°/1°/0.4° squares were coarser than the screen below z5. Now 0.4° at z0-1, 0.2° at z2 and the source 0.1° cells from z3, so a square is at most about one pixel at its first zoom; touching squares of one level are merged into one polygon per level (one union, not blocks: MapLibre's globe draws hairline cracks along edges two same-level pieces share). Tiles carry only `lv`. 0.1° is the real limit: GFW's public bulk fishing effort has no finer grid.)*
7. **Exports, API, MCP and Ask.** Indicators already flow through `/api/indicators`, CSV/JSON export and the MCP tools. The new fields add columns. No new endpoint is needed, apart from an optional `pressure` sort in site search ("most-fished unprotected EBSAs").
8. **Catalogue and attribution.** The `datasets.json` `gfw` row gets `status: available`, `version: 3.0.0`, `licence: CC BY-NC 4.0`, the citation (DOI 10.5281/zenodo.14982712) and the caveats. The Data tab and the footer show "Powered by Global Fishing Watch". We serve only derived values and tiles, not the raw CSVs (matches the open licence question in plan.md).
9. **Release.** Ship this in one release with the overlap tiles rebuilt (ADR 0004). Faces don't change, so only the pressure step plus the `gfw` and `overlap` tile layers run on top of the build cache.

## Consequences

- Pressure numbers and the pressure map come from the same cells and the same faces, so they agree.
- The build gets one more step. The raw zips (1.1 GB) stay in `resources/`, never in git or the image.
- An even spread inside a 0.1° cell (about 11 km) is coarse for small MPAs. We'll label small-site values approximate, or switch to the 0.01° daily product (about 23 GB) if the organizers expect finer detail.

## How we check it still holds

- Global total of `fishing_hours` per year in `pressure_faces.parquet` is within 1% of the sum of the raw CSVs for the window (only land cells lost).
- Spot-check 3 EEZs against GFW Marine Manager or the GFW map totals for the same years.
- `pressure_level` is never 0 where data is missing: missing → `null` with a status, as for the other indicators.

## Open questions (for open-questions.md)

- Do the organizers expect a specific window or metric for "pressure level" (hours, hours/km², vessel presence)?
- Should vessel presence (all time spent by fishing vessels, not just time spent fishing) be a second pressure layer?

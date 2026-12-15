# 0013: v2 data lives in `release/v2/`; deep-sea layers split the v1 faces one layer at a time

- Status: Accepted (merged to `main` 2026-12-12; built in releases 2026-12-08.1 and 2026-12-13.1,
  v2 tiles since 2026-12-12, species tables since 2026-12-13; on `main`, not deployed as of 2026-12-13).
- Date: 2026-12-11
- Source: [Ours], from the v2 dataset plan (`resources/V2_ADDITIONAL_DATASETS.md`, not kept in the repo) and our
  review of it, agreed with 2026-12-11 ("just the data, no UI changes for now").

## Context

- v2 adds 12 datasets (15 dataset ids): ISA nodules/sulfides/crusts contract areas and APEIs,
  seamounts, hydrothermal vents, MEOW + PPOW bioregions, warm-water coral reefs, World Bank
  commercial shipping density, World Port Index, and five country tables (WGI, IUU Fishing
  Risk Index, AIS-dark SAR fishing, Ocean Health Index, WDI).
- v1 numbers must not move. The live app reads `release/` (ADR 0004 faces, ADR 0006 pressure).
- ISA areas, APEIs and seamounts are polygons that need the same exact "inside / outside"
  arithmetic as the v1 layers, so a protected-share of a seamount or a contract area agrees
  with the v1 faces.

## Decision

1. **Separate release folder.** Every v2 output goes to `release/v2/` (`datasets.json`,
   `caveats.json`, `metrics.json`, `source_counts.json`, `layers.json`, `quality/`,
   `tables/`) and to `$GDSC_BUILD_DIR/v2/` for the cache. No v1 file is written.
   `build_release_v2.sh` fails if any v1 release file changed.
2. **One faces engine.** `pipeline/build/faces.py` gets `--add-layer <id>|all` for the v2
   polygon layers (`V2_LAYER_META`: `isa.nodules`, `isa.sulfides`, `isa.crusts` = use,
   `isa.apei` = other_measure, `seamounts` = habitat). It splits each v1 face piece by the
   new layer; the outside part is the piece area minus the inside area (geodesic), so the
   v2 pieces add up exactly to the v1 faces. Output: `faces_v2.parquet`
   (`unit_id, combo_id, v2_combo_id, area_km2`), `combos_v2.parquet`, `release/v2/layers.json`.
   It is incremental (a layer already split is skipped; `--rebuild` after the v1 faces change).
   v1 `faces.py` without `--add-layer` refuses v2 layer ids, so v1 builds cannot pick them up.
3. **Point and other layers don't become faces.** Vents (points) and seamount peaks get
   per-feature tables (`vent_stats`, `seamount_stats`) by point-in-face lookup. MEOW + PPOW
   bioregions (option A) and coral reefs are overlaid on the face geometry
   (`bioregion_faces`, `coral_units`), not added as bitmask bits.
4. **Country tables are separate metrics, never a composite score.** Long table
   `context_<dataset>.parquet` (`dataset_id, metric_id, scope, key, name, year, period, value,
   se, lower, upper, note`) and `context_places.parquet` per place. `metrics.json` has
   `"composite_score": null` and groups metrics by card (ecological value, use and pressure,
   governance). High seas are `not_applicable`; a country the source does not cover is
   `not_assessed` (null, never 0); territories inherit the sovereign's value with a flag.
   The dark-fishing table's WGI and WDI columns are dropped, so WGI counts once.
5. **Licence per dataset.** Each `datasets.json` row carries `licence` and `permissions`
   (`raw_download`, `tiles`, `derived`, `commercial`, `attribution`) from
   `pipeline/v2/common.py` `LICENCES`. Non-commercial and "not stated" sources get derived
   values only; tiles for MEOW and coral are capped at z6 when we build them.

## Consequences

- The deployed app does not read `release/v2/` yet; the UI work comes later. (2026-12-13: the v2
  app on `main` reads it.)
- v2 rebuilds take only the v2 steps on top of the v1 build cache.
- `faces.py` has two modes; the tests check the v2 pieces add up to v1 faces and that
  `add_layers` leaves v1 bytes unchanged.
- Tiles for the v2 layers are not built yet (follow-up). (Built since 2026-12-12: 8 v2 tiles.)

## How we check it still holds

- `tests/pipeline/test_v2.py`: pieces add up (relative error < 1e-9), incremental skip,
  v1 bytes unchanged, unknown layers refused, no 0 for missing values.
- After a laptop build: `git status release/` shows changes under `release/v2/` only.

# Build contracts (v1)

**[Ours]** 2026-11-13. The interfaces between pipeline, backend and frontend. Each team
member builds against this file. Change it only through the team lead.

## Paths

| Path | Owner | Notes |
|---|---|---|
| `pipeline/` | pipeline | Offline build. Own `pyproject.toml` (Python 3.12, uv). Never imported by the server. |
| `pipeline/adapters/` | pipeline (adapters) | One module per source. |
| `pipeline/build/` | pipeline (build) | Units, faces, places, sites, stats. |
| `pipeline/tiles/` | tiles | PMTiles build. |
| `release/` | pipeline writes, backend reads | The current release. Baked into the image at `/app/release`. **Never** `data/processed` (EFS mount hides it). |
| `ocean_core/` | backend | Pure Python query layer over `release/`. |
| `backend/` | backend | FastAPI app, compat endpoints, MCP at `/mcp`. `backend/board/` is now only agent registration (`/board/register`, `/board/me`) for `/evidence`; the cross-team message board was removed from v2 on 2026-12-14 (the shared v1 link still serves it). |
| `frontend/` | frontend | Vite + TypeScript + MapLibre GL JS 5. Builds to `frontend/dist/`. |
| `Dockerfile`, `build.sh` | backend | Multi-stage: node stage builds `frontend/dist`, python stage serves it. |
| `tests/` | each owner its own subfolder | `tests/pipeline`, `tests/backend`, `tests/frontend`. `tests/board` covers agent registration. |

Raw data: v1 in `../resources/Datasets` (read-only), v2 in `../resources/<folder>/`. Big
intermediates go to `.build-cache/gdsc-build/` (`GDSC_BUILD_DIR`, gitignored), not the repo. How
a release is built and shipped: [release-runbook.md](release-runbook.md).

Image budget: `release/` without tiles (tables, ~120 MB on 2026-12-13); tiles live on S3 +
CloudFront (ADR 0001) and are not in the image. Server RAM budget: 512 MB for everything, so
the server keeps only small tables in memory and reads big ones (species lists, grid tables)
per request with Parquet filters.

## Release layout

```
release/
  manifest.json            {"release": "2026-12-13.1", "created": ISO8601, "datasets": [...],
                           "layers": [...], "tiles_base_url": "https://.../releases/<id>/tiles/", "files": [...]}
  layers.json              layer registry
  datasets.json            one row per dataset: dataset_id, title, source_url, licence, version,
                           release_date, status ("available" | "upcoming"), raw_count, kept_count,
                           caveats [codes], quality (summary counts), layers [layer_id]
  caveats.json             {code: text}
  tables/
    units.parquet          unit_id:int32, eez_mrgid, eez_name, iho_sea, iho_mrgid,
                           sovereigns:list<str ISO3>, territories:list<str ISO3>,
                           un_region, un_subregion, is_high_seas:bool, area_km2:float64
                           The units are a partition (2026-12-15, [Ours]): no two share water
                           (> 0.01 km²). Where Marine Regions draws a joint regime or an
                           overlapping claim over a national piece, the joint/claim piece keeps
                           the water and the national piece is cut (pipeline/adapters/eez.py
                           `partition`); area_km2 is the cut area. unit_id stays the source MRGID.
    combos.parquet         combo_id:int32, layers:list<str layer_id>
    faces.parquet          unit_id:int32, combo_id:int32, area_km2:float64
    places.parquet         place_id, kind, name, iso3 (nullable), unit_ids:list<int32>,
                           bbox:list<float64>[4] (minx,miny,maxx,maxy, may cross antimeridian: minx>maxx),
                           parent_ids:list<str>, aliases:list<str>
    sites.parquet          feature_id, dataset_id, layer_id, name, iso3:list<str>,
                           area_km2, protected_km2, protected_share (0-1), is_gap:bool,
                           bbox:list<float64>[4]
    features_<dataset_id>.parquet   no geometry: feature_id, dataset_id, name, category, status,
                           designation, iso3:list<str>, protection_level, valid_from, attrs (JSON str), bbox
    source_counts.json     raw record counts per source (feeds /stats/summary)
  quality/<dataset_id>.json   {dataset_id, checked, categories: {uniqueness, completeness,
                           referential_consistency, outliers}: {count, fixed, flagged,
                           quarantined, examples[<=5]}}
  tiles/<name>.pmtiles     see Tiles (gitignored; published to S3)
```

IDs:
- Places: `country:FRA` (sovereign; default includes territories), `eez:<MRGID>`,
  `iho:<slug>`, `region:<m49-slug>` (e.g. `region:latin-america-and-the-caribbean`),
  `subregion:<slug>`, `highseas:<iho-slug>`, `highseas:all`. Also named groupings the
  requirement mentions: `region:arctic` (IHO Arctic Ocean + adjacent seas).
- Features: `wdpa:<SITE_PID>`, `mpatlas:<id>`, `ebsa:<slug-or-id>`, `imma:<Ident Code>`, `kba:<SitRecID>`.
- Datasets: `wdpa-mpa`, `wdpa-oecm`, `mpatlas`, `ebsa`, `imma` (2026-11-14), `kba` (2026-11-21, marine part only), `isra` (2026-12-05, marine part only, buffers left out); `gfw` (pressure, gridded: no features or layers until the map layer `gfw.fishing`).
- Layers: `wdpa.mpa.designated`, `wdpa.mpa.proposed`, `wdpa.oecm`, `mpatlas.full`,
  `mpatlas.high`, `mpatlas.other`, `ebsa`, `imma`, `kba`, `isra`. **[Ours]** 2026-12-13:
  `mpatlas.unassessed` (MPAtlas level `unknown`, no level yet) split out of `mpatlas.other`, which
  now holds only less protected zones (light, minimal, incompatible). Built in release 2026-12-13.1.
  **[Ours]** 2026-12-15 (scientific remediation, [architecture.md](architecture.md#strict-protection-the-face-model)):
  `mpatlas.unresolved` holds MPAtlas zones that share one identical polygon with a zone of a conflicting
  level class (full/high vs lower or none). Each record keeps its `protection_level`;
  `attrs.level_resolution = "unresolved_shared_geometry"` and `attrs.shared_geometry_with` name the group.
  `release/quality/mpatlas.json` has `stats.unresolved_shared_geometry` (`records`, `groups`, `km2`) and the
  check `referential_consistency.unresolved_shared_geometry`. Built in release 2026-12-15.1.
  `release/tables/mpatlas_unresolved.parquet`: `feature_id, name, protection_level, area_km2,
  unit_ids:list<int>` (one row per such record; the server counts `unresolved_records` from it).

## v2 release (2026-12-11, updated 2026-12-12)

**[Ours]** 2026-12-11 ([ADR 0013](decisions/0013-v2-layers-split-v1-faces.md),
[ADR 0014](decisions/0014-shared-sea-grid.md)). Read by the v2 app on `main` (`/api/v2/*`); not
deployed as of 2026-12-13 (live is release 2026-12-05.1).

```
release/v2/
  datasets.json        v1 row shape plus v2_addition:true, card, as_of, licence,
                       permissions {raw_download, tiles, derived, commercial, attribution}
  metrics.json         {"cards": [...], "composite_score": null, "metrics": [{metric_id, dataset_id,
                       card, label, unit, direction, ...}]}
  caveats.json, source_counts.json, quality/<dataset_id>.json   as v1
  layers.json          v2 layer registry (isa.nodules, isa.sulfides, isa.crusts, isa.apei, seamounts)
  tables/
    features_<dataset_id>.parquet  v1 feature columns plus source_id, layer_id, geometry_kind, area_km2
    faces_v2.parquet     unit_id, combo_id (v1), v2_combo_id, area_km2  (sums to faces.parquet)
    combos_v2.parquet    v2_combo_id, layers:list<str>
    seamount_stats.parquet, vent_stats.parquet   per feature: inside protected / ISA / high seas
    bioregion_faces.parquet, bioregions.parquet, places_v2.parquet   MEOW + PPOW on the faces
    coral_units.parquet  unit_id, coral_km2, coral_protected_km2, coral_highly_protected_km2, ...
    shipping_faces.parquet, port_distance_faces.parquet   0.1 degree grid spread onto faces
    grid_cells.parquet   ix:int16, iy:int16, combo_id:int32, unit_id:int32, area_km2:float32: every
                         0.1 degree cell x v1 face (sea_cells); unit_id is int32 (ids reach ~50,000)
    site_cells.parquet   ix, iy, feature_id (sites.parquet), area_km2: cell x important site
    grid_values.parquet  ix, iy, sea_km2, fishing_hours (GFW, per year), shipping_per_year, port_km,
                         coral_km2, meow_id, ppow_id; a column is all null when its source was not built
    grid_cells_v2.parquet  ix, iy, v2_combo_id, area_km2 (pieces inside ISA, APEI or seamount layers)
    grid_points.parquet  dataset_id, feature_id, name, lon, lat (vents, a point on each seamount)
    unit_neighbours.parquet  unit_a < unit_b, shared_cells: units that share or touch a 0.1 degree
                         cell (pipeline/v2/build/neighbours.py, from grid_cells; 2026-12-14). Read by
                         ocean_core.countries; missing = neighbours not_available_yet
    progress_units.parquet  unit_id:int32, group ("protected" | "highly"), year:int16 (null = no
                         year), area_km2: protected area of the unit first protected in that year,
                         overlaps once on the 0.1 degree grid (pipeline/v2/build/progress.py;
                         2026-12-14). Read by ocean_core.progress; missing = an estimate from the
                         feature tables (status "estimate")
    site_pieces.parquet  piece_id:int32, unit_id:int32 (release units.parquet), protected:bool
                         (inside wdpa.mpa.designated or wdpa.oecm), area_km2:float64 (geodesic, as
                         the faces): the sea covered by important sites, split so pieces never
                         overlap; one row per (unit, protected, set of sites). No combo ids.
                         16,384-row groups sorted by piece_id (pipeline/v2/build/site_pieces.py;
                         [Ours] 2026-12-14)
    site_piece_index.parquet  site_id (sites.parquet feature_id), piece_id: which pieces each
                         site covers; sorted by site_id in 4,096-row groups. Both read per request
                         by ocean_core.area.shortlist_what_if (row groups chosen by min/max);
                         missing = the approximate grid method
    species_catalog.parquet    one row per AphiaID: names, plain group, IUCN category, photo
    species_summaries.parquet  one row per place / site entity_id: counts, survey effort,
                         cells sampled / total, groups_json, headline_json (top 12); 1,000-row
                         groups sorted by entity_id, read one entity at a time
    species_lists.parquet      entity_id, aphia_id, records, first_year, last_year; sorted by
                         entity_id in 100,000-row groups, read per request
                         The grid_* and site_cells tables are sorted by (iy, ix) in row groups of
                         50,000 rows; read by ocean_core.area.analyze_area. grid_meta.json
                         area_tables.values_built says which grid_values columns exist.
    context_<dataset>.parquet   dataset_id, metric_id, scope (country|eez), key, name, year,
                         period, value, se, lower, upper, note
    context_places.parquet      place_id, metric_id, dataset_id, card, status
                         (available | not_assessed | not_applicable), value (null unless
                         available), year, period, se, lower, upper, note, source_key,
                         inherited_from_sovereign, percentile, n_ranked
```

Dataset ids: `isa-nodules`, `isa-sulfides`, `isa-crusts`, `isa-apei`, `seamounts`, `vents`,
`meow-ppow`, `coral-reefs`, `shipping`, `ports`, `wgi`, `iuu-index`, `dark-sar`, `ohi`, `wdi`,
`species` (OBIS speciesgrids, 2026-12-13; tables only, see [v2-app.md](v2-app.md)).
Feature ids are `<dataset_id>:<source id>`.

## Tiles

PMTiles v3, EPSG:3857 vector tiles, served from CloudFront under `tiles_base_url`
(`releases/<id>/tiles/`; the app's `/tiles/<name>.pmtiles` redirects there, ADR 0001). One file
per name, `source-layer` = name. v2 tiles: [pipeline/tiles/README.md](../../pipeline/tiles/README.md#v2-tiles).

| File / source-layer | Features | Properties |
|---|---|---|
| `land` | Natural Earth 1:10m admin-0 | `iso3` (from `ADM0_A3`), `name` |
| `eez` | One feature per EEZ (dissolved pieces) | `place_id` (`eez:<MRGID>`), `country_id` (`country:<ISO3>` of sovereign1), `name`, `sovereigns` (comma str) |
| `units` | Atomic units, for region highlight | `unit_id`, `iho_sea`, `is_high_seas` |
| `wdpa-mpa` | WDPA MPAs | `feature_id`, `name`, `status`, `designation`, `iso3`, `layer_id` |
| `wdpa-oecm` | OECMs | same |
| `mpatlas` | MPAtlas zones | `feature_id`, `name`, `protection_level`, `layer_id` |
| `ebsa` | EBSA sites | `feature_id`, `name`, `protected_share`, `is_gap` |
| `imma` | IMMA sites | same as `ebsa` |
| `kba` | KBA sites, marine part only | same as `ebsa` |
| `isra` | ISRA sites, marine part only | same as `ebsa` |
| `overlap` | Faces lying in 2+ datasets, one per unit x combination (ADR 0004) | a 1-flag per dataset (`ebsa`: 1), `datasets` (comma list), `n_ds`, `n_imp` |
| `gfw` | Fishing pressure (ADR 0006): 0.4° squares at z0-1, 0.2° at z2, the source 0.1° cells from z3 (each at most ~1 px at its first zoom); touching squares of one level merged into one polygon; zoom 0-7, overzoomed above | `lv` (0 low, 1 medium, 2 high, 3 very high: the `pressure_level` thresholds from `pressure_meta.json`). No per-cell `fi` since 2026-11-29 (merged polygons); intensities come from the API |

Zoom 0-10 (`gfw` 0-7). Simplify so each file stays small; never drop features at low zoom silently
(use coalescing, not dropping, for protected areas).

## HTTP API (backend)

All JSON. Errors: `{"error": {"code": "...", "message": "...", "hint": "..."}}`.

| Route | Returns |
|---|---|
| `GET /health` | `{"status":"ok","release": "..."}` instantly; never touches data |
| `GET /api/places?q=&kind=&limit=` | `{"places":[{place_id, kind, name, iso3, bbox}]}`; search by name/alias/ISO3, case and accent insensitive |
| `GET /api/places/{place_id}` | place + `unit_ids` count + `parent_ids` |
| `GET /api/datasets` | `datasets.json` rows |
| `GET /api/indicators?place_id=a&place_id=b&layers=...&include_territories=true` | One combined scope over the union of places: `{scope, release, indicators: [IndicatorResult]}` for `pct_protected`, `pct_highly_protected`, `pct_important_protected`, `pressure_level`. **[Ours]** 2026-12-12: `include_disputed=false` (default) leaves "Overlapping claim" pieces out of country/territory scopes ([ADR 0016](decisions/0016-disputed-waters-excluded.md)); `scope` adds `include_disputed`, `disputed_available`, `disputed_excluded`, `disputed_included`. `pct_protected` adds `share_mpa`, `share_oecm`, `share_mpa_and_oecm`. **[Ours]** 2026-12-13: `pct_highly_protected` adds `share_less_protected` and `share_unassessed` (same assessed area, each spot once at its best level) when the release has the `mpatlas.unassessed` layer. `/api/compare`, `/api/gaps`, `/api/well-protected`, `/api/overlap` and the matching MCP tools take `include_disputed` too |
| `GET /api/gaps?place_id=...&dataset=ebsa` | `{sites: [sites.parquet rows]}` paged |
| `GET /api/quality` | all quality reports |
| `GET /api/analysis-export?place_id=...&view=gaps\|well-protected\|overlap\|off&dataset=&format=csv\|json` | **[Ours]** 2026-12-07: the analysis view as a table: `summary` (report rows) + every `sites` row the view lists (all pages); no place = the world. CSV: summary table, blank line, sites table. MCP `export_analysis`. 2026-12-11: `view=gaps-share` (retired) is read as `gaps` and `gap_share` is ignored, so old calls still work |
| `POST /api/upload` | kept from starter + upload id + quality findings + size cap |
| Compat (starter): `/countries`, `/countries/{iso3}/summary`, `/stats/summary`, `/quality/report`, `/regions` | Same shapes as the starter code, computed from `release/` |
| `/mcp` | FastMCP, stateless streamable HTTP, tools mirror the routes |
| `/llms.txt`, `/api/openapi.json` | how to use the API |
| `/tiles/*`, `/stac/*` | static release files, Range support, long cache headers |
| `/` | `frontend/dist` |

IndicatorResult (as in plan.md): `indicator, value (0-1 or null), numerator_km2,
denominator_km2, data_coverage, status ("ok"|"partial"|"not_assessed"|"not_available_yet"),
scope, datasets, release, method, caveats[codes]`. A missing value is `null` with a status,
never 0. **[Ours]** 2026-12-15 (release 2026-12-15.1): `pct_highly_protected` has ONE denominator,
the scope's sea area (`denominator_km2` = `scope.area_km2`); `data_coverage` is the share of the
recorded protection (WDPA designated/OECM or any MPAtlas zone) whose MPAtlas level is resolved
(fully/highly or less protected): `ok` at >= 0.999, `partial` below, `not_assessed` (value null) when
protection is recorded but none of it is resolved; with no protection recorded in either source the
value is 0, status `ok`, `data_coverage` 1.0 and caveat `no_protection_recorded`. Additive fields:
`share_less_protected`, `share_unassessed`, `share_unresolved` (shares of the scope area),
`unresolved_km2`, `unresolved_records` and `breakdown` (km², keys `wdpa_s, wdpa_r, wdpa_l, wdpa_u,
wdpa_n, other_s, … other_n`; `wdpa_` = inside WDPA designated/OECM, `other_` = outside;
`s` full/high > `r` unresolved > `l` less protected > `u` MPAtlas zone without level > `n` no MPAtlas
record; the 10 cells add up to the scope area). New caveat codes: `strict_known_level_share`,
`mpatlas_unresolved_shared_geometry`, `mpatlas_strict_outside_wdpa`, `no_protection_recorded`
(`highly_protected_assessed_units_only` is gone). Drawn areas (`/api/v2/area`) use the same function. `pressure_level` is `not_available_yet` while the release has no pressure tables.
With them ([ADR 0006](decisions/0006-gfw-pressure-in-build.md)), `value` is AIS fishing hours per km² per
year, plus `level` (`low` / `medium` / `high` / `very_high`), `unit` (`hours/km2/year`),
`fishing_hours_per_year`, `share_in_protected`, `share_in_highly_protected` (0–1, null when no
fishing was recorded), `window` and `level_thresholds`. `numerator_km2` is null for pressure.

Pressure tables (release/tables, written by `pipeline.build.pressure`):

| File | Columns |
|---|---|
| `pressure_faces.parquet` | `unit_id`, `combo_id`, `geartype`, `fishing_hours` (mean per year over the window) |
| `pressure_sites.parquet` | `feature_id`, `fishing_hours` (per year), `fishing_intensity` (h/km²/yr) |
| `pressure_meta.json` | `window`, `years`, `fishing_hours_per_year_source` / `_assigned`, `share_assigned`, `level_quantiles`, `level_thresholds` |

**[Ours]** 2026-11-29 (API/MCP sync review): every important site in `GET /api/gaps` and
`GET /api/sites/{dataset}/{id}` (MCP `get_gaps`, `get_site`) carries `fishing_hours` (per year,
whole site) and `fishing_intensity` (h/km²/yr), `null` when the release has no pressure tables.
**[Ours]** 2026-12-14 (partner theme 4, PT-4.2): the report and analysis exports (`GET /api/report`,
`GET /api/analysis-export`, MCP `get_report`, `export_analysis`) carry `cite_as`, a plain citation
line with the release, `/methods` and `/data` (base `PUBLIC_BASE_URL`, relative when unset). In
the CSV it ends the second comment line (`# release …, generated …; cite as: …`), so the line
count and header position stay the same.
**[Ours]** 2026-12-14 (PT-6.3): both also take `lang=en|fr` (default `en`). French changes only the
notes a person reads: `disclaimer`, the `*_rule` texts, `cite_as`, the CSV comment lines and the
"Combined (N places)" label. Column names, JSON keys, ids, statuses and numbers are the same in every
language. MCP `get_report` / `export_analysis` have no `lang`: agents translate the JSON themselves.

The report export (`GET /api/report`, MCP `get_report`) adds `pressure_class` (the level),
`fishing_hours_per_year`, `fishing_share_in_protected` and `fishing_share_in_highly_protected`
next to `pressure_level`. The MCP instructions (also the Ask chat's prompt) and `/llms.txt`
explain pressure and its AIS caveat. `tests/backend/test_sync.py` fails when the API models,
MCP tools, `/llms.txt` and the chat tools drift apart (tool list, indicators, dataset and layer
ids, views, upload limits, site fields, caveat dates).

Indicator defaults (v1):
- protected layers = `wdpa.mpa.designated` + `wdpa.oecm` (not proposed).
- highly protected = `mpatlas.full` + `mpatlas.high` over the whole scope area (since 2026-12-15.1;
  before, over the units of countries with any MPAtlas record). `not_assessed` only when protection is
  recorded but none of it has a resolved MPAtlas level.
- important layers = `ebsa`, `imma`, `kba`, `isra` (`isra` since release 2026-12-05.1). `pct_important_protected` = area share.

## v1.1 additions (2026-11-14 review)

**[Ours]** 2026-11-14. Backend changes shipped for the UX review; frontend + mock consume them.

Product name: **Ocean Protection Gaps** (FastAPI title, MCP server name, `/llms.txt` H1,
Swagger). Internal ids/packages/services stay `gdsc-ocean`.

Error shape is now uniform everywhere: `{"error": {"code", "message", "hint"}}` only, with
**no** top-level `detail`, on `/api`, `/mcp`, `/board` and `/evidence`. The starter-compat endpoints
(`/countries`, `/stats`, `/quality/report`, `/regions`, `/health`) keep a top-level `detail`
too, for the starter clients and the challenge harness.

New / changed endpoints:

| Route | Returns |
|---|---|
| `GET /api/places?q=` | now `{"places":[...], "did_you_mean":[PlaceSummary...]}`. Fuzzy (typos), accent/case-insensitive, endonym + demonym aliases for ~40 coastal states; sorted country, eez, sea, region. `did_you_mean` filled only when `places` is empty. Each place carries `label_point` `[lon,lat]`. |
| `GET /api/places/{id}` | adds `sea_area_count`, `territories_included`, `area_km2_with_territories`, `area_km2_without_territories`, `label_point`; **[Ours]** 2026-11-29 `home_bbox` (only for a country with territories: its plain "<X> Exclusive Economic Zone" plus home pieces touching it, so the map frames Denmark on the North Sea, not Greenland; stats still follow `include_territories`). `id=world` ("World ocean") covers the whole ocean. **[Ours]** 2026-12-12: `area_km2` leaves disputed waters out; `disputed_available` and `disputed_excluded` name them. Bare ISO3 (`FRA`) and `world` accepted. |
| `GET /api/gaps` | **[Ours]** 2026-11-14: `dataset` defaults to all important datasets (was `ebsa`); `is_gap` = `protected_share < 0.001` (`gap_rule` in the response); `total` counts every page. |
| `GET /api/sites/{dataset}/{site_id}` | one important-area site: `{dataset, id, name, area_km2, bbox, protected_share, is_gap, places:[{id,name}], release}` (later also the MPAtlas level fields and `fishing_hours`, `fishing_intensity`); 404 `site_not_found`. MCP `get_site`. Also MPAs/OECMs (`kind: protected`) and, **[Ours]** 2026-12-13, seamounts and vent fields (`dataset` `seamounts`/`vents`, `kind` `seamount`/`vent`, plus `depth_m`, `peak_depth_m`, `active`, `in_mining_claim`, `mining_types`). Site key forms: [architecture.md](architecture.md). |
| `GET /api/indicators` | adds `compact=true` (scope lifted to top level once), `inline_caveats=true` (caveats as `{code,text}`), `fields=` (keep only chosen indicators). `layers` accepts dataset ids too (`wdpa-mpa`, `ebsa` expand to their layers). `pct_important_protected` = EBSA + IMMA + KBA (marine part). |
| `GET /api/caveats` | adds `groups` (codes by dataset, plus `general`) and `high_impact` (caveats that change the headline). |
| `GET /api/help` | UI help strings: upload limits (from `ocean_core.uploads`), indicator definitions naming the currently-released important datasets, and the standing banner. One source for UI + docs. `glossary` (MCP `get_glossary`). `how_to` **[Ours]** 2026-12-03: `[{id, task, steps}]` task guides naming the page's controls in quotes (`ocean_core/howto.py`; same text as MCP `get_how_to`, `/llms.txt` "Using the web map" and the chat's how-to answers). |
| `GET /api/map-link` | base from `PUBLIC_BASE_URL` (default `https://d31hwvaa0dwkwk.cloudfront.net` in the image); never the request host unless env unset AND `X-Forwarded-Proto-Edge` present. |
| `GET /stac/catalog.json`, `/stac/collections/{id}.json` | derived from `datasets.json` at load time (release ships no `stac/`). |
| `GET /.well-known/mcp.json` (+ `/.well-known/mcp`) | MCP discovery: name, transport `streamable-http`, endpoint, tool list. |
| `GET /mcp` (and `/evidence/mcp`) | JSON 405 with `Allow: POST` and a hint to POST JSON-RPC. |

Caching: `GET /api/*` (except `/api/upload`) sends `Cache-Control: public, max-age=300` and
an `ETag` of the release id plus a hash of the server code (`"<release>.<code>"`); `If-None-Match`
gets a 304. CloudFront caches these for the same 5 min (ADR 0005). `/llms.txt` notes there is no rate
limit. UI page GETs that did not come through the CDN edge (no `X-Forwarded-Proto-Edge`) get a
301 to `PUBLIC_BASE_URL`.

MCP tools added: `get_report`, `get_site`, `upload_geojson` (same limits/validation as
`POST /api/upload`). Server name is **Ocean Protection Gaps**. **[Ours]** 2026-12-03: `get_how_to`
(how to do tasks in the web map; same list as `GET /api/help` `how_to`).

Id mapping accepted by the API (documented in `/llms.txt` too):

| Input in `layers` / `place_id` | Resolves to |
|---|---|
| layer id `wdpa.mpa.designated`, `ebsa`, `imma`, `kba` | that layer |
| dataset id `wdpa-mpa`, `wdpa-oecm`, `mpatlas`, `ebsa`, `imma`, `kba` | every layer the dataset registers |
| bare ISO3 `FRA` | `country:FRA` |
| `world` | the whole-ocean place |

`label_point` is the centre of the bounding box of the place's **largest atomic unit** (a
representative point of the biggest polygon), derived from the eez feature table. It avoids
the whole-world-bbox centroid that put France in the Gulf of Guinea. For a country with large
offshore territories (France) it anchors on the largest EEZ unit, which may be an overseas
EEZ; if the UI needs a metropolitan anchor it should carry its own label coordinate.

## UI (frontend)

Reads only the HTTP API above and `/tiles/*`. URL state: `?place=country:FRA,eez:123&layers=...&cat=...`.

**[Ours]** 2026-12-03 (eval 12-02 fixes,):
- 2026-12-11: the "Gaps: under X%" view (`?view=gaps-share&gapshare=`) is retired; old links
  open the "Gaps: no overlap" view. `GET /api/map-link` still accepts `view=gaps-share` and
  `gap_share` (no longer documented) and returns a `view=gaps` link; MCP `map_link` and
  `export_analysis` no longer take `gap_share`. Any threshold is still available from
  `GET /api/gaps?max_share=` and MCP `get_gaps`.
- `?at=lon,lat,zoom` is written on every pan or zoom, also with a place or site picked
  (replaceState only); on load it wins over the place's or site's fit. Left out only for the
  untouched world view with nothing picked. `GET /api/map-link` and MCP `map_link` accept
  `center` + `zoom` together with `place_id` or `site` for the same link.
- Map tools under the zoom buttons: Link, **Draw area** (starts drawing only; the banner on the
  map has Finish and Cancel, Esc cancels) and **Upload** (the Data tab's file picker).
- An upload (or drawn area) switches its layer on, zooms to it, opens the Place tab and lists
  it as one removable row under the datasets in Map layers. "only" and "Overlap only" apply to it: in
  "Overlap only" its fill is the part inside every visible data group (computed in the
  overlap worker from the tiles in view), its outline stays.
- `#toast` (`frontend/src/toast.ts`, `role="status"`): a short confirmation after a layer,
  category, All/None, layer mode, analysis view, gap rule or type, territories toggle, place
  pick, link copy, upload and download ("Downloaded ocean-protection-report-<release>.csv").
  The report links carry `download="ocean-protection-report-<release>.csv|.json"`.
Required visible parts and the exact requirement they cover are in
[requirements.md](requirements.md) and [requirements-trace.md](requirements-trace.md).

**[Ours]** 2026-12-03 (eval 2026-12-02 fixes #6, #8, #9, #10):

- Static geo files shipped with the app (mock and real data alike) under `/geo/`:
  `country-labels.geojson` (country names) and `world-regions.geojson` (the "World regions"
  layer: 7 continents from Natural Earth admin-0 dissolved by `CONTINENT`, 5 oceans from Natural
  Earth marine polygons, `featurecla = ocean`; features `{kind: continent|ocean, name}` plus
  `{kind: label, region, name}` points; ~150 KB, loaded when the layer is turned on). Rebuild with
  `uv run --project pipeline python -m pipeline.build.world_regions`. Display only: no figure uses it.
- `?layers=` also takes `world-regions` (aliases `regions`, `world regions`). It is not a
  dataset, so `/api/datasets` does not list it; `/api/map-link` and the MCP `map_link` tool pass
  it through. The chat's `set_filters` turns it on when `layers` names `world-regions`, and otherwise
  leaves it as the user set it (2026-12-03, [Ours]).
- Display menu (header, `display.ts`): theme `gap-theme` (`light` | `dark`, absent = Auto),
  text size `gap-text-size` (90 | 110 | 125, absent = 100) and map colours `gap-palette`
  (`cb`, absent = standard) in localStorage, not in the URL (a reader's preference, not part of
  a shared view). An inline script in `index.html` sets `<html data-theme>` and the root font
  size before first paint; `style.css` defines the dark tokens under `:root[data-theme="dark"]`.
  The colour-blind-safe palette is `CB_COLORS` next to `DEFAULT_COLORS` in `layers.ts`;
  `COLORS` is the one in use.

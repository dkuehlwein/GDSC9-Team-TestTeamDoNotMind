# Architecture: how the data is wired

**[Ours]** 2026-12-13, the team ("there have been multiple issues now; do we document how things
are connected?"). One page for how data flows from the raw datasets to every screen and agent,
and the id and scope rules every part must share. Read it before touching a panel, an endpoint
or a release table. The plain-English version for users is the "Where the numbers come from"
section of `/methods` (`wiringDiagram()` in `frontend/src/v2/methods-diagrams.ts`).

Details live elsewhere and are not repeated here: release file formats in
[contracts.md](contracts.md), v2 endpoints in [v2-app.md](v2-app.md), routes and UX in
[product-vision.md](product-vision.md), AWS in [infrastructure.md](infrastructure.md).

## Data flow

```mermaid
flowchart LR
  subgraph laptop["Build laptop (never the server)"]
    raw["Raw datasets<br/>WDPA, MPAtlas, EBSA, IMMA, KBA, ISRA,<br/>GFW, OBIS speciesgrids, v2 context"]
    p1["pipeline/<br/>one adapter per dataset,<br/>faces, sites, tiles"]
    p2["pipeline/v2/<br/>sea grid, deep sea,<br/>context, species"]
    raw --> p1 & p2
  end
  subgraph rel["release/ (baked into the image)"]
    t1["tables/*.parquet<br/>places, units, faces, sites,<br/>features_&lt;dataset&gt;, pressure"]
    tiles["tiles/*.pmtiles"]
    t2["v2/tables/*.parquet<br/>grid, site_cells, context_*,<br/>seamount/vent stats, species_*"]
  end
  p1 --> t1 & tiles
  p2 --> t2
  subgraph server["Server (FastAPI, under 512 MB)"]
    core["ocean_core/<br/>Release + V2Release:<br/>every figure is computed here"]
    rest["/api, /api/v2 (REST)"]
    mcp["/mcp (MCP tools)"]
    chat["Ask chat (tools)"]
    core --> rest & mcp & chat
  end
  t1 & t2 --> core
  tiles --> tilesrv["/tiles/*.pmtiles<br/>/api/tiles.json"]
  subgraph ui["frontend/src/v2 (Vite + MapLibre)"]
    map["Map layers"]
    panels["Place details:<br/>Summary, Full context,<br/>Wildlife &amp; sites, site dossier"]
    pages["/, /plan, /research, /data, /methods, /play"]
  end
  tilesrv --> map
  rest --> panels & pages & map
  mcp --> agents["Researchers' agents"]
```

Rules this rests on: the pipeline runs offline only; the
server reads the release and never fetches or rebuilds data (except live OBIS for drawn areas);
no number is computed in the browser, so every panel, MCP tool and chat
answer goes through the same `ocean_core` function and shows the same figure.

## Ids

### Place ids (`?place=`, `place_id=`)

| Kind | Form | Example | Source |
|---|---|---|---|
| whole ocean | `world` | `world` | built in |
| region / subregion | `region:<slug>`, `subregion:<slug>` | `region:africa` | `places.parquet` |
| country | `country:<ISO3>` (sovereign, incl. overseas waters) | `country:FRA` | `places.parquet` |
| territory | `country:<ISO3>` with kind `territory` | `country:ABW` | `places.parquet` |
| national waters | `eez:<MRGID>` | `eez:8493` | `places.parquet` |
| named sea | `iho:<slug>` | `iho:north-sea` | `places.parquet` |
| high seas | `highseas:<slug>` | `highseas:north-atlantic-ocean` | `places.parquet` |
| ecosystem | `bioregion:<id>` (v2 only) | | `v2/tables/places_v2.parquet` |
| drawn area | `drawn` (browser only, never sent) | | `area.ts` |

A country or territory leaves out disputed waters by default in **every** figure
([ADR 0016](decisions/0016-disputed-waters-excluded.md)): `ocean_core.places.place_units` is the
one place that decides which units a place covers. Precomputed per-place tables must use it too
(the species build did not until 2026-12-13, see below). Only the classic `/v1/` view has the
"include disputed waters" toggle (`disp=1`); the main app always uses the default.

### Site keys (`?site=`, `site_id=`)

Always `<layer>:<id>`. Build one with `siteKey()`, read one with `parseSiteParam()`
(`frontend/src/v2/urlstate.ts`); on the server `ocean_core.species.resolve_site()` and
`ocean_core.gaps.get_site()` accept every form below.

| Layer | Site key | Tiles and `features_*.parquet` carry | Resolved by `GET /api/sites/{layer}/{id}` | Wildlife count of its own |
|---|---|---|---|---|
| EBSA | `ebsa:WC_13` | same | `sites.parquet` | yes |
| IMMA | `imma:08NEATLO232424IMMA` | same | `sites.parquet` | yes (+ Known for) |
| KBA | `kba:48` | same | `sites.parquet` | yes |
| ISRA | `isra:ISRA1ATA0711` | same | `sites.parquet` | yes (+ Known for) |
| MPA | `wdpa-mpa:555637887` | `wdpa:555637887` | `features_wdpa-mpa.parquet` | from the 2026-12-13 species build* |
| OECM | `wdpa-oecm:<id>` | `wdpa:<id>` | `features_wdpa-oecm.parquet` | from the 2026-12-13 species build* |
| Seamount | `seamounts:S1` | same | `v2/tables/seamount_stats` + `features_seamounts` (since 2026-12-13) | from the 2026-12-13 species build* |
| Vent field | `vents:<slug>` | same | `v2/tables/vent_stats` + `features_vents` (since 2026-12-13) | from the 2026-12-13 species build* (the one cell it lies in) |

\* **[Ours]** 2026-12-13: MPAs, OECMs, seamounts and vents get species counts of their own.
`python -m pipeline.v2.build.grid --only species-sites` writes the build-only
`$GDSC_BUILD_DIR/v2/grid/species_site_cells.parquet` (site key x 0.1° cell; points take the one
cell they lie in), and the species adapter counts those sites next to `site_cells`. `site_cells`
itself and `analyze_area` still cover important sites only. A release built before that (or a
site mapped only as a point with no cell) says "Not measured". The server reads
`species_summaries.parquet` one entity at a time (~33,000 rows would be ~230 MB as dicts).

The only key that differs from the tile id is WDPA: one `wdpa:` id is shared by MPAs and OECMs,
so the layer goes in front. `species_summaries.entity_id` uses the important-site
`feature_id` and the place ids above. Shortlists (`?short=`), Field Brief `site_ids` and
`/play` candidates use important-site keys only.

## Scope rule (every panel)

**[Ours]** 2026-12-13 (Summary showed animals, Wildlife showed nothing):

1. **No site selected:** every card is for the place (`?place=`, or the whole ocean).
2. **Site selected:** on Summary the site's own key figures come first (`#site-dossier`, "Key
   figures · For <site> itself"), including "Wildlife at this site". Everything measured only per
   place (Summary indicators, Full context cards, gap list, seamounts, vents) sits in one folded
   section **"<place name> as a whole"** that calls it the surrounding region once
   (`placeFold()` in `details.ts`, 2026-12-14). It is folded on Summary and open on Full
   context (the tab has nothing else).
3. **A site with no figure of its own** (in this release) says "Not measured" (`status: not_assessed`, counts
   `null`). It never borrows the place's number into a site card. On the Wildlife tab the
   region's animals follow under their own "Wildlife in <place>" heading.
4. **Names, never ids:** headings use the resolved site or place name (API `name`, then the
   map popup's preview); a raw key is never shown.
5. **A site's places come from its sea units** ([Ours] 2026-12-14, scientific review): the
   countries, territories and high seas of an important site are the places whose
   `place_units` (disputed waters left out, territories per `include_territories`) contain the
   units its sea lies in, never `sites.iso3` (empty for every EBSA and ISRA). The shortlist
   (`/api/v2/shortlist`, MCP `shortlist_what_if`) and the priorities leaderboard use this rule.
   On `/plan`, `?place=` is the shortlist's default scope when a shortlisted site lies in it.

`/api/v2/species` returns `scope: "site" | "place"` so clients can label the figures.

## Which endpoint feeds which panel

| Screen / panel | Scope | Endpoints |
|---|---|---|
| `/map` header | site, else place | `/api/sites/{layer}/{id}`, `/api/places/{id}` |
| Site key figures (Summary) | site | `/api/sites/{layer}/{id}`, `/api/v2/species?site_id=` |
| Summary tab | place (folded "<place> as a whole" with a site) | `/api/indicators`, `/api/gaps` (gap count and MPAtlas levels), `/api/v2/species?place_id=` (no site only), `/api/v2/drivers?place_id=` ("Against the 30% goal", countries, territories and EEZs, no site only) |
| Full context tab | place | `/api/v2/context?place_id=` |
| Wildlife & sites tab | site, else place; lists are place | `/api/v2/species`, `/api/gaps`, `/api/v2/deep-sea?kind=seamount\|vent&place_id=` |
| Field Brief / evidence banner | place (+ site for briefs) | `/api/v2/briefs`, `/evidence/findings?place_id=` |
| Drawn area | drawn polygon | `POST /api/v2/analyze-area`, `POST /api/v2/species/area` (live OBIS) |
| Map layers | tiles | `/api/tiles.json`, `/tiles/*.pmtiles`; country shades `/api/v2/choropleth` |
| `/` Home band | world | `/api/indicators`, `/api/gaps`, `/api/v2/progress` (protection over the years, world) |
| `/plan` | scope switch; `?place=` limits the leaderboard to that place | `/api/v2/priorities` (`place_id=` from `?place=`), `/api/v2/shortlist`; compare table `/api/compare` (`with_neighbours=true` for `?view=compare&place=`), `/api/v2/context` |
| CSV download | place | `/api/indicators`, `/api/v2/context` |

## Strict protection: the face model

**[Ours]** 2026-12-15 (scientific remediation, release 2026-12-15.1; reviewer audit of release
2026-12-13.2). One implementation, `ocean_core/indicators.py::strict_result`, serves v1, v2, REST,
MCP, CSV exports, drawn areas (`ocean_core/area.py::analyze_area`), progress, compare, drivers and
the Ask chat. Each face of the atomic overlay has two dimensions:

- **WDPA**: inside a designated MPA or OECM (`wdpa_`) or not (`other_`).
- **Best MPAtlas level**, in this precedence: `s` fully/highly protected > `r` unresolved
  (`mpatlas.unresolved`: zones sharing one identical polygon with conflicting level classes) >
  `l` less protected (light, minimal, incompatible) > `u` MPAtlas zone without a level > `n` no
  MPAtlas record.

That gives the 10 `breakdown` cells (km²), which add up to the scope area (the units' area, as for
`pct_protected`; the build's face-sum residual is in `other_n`). `other_n` is "no protection
recorded in either source", never "unprotected".

- `pct_highly_protected` = (`wdpa_s` + `other_s`) / scope area. One denominator: MPAtlas rates
  protected areas, not water, so the old "assessed waters" denominator was meaningless.
- `data_coverage` = (`s` + `l` cells) / (scope area − `other_n`): the share of recorded
  protection whose level is known. `ok` >= 0.999, `partial` below; `not_assessed` (null) when
  protection is recorded but none of it is resolved; 0 with `ok` and `no_protection_recorded` when
  nothing is recorded.
- `r` is never counted as strict; it is reported as `share_unresolved`, `unresolved_km2` and
  `unresolved_records` (from `release/tables/mpatlas_unresolved.parquet`).
- WDPA and MPAtlas stay independent measurements: `other_s` (MPAtlas strict outside WDPA, e.g.
  Portugal's Azores network) is counted and flagged (`mpatlas_strict_outside_wdpa`), never capped.
  **[Ours]** 2026-12-15, source disagreement: the MPAtlas export (Sept 2026, the *older* snapshot)
  holds the Azores network (`mpatlas:6024` North Azores, 157,987 km², designated 2024-10-17,
  implemented 2026-01-01, no `wdpa_pid`) that WDPA (Dec 2026) lacks, so Portugal is 4.5% designated
  but 9.5% strict (`other_s` 150,190 km²); Samoa's 2025 network likewise (0.1% designated, 25.6%
  strict, all `other_s`). This is different source coverage and reporting processes, not an error
  and not only snapshot dates.
- Important sites (`pipeline/build/sites.py::mpatlas_levels`): `highly_protected_km2` = site ∩ `s`;
  `mpatlas_assessed_km2` = site area − site ∩ recorded protection + site ∩ (`s` ∪ (`l` − `r`)), so
  only protected parts with level `u`, `r` or `n` are unknown. `ocean_core.release.mpatlas_level`
  then applies (share over the whole site, coverage = assessed / area): share >= 0.3 →
  `well_protected`; coverage 0 and no strict area → `not_assessed`; coverage < 0.99 →
  `partly_assessed`; else `not_well_protected`.
- Unresolved groups found in the Sept 2026 export (`release/quality/mpatlas.json`
  `stats.unresolved_shared_geometry`): 11 records in 3 polygons, 6,736 km²: S-H Wadden Sea (DEU,
  zones 3859 full + 3860/3861 incompatible, 4,602 km²; the real no-take zone is ~125 km² on the
  park's own site), Bahía de Loreto (MEX, zones 25-27, 2,074 km²) and Psathoura / Northern Sporades
  (GRC, zones 3075-3079, 60 km²). Great Barrier Reef Coast (AUS, 118 km²) was suspected but its
  shapes are not identical, so it is not flagged.
- World figures are **provisional** until the remaining geometry-quality checks are done.

## Bugs this page exists to stop

All 2026-12-13 unless noted, [Ours]:

- **Disputed waters double counted** (2026-12-12 ADR 0016): some figures included
  overlapping claims, others not. Fixed with one `place_units`.
- **Shortlist labelled coastal sites "High seas (ABNJ)" and over-credited small sites**
  (2026-12-14, scientific review WP2): places came from the empty `sites.iso3` (1,274 sites with
  national waters), `?place=` was not the shortlist scope, and the 0.1° grid spread a site over
  its cells (`kba:45472`, 1.416 km² with 1.415 km² protected, gained 1.394 km²). Fixed with places
  from the site's units (rule 5 above) and exact site pieces (`release/v2/tables/site_pieces.parquet`).
- **Wildlife tab showed whole-ocean animals for a site**: it asked with the place.
- **Threatened count missing**: the species snapshot had no Red List column.
- **Camera/URL races**: several code paths moved the map. Fixed with one `moveCamera()`.
- **"Inspect site details" on an MPA opened the EEZ**: the popup sent `wdpa:<id>`.
- **Saguenay marine park** (this page's PR): Summary showed the Canadian EEZ's 10,908 kinds as if
  they were the park's, the Wildlife tab showed "0 kinds / None recorded" under
  "Wildlife in wdpa-mpa:555637887". Causes: Summary always asked with the place; the species
  API did not resolve MPA names and has no count for MPAs; `not_assessed` rendered as 0.
- Found in the same audit and fixed: seamount and vent sites resolved only from a map popup
  (a reload or the Wildlife-tab list lost them); the species build gave countries their
  disputed waters (needs a species rebuild to show); `/methods` said species were matched on a
  5 km H3 grid by polygon intersection, but the build places records on the 0.1° sea grid.
- **Strict protection over a country proxy** (2026-12-15, scientific remediation): a unit counted
  as "MPAtlas assessed" when its territory code appeared on any MPAtlas record. 3.07 M km² of
  MPAtlas full/high area fell out of the numerator (Ross Sea and South Orkney on the high seas;
  Cocos, Christmas and Heard coded AUS; Guam coded MNP), and any one record marked a whole country
  "checked" (Japan 100%). Sites, drawn areas, progress, drivers and compare inherited it. Fixed with
  the face model above; the S-H Wadden Sea / Bahía de Loreto shared polygons are `unresolved`.
- **Joint regime water counted twice** (2026-12-15, release 2026-12-15.2): Marine Regions draws
  each joint regime area on top of the national EEZ x IHO pieces it is shared from, so on
  2026-12-15.1 the units overlapped by 228,450 km² (geodesic; 30 pairs, e.g. Senegal /
  Guinea-Bissau 34,151 + 29,309 km², Iceland / Norway (Jan Mayen), Uruguay / Argentina) and a
  claim piece overlapped the Greek EEZ (Egypt / Libya, 563 km²). That water counted twice in the
  world, region and even one-country totals (its EEZ piece + the joint piece). Fixed in
  `pipeline/adapters/eez.py::partition`: the joint regime (then claim) piece keeps the water and
  is cut out of the pieces under it; unit ids are unchanged, 28 pieces lost area, all others are
  byte-identical. Remaining overlap: 0 pairs above 0.01 km². The eez/units tiles use the same cut.
  World sea area 362,893,706 → 362,665,265 km². Checks: `tests/pipeline/test_adapters.py::
  test_eez_units_are_a_partition`, `tests/backend/test_units_partition.py`.

## Open follow-ups

- Species counts for MPAs, OECMs, seamounts and vents: code merged 2026-12-13, the numbers
  arrive with the next laptop species build (`SPECIES=1 pipeline/build_release_v2.sh`, or the two
  commands in [v2-app.md](v2-app.md)).
- A `?site=` link without `?place=` uses the whole ocean as the surrounding region. Defaulting
  to the site's first country would touch the camera rule in [v2-app.md](v2-app.md).
- `/api/v2/species` `include_territories` changes only Known for; recorded counts are
  precomputed with territories included.

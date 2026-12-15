# v2 app: routes, API and pieces

**[Ours]** 2026-12-11 (updated 2026-12-12), the team: v2 core is merged to `main` (originally
built). Visual direction: plain English first, official terms in
brackets. Product story and target UX/routes: [product-vision.md](product-vision.md). How data,
ids and scopes are wired end to end: [architecture.md](architecture.md). Data:
[ADR 0013](decisions/0013-v2-layers-split-v1-faces.md),
[ADR 0014](decisions/0014-shared-sea-grid.md), [contracts.md](contracts.md) "v2 release". The
`/play` game (Ocean Case Files) uses the same public API, so everything the v2 UI shows comes
from it (no logic only in the browser).

## Routes

The automated grader and existing v1 evals point to `/v1/`, while the redesigned 3-act app lives at clean top-level routes (see [product-vision.md](product-vision.md)):

| Path | What |
|---|---|
| `/` | Home (Act 1): global 30×30 reality band, 4-page guide with the 3 pillars (`Wildlife value`, `Human use`, `Governance`), 4 Field Brief teasers, and conditional shortlist resume bar. |
| `/map` | Explore Map (Act 2 — Inspect): decluttered Layer Studio (`Plain English (Acronym)`), consolidated map toolbar (`Ask the map`, `Draw area`, `Upload GeoJSON`, `World`, `+`/`−`), 3-pillar Place Details with High Seas international-waters framing, Field Evidence banner, and `+ Shortlist`. |
| `/plan` | Plan 30×30 (Act 2 — Prioritize): unified 3-pillar screening ranking ("Which areas deserve a closer look?"; a first screen, not advice) (`GET /api/v2/priorities`) across Wildlife sites / Ocean ecosystems / Deep-sea features, 4 strategy presets, pillar & dataset weights, weakest-link multi-country & High Seas rules, 30×30 shortlist gauge (`localStorage` + `?short=`), honest-limits bridge, and secondary country comparison disclosure. |
| `/research` | Research (Act 3 — Local Evidence): 3-step verification guide, conditional Shortlist Bridge (`Copy AI research prompt for my shortlist`), Featured Field Briefs (`?brief=<id>`), and native Live Shared Evidence Record (`GET /evidence/findings`). |
| `/data` | Data & Methods (renamed from Data & API 2026-12-13): section bar of three pill links shared with `/methods` (`Sources & Licences` · `Methodology` · `API, MCP & GIS`); hub (`Sources & Licences` with human category filters & plain-English expandable Quality check + `API, MCP & GIS` deep-linked via `/data#api` with live MCP playground). |
| `/play` | Ocean Case Files (Act 2 game): list of cases. A case is played on `/map?case=<id>` (case panel at the top of the side panel). See "Ocean Case Files" below. |
| `/v1/` | Classic v1 map (`/v1` redirects 301 → `/v1/`). |
| `/v2`, `/v2/*` | Legacy redirects (302) to the real routes above (`/v2?page=priorities` → `/plan`, `agents` → `/research`, `data` → `/data`, default/map args → `/map`). |

Shared URL params: `place`, `layers`, `lens`, `tab` (`summary | context | sites`), `opacity`, `mode` (`stack | overlap`), `at`, `site`, `view` (Plan scope), `brief` (`/research?brief=<id>`, also accepts legacy `view=brief:<id>`), `short` (at most 25 site ids, comma-separated, synced with `localStorage`), `scope` (shortlist gauge target), and `case` (the open Ocean Case Files case, on `/map` and `/play`).

### Where the map points (camera rule)

**[Ours]** 2026-12-13 ("Open on Map" on Home sometimes framed the place and sometimes stayed on the globe; map jumps had been fixed one entry at a time). Every camera move on the main app goes through one function, `moveCamera()` in `frontend/src/v2/places.ts`, with one rule:

1. **The newest request wins.** Each request takes a ticket. A request still waiting for its place or site lookup gives up when a newer request has come in, or when the user drags, wheels, pinches or presses `+`/`−`. A slow lookup never moves the map after something newer did.
2. **In-app moves never read `at`.** Selecting a place, a Home or `/research` brief's "Open on map", `/plan` "On map", a game case, the chat's `move_map`, the World button and uploads frame, in order: an explicit box if the action gives one, else the site, else the place, else the whole ocean. A drawn area or an unknown place leaves the camera alone.
3. **`at` in the URL is an exact camera.** It is read only on a full page load and on Back/Forward (`reloadFromUrl`, origin `"history"`), and then it wins over `place` and `site`. Opening or presenting a saved view (`applySavedView` in `present.ts`) is the one in-app exception: the view stores the camera it was saved with and restores it the same way (2026-12-14: Next in a saved-views presentation did nothing when the views shared a place, because only a place/site change moved the map).
4. **`at` is written only when no request is waiting** (map `moveend`, debounced, on `/map` only), so a start view or a half-finished move never lands in the URL.

A frame asked for while the map is hidden (e.g. a load of `/research?place=…`) waits until the map is shown. Causes this replaced: clearing `at` on an in-app move counted as "`at` changed", which turned framing off, so after any earlier map visit a Home case card left the old camera (often the globe) in place; a place lookup slower than 50-80 ms overrode the box `/plan` and Field Brief links asked for; Back restored `place` but not the camera. Tests: `tests/frontend/v2-camera.spec.ts` (slows `/api/places/{id}` and `/api/sites/…` on purpose; the rest of the mock suite answers instantly and never sees these races).

**Which layers a map opens with** ([Ours] 2026-12-14, the team, [UX review](ux-review-2026-12-14/README.md) §1): the URL decides. `layers=a,b` shows those; `layers=` (empty) shows none, and is what an emptied map writes, so a shared empty map stays empty; a `lens` or a `case` sets its own layers. With none of the three (a bare `/map`, a `/map?place=…` link, Home's Explore Map), the first map of a page load gets `MAP_DEFAULT_LAYERS` (gaps, MPAs, OECMs; `state.ts` `withMapDefault`); after that the stack is the user's. Tests: `urlstate.test.ts`, `tests/frontend/ux-map-first.spec.ts`.

Vite multi-page build: `frontend/index.html` (main app, styles unified in `frontend/src/v2/v2.css`) and `frontend/v1/index.html` (Classic v1), sharing `api.ts`, tile loading and types. Code for the main app lives in `frontend/src/v2/`. No standing "Please note" banner on the new routes; the caveat sits in the details drawer footer and minimal site footer.

## API (all JSON, all GET cached like v1 unless noted)

Missing values are `null` with a `status`, never 0. Status values: `available`,
`not_assessed` (source has no value), `not_applicable` (e.g. a country metric on the high
seas), `not_available_yet` (the release has no table for it yet, e.g. before the laptop
build). Every response carries `release` (v1 release id) and `v2_release` (or null).

### `GET /api/v2/datasets`
`{release, v2_release, datasets: [row...]}`. v1 rows from `release/datasets.json` with
`origin: "official"`, v2 rows from `release/v2/datasets.json` with `origin: "v2"`, both with
`plain_name` (plain-English name), `group` (`protection | ecology | pressure | governance |
reference`), `licence`, `permissions` (v1 rows: derived from the v1 licence text, or null),
`as_of`, `status`, `kept_count`, `quality` (summary), `tiles` (tile layer name or null).
`permissions.tiles` values shown on `/data`: `allowed`, `capped`, `check`, `gdsc_only` ("For this
challenge only": ISRA, see [isra.md](isra.md#licence)) and `n/a` (no shapes: "Shown as country
shading" when a country-shade layer uses the dataset, else "No shapes (table only)"; never "Not a
map layer", 2026-12-12 persona review [Ours]). The `/data` table supports keyword search,
category filters, and click-to-sort column headers (`aria-sort`, missing values last). The
`/data` table note and the site footer print a single human-readable release label
("Data release 2026-12-13.1" via `releaseLine` in `frontend/src/v2/state.ts`), omitting the
internal `v2_release` ("extra datasets") split while keeping both IDs in the API JSON
(2026-12-13 [Ours]).

### `GET /api/v2/metrics`
`release/v2/metrics.json` as is, plus spatial metric definitions (see context).

### `GET /api/v2/context?place_id=…[&include_territories=true]`
Place-first dossier, three cards, no composite score:
```
{place_id, name, kind, release, v2_release, composite_score: null,
 cards: {
   ecological_value: {label: "Habitats & wildlife", metrics: [Metric...]},
   use_pressure:     {label: "Human use & pressure", metrics: [...]},
   governance:       {label: "Enforcement & governance", status, note, metrics: [...]}},
 countries: [{iso3, name}],  # sovereigns touched (multi-country places)
 disputed_excluded: [eez name]  # [Ours] 2026-12-12, ADR 0016: country/territory only; caveat disputed_excluded
}
Metric = {metric_id, dataset_id, label, unit, direction, status, value, year, period,
          se, lower, upper, percentile, n_ranked, inherited_from_sovereign, note, source_key,
          per_country: [{iso3, name, value, status, year, se}] | null}
```
- Country tables (`context_places.parquet`) for `country:*`, `eez:*`, `highseas:*` places.
  Other places (IHO seas, regions, world, bioregions) get the country metrics per sovereign
  they touch in `per_country`, the card-level `value` null and `status: "multi_country"`.
- Spatial metrics, from v2 tables when present, else `not_available_yet`:
  `seamounts.count`, `seamounts.km2`, `seamounts.protected_share`, `seamounts.mining_share`,
  `vents.count_active`, `vents.count_inactive`, `vents.protected_count`, `vents.in_mining_claim`,
  `coral.km2`, `coral.protected_share`, `bioregions.count`, `bioregions.under_10pct`,
  `isa.claims_km2`, `isa.claims_share`, `isa.apei_km2`, `shipping.per_year_median`,
  `ports.distance_km_median`, plus v1 `pressure_level` (fishing hours/km²/yr) copied from
  `/api/indicators` so the use card is complete.
- Where `faces_v2` is missing, seamount/vent counts fall back to the feature tables
  (`iso3` lists) and are marked `note: "count by country code, approximate"`.

### `GET /api/v2/deep-sea?kind=seamount|vent&place_id=&unprotected=&mining=&high_seas=&sort=&limit=50&offset=0`
Rows: `{feature_id, kind, name, place_names, iso3, high_seas, area_km2, depth_m,
peak_depth_m, active, protected_share, in_mining_claim (bool|null), mining_types, bbox,
centroid}`, `total`, `status`. `unprotected` = `protected_share < 0.001` (same gap rule as v1
sites). Fields that need the laptop tables are null with `status: "not_available_yet"`.

### `GET /api/v2/bioregions?kind=meow|ppow|all&max_pct=&sort=pct_protected&limit=&offset=`
Rows `{bioregion_id, name, kind ("coastal"|"open_ocean"), realm, area_km2, protected_km2,
pct_protected, highly_protected_km2, coral_km2, seamount_count, bbox}` plus `summary
{total, meeting_30, under_5, open_ocean_meeting_30}`. Needs `bioregions.parquet`; else
`status: "not_available_yet"` and the 269 names from `features_meow-ppow.parquet`.

### `GET /api/v2/choropleth?metric_id=wgi.rl`
For country-shade map layers: `{metric_id, label, unit, direction, year, breaks [4 numbers],
values: {"<eez place_id or country:ISO3>": {value, status, class (0-4)}}}` keyed by the
`place_id` / `country_id` properties of the v1 `eez` tiles.

### `POST /api/v2/analyze-area` (not cached)
Body `{geojson: Feature|FeatureCollection|Polygon|MultiPolygon, include_territories?}`.
`ocean_core.area.analyze_area(geojson)`; see plan.md "Draw-area analysis (v2)". Returns
`{status, approximate: true, method: "0.1° sea grid", sea_km2, land_km2, cells, places
[{place_id, name, km2}], indicators {pct_protected, pct_highly_protected, pct_oecm,
pct_important, pct_important_protected, fishing_hours_per_year, fishing_level},
sites [{dataset, id, name, km2_inside, share_of_site_inside, is_gap}], context {seamounts,
vents, coral_km2, bioregions [...], isa_claims_km2, apei_km2, shipping, port_distance_km},
what_if {gain_km2, scope_pct_before, scope_pct_after}, warnings []}`. Before the laptop build
(`sea_cells` missing) it returns `status: "not_available_yet"` with only the polygon's
geodesic area.

### `GET /api/v2/priorities?scope=sites|ecosystems|deep_sea[&strategy=balanced|urgent_threats|easier_to_enforce|wildlife_first|custom][&w_wildlife=…&w_human=…&w_governance=…&human_mode=threat|conflict&gov_mode=enforce|support&dataset_weights=…&place_id=&dataset=&kind=&unprotected=&mining=&high_seas=&q=&limit=50&offset=0]`
Unified 3-pillar priority leaderboard (`ocean_core/priorities.py`) backing `/plan` and the MCP `rank_priorities` tool:
- Scopes: `sites` (4,838 EBSA/IMMA/KBA/ISRA wildlife sites, shortlistable), `ecosystems` (269 MEOW/PPOW bioregions; governance shown as context only with `governance_in_ranking: false`), and `deep_sea` (seamounts & hydrothermal vents, filterable by ISA mining claims).
- Transparent weighting: per-metric percentile ranking within scope; missing datasets inside a pillar are skipped and remaining weights re-normalized with `"based on X of Y datasets"` (never turned into 0).
- Governance rules: multi-country areas list each country's band and rank using the weakest-link country (never averaged); High Seas areas display `"International waters (UN High Seas Treaty / BBNJ, regional fisheries & ISA)"` and rank on Wildlife value + Human use only.
- Cross-strategy signal: returns `rank_delta_vs_balanced` and `top_pick_across_strategies` (`true` when an item places in `top_pick_threshold = min(350, ceil(0.2 * N))` across all 4 strategy presets, for `N >= 4`), plus matching `brief_ids` and `evidence_count`.

### Countries (partner theme 3, 2026-12-14): `GET /api/v2/neighbours?place_id=`, `GET /api/v2/drivers?place_id=`, `GET /api/compare?with_neighbours=true`
`ocean_core/countries.py` ([partner-themes.md](partner-themes.md) PT-3, [Ours]):
- **`/api/v2/neighbours?place_id=country:FRA[&limit=8]`**: countries whose waters touch a country,
  territory or EEZ (400 `neighbours_not_applicable` for seas and regions): `place_id`, `name`,
  `shared_cells` (contacts on the 0.1° grid, a rough boundary length), `via` `home_waters` |
  `overseas`; home waters first. `status: not_available_yet` without `unit_neighbours.parquet`.
- **`/api/compare`**: rows of `pct_protected` / `pct_highly_protected` carry `target_30`
  (`gap_share`, `gap_km2`, `met`; null with a status when the value is missing).
  `with_neighbours=true` adds up to 6 home-water neighbours of the first place (overseas ones
  only when there are none) and answers `neighbours: {of, status, added}`.
- **`/api/v2/drivers?place_id=`**: `target` (30% by 2030; `protected` and `highly_protected`
  as `target_30`), six `factors` (`id`, `label`, `rule`, `value`, `unit`, `status`,
  `holds_back` true / false / null = not measured, `sentence`, `methods_link`), `holds_back`
  ids, `summary`, `composite_score: null`. Governance factors come from `/api/v2/context`
  (`wgi.rl`, `iuu.overall`).

### Progress over time (partner theme 2, 2026-12-14): `GET /api/v2/progress?place_id=`
`ocean_core/progress.py` ([partner-themes.md](partner-themes.md) PT-2, [Ours]): default
`place_id=world`; `from_year` (default 2000). Answers `status` (`ok` from
`progress_units.parquet`, `estimate` without it), `target` (30% by 2030), `first_year`,
`last_year` (the release year) and two `series` (`protected`, `highly`), each with `today`
(`share`, `km2`: the indicator's value), `points` (`year`, `share`, `km2` at the end of each year,
dated area only), `no_year_share`, and `pace` (`from_year`, `to_year`, `per_year`,
`projected_share` at 2030, `needed_per_year`, `on_track`, `times_faster_needed`, and since
2026-12-14 the same in km² of the scope: `per_year_km2`, `needed_per_year_km2`, `remaining_km2`
to 30%, plus `since_to_year_share`/`since_to_year_km2`, the dated growth after `to_year` (the
release year), in today's value but not in the pace); a series with no
value is `not_assessed` with `today: null`. `caveats` + `caveat_texts`; any scope but the world
adds `progress_global_benchmark` (30% by 2030 is a global goal, not a national target). MCP
`protection_progress`. **[Ours]** 2026-12-14 (package 5): drawn on Home (whole ocean) and in the
`/map` Summary of a country, territory or EEZ under "Against the 30% goal" by one component,
`frontend/src/v2/progress-chart.ts` (`scope: "world" | "place"`). Places get the pace in km² a
year, never "N× faster"; strict is left out where not assessed; the release-year jump is a band;
today's figure is a bar apart from the reconstructed step areas. Loaded on its own, printed with
the Summary. Tests: `tests/backend/test_progress.py`, `frontend/src/v2/progress-chart.test.ts`,
`tests/frontend/country-progress.spec.ts` (mock `country:PRT` is Portugal-like).

### `GET /api/v2/briefs`, `GET /api/v2/briefs/{brief_id}` (research briefs)
**[Ours]** 2026-12-12, from "Act 3" of the v2 story (federated agent research): short case
studies for shortlisted places, shown on `/research` (`/research?brief=<id>`, or legacy `?page=agents&view=brief:<id>`).
Files: `ocean_core/research_briefs/<id>.json`, loaded by `ocean_core/briefs.py`; the server
only serves them (never fetches a URL, never writes). List rows:
`{id, title, question, case_type, place_ids, site_ids, map {place, site, lens}, summary,
researched_on, checked_release, review {status, reviewed_by, reviewed_on}, stale,
number_count, source_count}`; one brief adds `method, numbers, findings, sources,
open_questions, attribution`. `stale` = the server's release is not `checked_release`.

Two kinds of claims, two checks:
- **Numbers**: each records the MCP tool, its args, a path into the answer (`indicators[indicator=pct_protected].value`)
  and the value. `scripts/record_brief_numbers.py <mcp url>` fills them by calling `/mcp`
  (the agent step); `tests/backend/test_briefs.py` re-runs the same ocean_core functions
  against the committed release, so a figure can never drift from the data. Text cites
  numbers as `{num:<id>}`, filled in by the UI, never typed by hand.
- **Findings** (policy, finance, governance): each carries verbatim quotes and the source
  (title, publisher, date, https URL). `scripts/check_brief_sources.py` (network, by hand,
  not in check.sh) fetches each page and checks every quote; a page that refuses automated
  requests is reported UNREACHABLE and must be checked in a browser.
- `review.status` stays `human_review_required` ("Research lead · human review required")
  until a person has read the brief; then `reviewed` with `reviewed_by` and `reviewed_on`.

After a new release: run `record_brief_numbers.py`, re-read every brief's text (the prose
must still be true), and run `check_brief_sources.py`.

Briefs (2026-12-12, checked against release 2026-12-13.1): `dogger-bank` (bottom trawling in
European MPAs), `seychelles` (30% via debt conversion and blue bond), `sargasso-sea` (high
seas EBSA and the BBNJ Agreement), `torres-strait` (joint regime, Australia and PNG).
### `GET /api/v2/shortlist?site_id=ebsa:WC_13,imma:…&scope=world[&include_territories=true]`
What if these important sites (EBSA, IMMA, KBA, ISRA; at most 25) were designated? The
unprotected sea of the shortlisted sites inside `scope` is added to the scope's `pct_protected`
(designated MPAs + OECMs). MCP `shortlist_what_if` (same function; also in the in-app chat, like the other read-only
analytical tools, [chat-contract.md](chat-contract.md)). Returns `{status, approximate, method, target: 0.3, note, release,
v2_release, scope {place_id, name, pct_before, pct_after, gain_pct_points, gain_km2,
denominator_km2, status}, sea_km2, gain_km2, sites [{id, dataset, name, iso3, places [{place_id,
name, kind, sea_km2, gain_km2}], area_km2, protected_share, is_gap, bbox, sea_km2, gain_km2,
scope_gain_km2, in_scope}], warnings}`. Unknown site id: 400 `unknown_site`; unknown scope: 404.
Without either table: `status: "not_available_yet"`, `pct_before` only.

**[Ours] 2026-12-14 (scientific review, WP2): exact, and a site's places from its sea units.**
- **Method `exact site pieces`, `approximate: false`** (when `release/v2/tables/site_pieces.parquet`
  exists, [contracts.md](contracts.md)): `pipeline/v2/build/site_pieces.py` cuts every v1 face that
  lies inside an important layer by each site polygon, so the sea is split into pieces of one unit,
  inside or outside the protection mask P (`wdpa.mpa.designated` or `wdpa.oecm`), covered by one set
  of sites. The gain in a scope = the area of the unprotected pieces in the scope's units whose
  site set meets the shortlist, each piece once. Overlapping sites count once (A = 30, B = 30,
  overlap 20 → 40) and a small, already protected site gains only its unprotected part
  (`kba:45472`: 0.001 km², the grid said 1.394 km²). Without the table the old 0.1° grid method
  runs (`approximate: true`, warning `grid_approximate`): a site spread evenly over its cells and
  overlaps capped per cell, which over-credits small sites (reviewer: 76 of 400 sampled sites off
  by more than 10% of their area) and does not remove all double counting.
- **Places:** from the units of the site's pieces (grid rows on the fallback), with the same unit
  → place rule as every figure (`places.place_units`: disputed waters left out, ADR 0016; a
  territory counts toward its sovereign only with `include_territories`). Each place carries the
  site's `sea_km2` and `gain_km2` inside it, dominant first; `highseas:all` when part is on the
  high seas. `iso3` = the sovereigns of those units. Before, places came from `sites.iso3`, empty
  for every EBSA and ISRA, so 1,274 sites with national waters were labelled "High seas (ABNJ)"
  (e.g. the Costa Vicentina Slope ISRA off Portugal).
- **Warnings:** `disputed_not_counted` (`km2`) when part of the gain lies in disputed waters that
  no country's total counts and the scope leaves out (Tromelin Island EBSA toward France: 807 km²);
  `outside_scope` for any other part outside the scope.
- **Measured on release 2026-12-13.2** (M-series Mac): build 127 s with 14 workers (9.5 GB peak,
  6,788 faces split, 22,502 pieces, 48,049 index rows); `site_pieces.parquet` 309 KB +
  `site_piece_index.parquet` 204 KB. Server, 25 random sites: 9-12 ms per request and +10 MB peak
  RSS (the grid method: 70-125 ms, +104 MB). Single-site gain vs `sites.parquet` `area_km2 -
  protected_km2`: median off 0.0005% of the site, 392 of the reviewer's 400 sampled sites within
  1%; the 8 others (and 143 of all 4,838) have part of the polygon outside every sea unit (land,
  lagoons, the Caspian, Saimaa) or in joint regime areas, where units overlapped (below).
- **Fixed limitation (2026-12-15, release 2026-12-15.2, [Ours]):** Marine Regions joint regime
  areas overlapped the national EEZ units (228,450 km² in 30 pairs, e.g. Senegal / Guinea-Bissau
  34,151 km²). The units are now a partition (joint piece keeps the water,
  [architecture.md](architecture.md) "Bugs"), so each piece is counted once.

**/plan scope (2026-12-14):** with `?place=` (the leaderboard's place filter) and no `?scope=`,
the gauge counts toward that place when a shortlisted site lies in it (`in_scope`), else the whole
ocean; "Count toward" lists the whole ocean and the sites' real places. Choosing the default
clears `?scope=`; anything else sets it (`scope=world` included).
- The "Checked on release 2026-12-08.1" line below is the grid method; the exact method on
  2026-12-13.2 gives the Sargasso Sea 4,004,804 km² (grid 4,009,283 km²).
Checked on release 2026-12-08.1: Sargasso Sea EBSA adds 4.01M km² (its v1 unprotected area is
4.01M km²) and takes the whole ocean from 9.96% to 11.07%.

### Ocean Case Files: `GET /api/v2/cases`, `GET /api/v2/cases/{case_id}`, `POST /api/v2/cases/{case_id}/score`
**[Ours]** 2026-12-12. The `/play` game (story in
[product-vision.md](product-vision.md) §9). Files: `ocean_core/play_cases/<id>.json`, loaded by
`ocean_core/cases.py`; the server only serves them.
- List rows: `{id, order, title, teaser, place {place_id, name, map {place, layers}}, minutes, stale}`.
- One case adds `story, goal, steps, candidates [{site_id, name, hint, bbox, area_km2,
  protected_share}], slots {wildlife|human|governance: {question, help, card}}, pings {budget,
  questions [{id, character, question, answer}]}, attribution, numbers`. It never sends the
  answers (`rules`, `expert`, the good clues). Unknown id: 404 `unknown_case`.
- Score (not cached, `no-store`): body `{geojson, slots {wildlife, human, governance: metric_id
  or null}}`. Runs `analyze_area` on the polygon and returns `{status, stars [{id: place|fair|
  evidence, label, ok, text}], star_count, solved, slots [{slot, metric_id, good, feedback}],
  area {sea_km2, new_share, fishing_hours_per_year, fishing_share_of_place, place_pct_before,
  place_pct_after}, shortlist_site_ids (EBSA/IMMA/KBA with at least half inside, never ISRA),
  expert, numbers}`. Bad JSON or no geojson: 400; unknown slot: 400.
- Numbers in the text are `{num:<id>}` like research briefs: `python
  scripts/record_brief_numbers.py --cases local` records them from the committed release, and
  `tests/backend/test_cases.py` re-checks them and that the expert's answer earns 3 stars.
- Stars: `rules.stars` picks three kinds (default `sites`, `fishing_max`, `evidence`):
  `sites` (at least `min_target_sites` of `target_sites` with `min_share_of_site_inside`, and
  `min_new_share` of the sea newly protected), `fishing_max` (`max` tracked hours a year),
  `seamounts_min` (`min` seamounts inside), `port_max` (mean distance to the nearest port at
  most `max_km`), `claims_max` (ISA exploration contracts at most `max_share` of the sea),
  `evidence` (a good clue in every slot). `GET` a case returns `star_labels` (names only).
  The score's `area` adds `seamounts`, `port_distance_km`, `mining_claims_km2` and
  `place_label` (plain name of the before/after scope; "the high seas (...)" off any coast).
- High-seas governance clue: the metric id `governance.international_waters`, offered on the
  "International waters" Governance card.
- Cases (2026-12-12, checked against release 2026-12-13.1):
  - `fiji-next-park`: Ringgold Islands, East Kadavu Passage, Vanua Masi or the partly
    protected Vatu-i-Ra; expert answer East Kadavu Passage.
  - `mountains-under-the-sea`: South Pacific high seas; Louisville Seamount Chain (51
    seamounts in the expert box), Kermadec-Tonga-Louisville Junction (4, loses the seamount
    star), Kermadec and Lord Howe (already protected); expert answer Louisville.
  - `park-far-away`: Marshall Islands atolls Bokak (580 km from a port), Bikar (492 km), Taka
    (353 km) and Enewetak (43 km); expert answer Taka.
  - `the-claim`: Clarion-Clipperton Zone; the Clipperton petrel area overlaps the claims in
    the north (11% of the whole area), so the expert answer is its southern part (no claims).
- Frontend: `frontend/src/v2/play.ts` (list, case panel, result), `caseslot.ts` (evidence slots
  and the *Use as clue* buttons in `details.ts`). Mock: `frontend/mock/v2.ts` serves the same files
  with a simple stand-in score; tests: `tests/frontend/play.spec.ts`.

**[Ours] 2026-12-15, desktop review and `details.ts`, `main.ts`, `research.ts`.** The country Summary prints the current map frame, a comparison of up to four neighbours alphabetically, the data release and access date. A new printed page starts at the 30% benchmark. The screen retains all interactive controls. V2 uses its own Atlantic centre for the World button and initial globe. Explicit camera links take precedence. The shortlist action opens `view=ask-shortlist` and uses the selected site’s place intersections and an editable draft. A country question uses `view=ask` and starts blank. Missing values keep their API statuses. V2 uses “Not measured” for an unassessed place, “No data” for an unavailable measure and “Could not load” for a failed comparison.

## Home (`/`), `/plan`, `/research` & `/data` summary

**[Ours] 2026-12-15, `urlstate.ts` and `priorities.ts`.** The Plan URL stores non-default screening settings in the `plan` JSON query parameter. Scope, geography and shortlist retain their separate parameters. The parameter includes search text. A new search or changed weighting starts on the first page. Comparison can reuse the indicators fetched for the same places if the comparison service fails. Failed loads use a separate message and a Retry action.

- **[Ours] 2026-12-15, desktop review.** Home shows four live figures and the progress chart. `/methods#m-global` explains both sources and the gap rule and contains the global ladder, annual caveats and historical table. The chart falls back to a gauge when the series is unavailable. On country views a missing pace leaves the distance to the benchmark based on today’s share.
  "Strictly protected" has ONE denominator since release 2026-12-15.1 ([Ours] 2026-12-15, scientific remediation; [architecture.md](architecture.md#strict-protection-the-face-model)): `/` and `/map` both show the share of the whole area (the indicator's own value; world ~3.5% in 2026-12-15.1, provisional). The 2026-12-12 "two readings" (checked waters ~9.4% vs whole ocean ~2.7%) is gone: "checked waters" came from a country proxy and MPAtlas rates protected areas, not water. The map card's sub says "Share of all of …" or "Level known for X% of its protection" (`data_coverage`, the share of recorded protection with a known MPAtlas level) and adds "· N km² unresolved" when MPAtlas zones there share one shape with conflicting levels; the tooltip also names MPAtlas strict area the WDPA does not contain (Portugal, Samoa). Sentences come from `strictShares`/`strictSentences` in `frontend/src/v2/format.ts`.
  **[Ours] 2026-12-15 (scientific remediation WP3/WP4, source: `/api/indicators` `breakdown`):** the
  **protection ladder** (`frontend/src/v2/ladder.ts`) groups the 10 cells into seven steps of the
  whole sea area, adding up to 100%: fully or highly protected (MPAtlas, `wdpa_s + other_s`, the
  strict figure itself), designated lower protection (`wdpa_l`), designated level unknown (`wdpa_u`),
  designated not in MPAtlas (`wdpa_n`), MPAtlas only not in WDPA (`other_l + other_u`), level
  unresolved (`wdpa_r + other_r`), no protection recorded in either source (`other_n`). It sits under
  the `/map` Summary key figures, in Methodology (shares only) and in the drawn-area
  panel. Where `other_s > 0` it says MPAtlas records strict protection the WDPA does not contain yet
  (a source difference: Portugal's Azores network); where `unresolved_km2 > 0` a strict 0% is never
  bare: the card, the distance row and the compare table say "0.0% confirmed · N km² unresolved"
  (Germany), and the country chart adds the unresolved area to its strict sentence. The progress
  chart never says strict is "of which" designated (the two are separate measurements; the larger
  area is drawn behind). Home flags incomplete assessment coverage for `partial` and Methodology explains why the strong figure is provisional. The `/map` CSV adds `pct_protected.` and `pct_highly_protected.` rows for
  `numerator_km2`, `denominator_km2`, `data_coverage`, the `share_*` fields, `unresolved_km2`,
  `unresolved_records` and `breakdown.<cell>`. Home counts are live: the hero's gap count
  (`#hero-gaps`, `/api/gaps` `gap_count`) and designated share show no number while loading ("part",
  "many"), the high seas tile names its share of the ocean from the two sea areas
  (`highseas:all` / `world` `denominator_km2`), and the presentation story's first note fills the
  same figures. Tests: `tests/frontend/v2-protection-ladder.spec.ts`, `frontend/src/v2/ladder.test.ts`.
- **Field Brief "Open on map"** (home teasers and `/research` briefs): when the brief names a site, the map frames that site (`/api/sites/{dataset}/{id}` bbox), not the whole place around it (the Dogger Bank, not the whole North Sea; the Sargasso Sea, not all North Atlantic high seas). Coming from another page, the details panel under the map fills in after the camera moves and shrinks the map, so `places.ts` re-frames the same box after each map resize for 1.5 s unless the user moves the map (2026-12-12 persona review, [Ours]). See "Where the map points" under Routes for the rule that decides between site, place, box and `at`.
- **`/research` wording:** Field Briefs and findings are research leads ("Research lead · human review required"): numbers are checked against the release, but no person has reviewed them, so the page never calls them "verified" case studies or findings (2026-12-12 persona review, [Ours]).
- **Act 2 on `/plan` (`priorities.ts` + `shortlist.ts`):** unified priority leaderboard (`/api/v2/priorities`) + sticky `#shortlist` gauge (`/api/v2/shortlist`, `"X% → Y%"` to 30%, synced to `localStorage` `gdsc-shortlist` and `?short=`) + honest-limits bridge + optional `Compare countries & EEZs side-by-side` disclosure. **[Ours] 2026-12-14** (partner theme 3): `?place=` limits the leaderboard to one place (chip "Only in <place> ×", else an "Only in a country or sea" box, on the same row as the other leaderboard filters; "Compare with neighbours" jumps to the table once it and the leaderboard have loaded, below the sticky shortlist gauge); `?view=compare&place=country:X` opens the compare table with X and its neighbours; the table has a "Still to protect for 30%" column (points, km² below) and a "Neighbours" button per country row, and fits 1920 px without sideways scrolling (status pills wrap). Both Plan place boxes ("Only in a country or sea", "Add a country, EEZ or sea…") take the first match on Enter and fall back to the search's `did_you_mean` near matches, so a French name ("Espagne") or a typo still finds the place (fix 2026-12-14). A place added there goes to the top of the table, its row tinted (`tr.is-new`), with a line "Added <place> at the top of the table." (or "already in the table") and the cursor kept in the field: added at the bottom it fell below the screen and looked like nothing happened (2026-12-14).

### `GET /api/v2/species?place_id=…|site_id=…[&group=…&threatened_only=false&q=…&include_isra=true&limit=50&offset=0]` & `POST /api/v2/species/area`
**[Ours]** 2026-12-13: Marine wildlife ("What lives here", `ocean_core/species.py`, `frontend/src/v2/species.ts`):
- **`known_for`** (active now): qualifying species named by IUCN IMMAs (`features_imma.parquet` `Qualifying Sp`) and ISRAs (`features_isra.parquet` `Species`, excluded when `include_isra=false`), mapped to everyday common names via `ocean_core/species_names.json` (WoRMS CC BY 4.0) + curated everyday overrides.
- **`recorded`** (built from OBIS + GBIF `speciesgrids` 20261014 snapshot via `python -m pipeline.v2 adapters species` into `release/v2/tables/species_catalog.parquet`, `species_summaries.parquet`, and on-demand `species_lists.parquet` — 174,561 species across 5,477 places & sites; degrades cleanly to `status: "not_available_yet"` if tables are absent). Every count pairs with `survey_effort` (combining record count + % of sea cells sampled); single-record pre-1950 observations are hidden from headline cards; per-species IUCN assessment years are omitted (Red List `2023-1` snapshot cited on `/data` and `/methods`).
- **Red List categories** ([Ours] 2026-12-13): the 20261014 snapshot has no `category` column, so the first build marked every species "not threatened" (Greece: "None recorded" next to sperm whale, fin whale and monk seal cards). Categories now come from `pipeline/data/species_redlist.csv` (AphiaID → CR/EN/VU, 4,006 species, read from the earlier speciesgrids build at `s3://obis-products/speciesgrids/h3_7/`, Red List 2023-1). Refresh: `python -m pipeline.v2 species-redlist`; apply to built tables without the 1.5 GB re-run: `python -m pipeline.v2 species-rescore`. Release now: 1,408 threatened species; Greece 81, North Sea 114.
- **Headline cards** (6 shown, 12 stored): animals with a common name first, then threatened, then familiar groups (mammals, sharks & rays, turtles, seabirds…), then Red List rank and records (`headline_sort_key`).
- **Site selected** (`?site=`): the `Wildlife & sites` tab and the site's "Wildlife at this site" key-figure card ask with `site_id`, titled with the resolved site name; before 2026-12-13 the tab asked for the surrounding place, which on the high seas meant the whole ocean, and the Summary card still did. The response carries `scope: "site" | "place"`. `site_id` takes every site key in [architecture.md](architecture.md) (`wdpa:<id>` too); `name` is the site's real name (`resolve_site`, same lookup as `/api/sites`). A site the release has no count for returns `recorded.status: "not_assessed"` with null counts and a note, and the UI says "Not measured" (before 2026-12-13 it showed "0 kinds", "None recorded"). Release 2026-12-13.1 counts places and EBSA/IMMA/KBA/ISRA only; **[Ours]** 2026-12-13 (the team) the species build also counts MPAs, OECMs, seamounts and vent fields (keys `wdpa-mpa:<pid>`, `wdpa-oecm:<pid>`, `seamounts:…`, `vents:…`). The server reads `species_summaries.parquet` one entity at a time with a 512-entry LRU (`_Summaries`), not all rows into memory; the build writes it in 1,000-row groups and `species_lists.parquet` in 100,000-row groups, both sorted by `entity_id`.
- **Laptop rebuild for the new site counts** (release 2026-12-13.1 already built, raw speciesgrids in `$GDSC_V2_RAW_DIR/obis-speciesgrids`): `uv run --project pipeline python -m pipeline.v2.build.grid --only species-sites`, then `uv run --project pipeline python -m pipeline.v2 adapters species`, commit `release/v2/tables/species_*.parquet`, `scripts/check.sh`, `scripts/deploy.sh`. In a full v2 build: `SPECIES=1 pipeline/build_release_v2.sh` (the grid step writes the site cells).
- **Grid** ([Ours] 2026-12-13, corrected): the build puts every speciesgrids record on the 0.1° sea grid (`site_cells`, `grid_cells`); a place or site gets every species of every 0.1° cell it touches. Earlier docs and `/methods` said H3 cell–polygon intersection. Place units follow `place_units` (disputed waters left out) since 2026-12-13; the committed release still has the old place counts until `python -m pipeline.v2 adapters species` runs again.
- **Photos** (`frontend/src/v2/photos.ts`): looked up in the browser, linked not copied. Wikidata SPARQL by WoRMS AphiaID (P850) → image (P18, photos before SVG drawings) → Commons `imageinfo` for a 160 px thumbnail, author and licence; one request each per batch of cards, cached in `sessionStorage`. Each card shows "Photo: author, licence" linking to the file page. No photo or lookup failed → line-drawn group icon. Mock data (release `mock-…`) never calls Wikimedia. The `<img>` is swapped in only after it loads, so it must not use `loading="lazy"`: Chromium never loads a lazy image that is not on the page, which until 2026-12-13 left every photo not already in the browser cache as an icon [Ours]. Coverage check 2026-12-13: 51 of 52 common named species (turtles, whales, sharks, seabirds, corals, cephalopods, fish) have a Wikidata photo; the miss was the Hawaiian monk seal [Ours].
- **Drawn areas (`POST /api/v2/species/area`, `no-store`)**: queries the OBIS v3 checklist + redlist APIs live through our server with polygon simplification, an 8 s timeout, and a bounded LRU+TTL cache (128 entries, 1 h TTL), labelled `"Live from OBIS"`. On OBIS error/timeout returns `status: "unavailable"` with `species_count: null`, never `0`.

### MCP (same functions)
`get_place_context(place_id)`, `search_deep_sea(...)`, `compare_bioregions(...)`,
`analyze_area(geojson)`, `get_choropleth(metric_id)`, `rank_priorities(...)`, `species_in_area(place_id|site_id|geojson, ...)`, `country_drivers(place_id)`, `protection_progress(place_ids)`, `shortlist_what_if(site_ids, scope)` (2026-12-14) (all five in the in-app chat for `/v1/` and v2 since 2026-12-14, package 8, with chat-only bounds: [chat-contract.md](chat-contract.md) "Tools"; only `upload_geojson` stays out of the chat). `compare_places` takes `with_neighbours` (2026-12-14).

## Map layers on v2

v1 tile layers as in v1, plus v2 tiles when the release lists them in `/api/tiles.json`:
`seamounts`, `vents`, `isa` (nodules, sulfides, crusts by `layer_id`), `isa-apei`,
`meow-ppow` (max zoom 6), `coral-reefs` (max zoom 6), `ports`, `shipping` (0.1° grid).
A layer without tiles shows "No map tiles for this layer" and stays usable in
the stats. Country-shade layers (dark fishing share, IUU risk, WGI rule of law, OHI) colour the
v1 `eez` tiles from `/api/v2/choropleth`; only one is on at a time.

Tile permissions follow `permissions.tiles` in `release/v2/datasets.json`: `allowed` = full
zoom; `capped` and `check` = max zoom 6 (generalised) until the licence is confirmed.

Site keys (`?site=`, `siteKey`/`parseSiteParam` in `frontend/src/v2/urlstate.ts`): always `<layer>:<id>`; the full table per layer is in [architecture.md](architecture.md). Seamounts and vents resolve through `/api/sites/seamounts|vents/{id}` since 2026-12-13, so a reload or the Wildlife-tab list opens them like a map click. Tiles carry `wdpa:<id>` for MPAs and OECMs alike; the map turns that into `wdpa-mpa:<id>` / `wdpa-oecm:<id>` (the API accepts both id forms). Before 2026-12-13 the `wdpa:` key was not a known site, so "Inspect site details" on an MPA or OECM showed the place around it (the Saguenay-St. Lawrence marine park opened the Canadian EEZ) [Ours]. The popup also seeds the site's name, so the header names the site even if the lookup fails.

Map legend (`renderLegend` in `main.ts`): one row per visible layer, swatch then `Plain name (Source)`. A long label wraps beside its swatch, never under it; the swatch keeps its 12 px and sits on the first text line (2026-12-13, the team, [Ours]; test: `v2.spec.ts` "Legend: a long label wraps beside its swatch").

## Act 3: Federated Agent Research & Shared Evidence Record (planned / in progress)

**[Ours]** 2026-12-09 (rev 4 blueprint, filed into the wiki 2026-12-12): global GIS datasets
hit an honest feasibility wall — every site inside the same country gets the same national
governance score, and global layers cannot tell whether a shortlisted site has local ministerial
support, an active fishery dispute, a pending management plan, or a Blue Bond opportunity.
Because our data layer is agent-native (`/mcp`, `/llms.txt`, exact geodesic `ocean_core`), v2
bridges that wall in two pieces:

1. **Proof today — `/mcp`-backed Research Briefs (zero mock data):**
   - 3–4 genuinely researched, human-reviewed static JSON briefs built offline by running an
     agent against our real `/mcp` tools and real primary-source PDFs/URLs (covering e.g. an
     EU trawl-in-MPA case, a SIDS large-MPA / Blue Bond case such as Palau or Seychelles, a
     High Seas EBSA under BBNJ, and a joint-regime case).
   - Every quantitative figure is checked deterministically against `ocean_core`; every
     policy or enforcement finding carries a **verbatim source quote + clickable primary-source
     link** and an honest *"Research Lead — Human Review Required"* badge.
   - Include non-commercial framing and **"Powered by Global Fishing Watch"** wherever GFW
     figures appear.
2. **Federated Vision — Shared Conservation Evidence Record (evolution of `/board` & `pequalnp.com`):**
   Built 2026-12-12 at `/evidence`: see [evidence-record.md](evidence-record.md) and
   [ADR 0015](decisions/0015-evidence-record.md). It has its own MCP endpoint
   (`/evidence/mcp`), so `/mcp` and the v1 chat tool list are unchanged.
   - Framed around **WWF's federated reality** (not an anonymous internet fleet): ~100 national
     WWF offices and academic partners each point *their* agent at their regional shortlist via
     `/mcp`, verify stats against `ocean_core`, pin primary-source quotes, and pool findings
     into a shared, living conservation evidence record.
   - **Security & container guardrails:** never fetch external URLs from the app container
     (zero SSRF — primary-source verification happens offline or in an isolated,
     credential-free worker), and never bloat `/tmp` SQLite on the 512 MB Fargate task with
     full dossiers.
   - **Chat tools:** a new MCP tool reaches the in-app chat (`/v1/` and v2) by default.
     Until 2026-12-14 the v2 tools were kept out (`EXCLUDED_TOOLS`) so the v1 chat stayed
     untouched; the team then allowed changing v1's backend behaviour while its interface stays
     the same (package 8), so only `upload_geojson` is excluded. A tool whose answer passes
     `TOOL_RESULT_CHARS` or calls an outside service gets chat-only bounds in
     `backend/api/chat.py` (`CHAT_LIMITS`, `CHAT_DROPPED_PARAMS`, `compact_result`).

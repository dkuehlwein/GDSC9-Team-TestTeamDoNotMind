# Partner themes (final requirements batch)

**[Official]** 2026-12-14, the final batch of partner needs. Unlike the
Business Agent lists, these come as stories grouped into six themes, and we decide how to
meet them. The organizers added: do not break any requirement already met.

**[Ours]** 2026-12-14: the Business Agent still lists only the six milestones up to
2026-12-05 (`fetch_requirements.py` run 2026-12-14: all unchanged), so this page is the only
record of the batch. The dimensions and decisions below reflect our review of the stories
against `main`.

## The stories (as given)

| Theme | Story |
|---|---|
| Presenting and navigating the map | "We present to boards and the public, and our staff work with the map all day. We want to tell different stories with it, control how it looks, take it with us, and never feel lost in it." |
| Progress over time | "We need to show how things have developed, not only where we stand today." |
| Comparing and prioritizing countries | "Ministers ask how their country compares with a neighbor. Policymakers ask where to focus first. Everyone measures against the global 30% goal, and we'd like to understand what is driving the problem in each country." |
| Trust in the data | "A number only goes into a report if we can trust it and defend it." |
| An assistant that fits real work | "Our staff talk to the assistant all day, about their own sources and their own ideas. They need to trust what it says, work with it without risking our data, and not lose their work by accident while still staying in control." |
| Reaching our partners | "Our partners don't all work in the same language." |

## Ground rules for this batch

1. **Nothing that passes today may break.** Every earlier requirement
   ([requirements.md](requirements.md), [requirements-trace.md](requirements-trace.md)) keeps
   its acceptance check. Check each change against older eval runs
   ([evaluation.md](evaluation.md)) before it ships; scores are in the noise range (~96–97),
   so a lost click path costs more than a new feature gains.
2. **New UI ships in v2; `/v1/` stays frozen for the grader.** The grader drives `/v1/` by
   position (eval 2026-12-13: indenting the layer list cost a point). New partner-theme UI
   goes into v2 (`/`, `/map`, `/plan`, `/research`, `/data`, `/methods`); `/v1/` only gets
   safe non-shifting links to v2 (or controls tucked inside the existing `Display` menu).
3. **Same feature for everyone.** No grader-only features. Data/analysis additions ship in the
   UI, REST and MCP alike.
4. **The honesty rule holds.** Every new number says what it measures, its limits and how
   to dig deeper ([product-vision.md](product-vision.md) §1). Missing stays missing, never 0.

## Dimensions, today and agreed approach

Each theme is split into checkable dimensions (`PT-…`), pruned to what actually fits the
stories and our architecture.

### 1. Presenting and navigating the map

| ID | Dimension | Today | Agreed approach |
|---|---|---|---|
| PT-1.1 | Tell different stories: saved, named views to step through | **[Done]** Layer Studio "Stories & saved views" (`present.ts`): 5-stop curated 30×30 Story + save/jump/copy-link/delete custom views in `localStorage` | Done |
| PT-1.2 | Presentation mode for boards and the public | **[Done]** Full-screen `/map` Presentation mode (`#present-btn`, `present.ts`) hiding chrome, showing large title/note/legend/caveat with keyboard (`←`/`→`/`Esc`) story stepping | Done |
| PT-1.3 | Control how it looks | **[Done]** v2 header `Display` popover (`v2/display.ts`, sharing `localStorage` keys with v1) for text size, colour-blind-safe palette, and map labels, plus existing dark/light toggle and Layer Studio per-layer opacity sliders | Done |
| PT-1.4 | Take it with us | **[Done]** CSV/JSON/GeoJSON export, share link, `@media print` Print/PDF layout + `Print / PDF` button in `/map` details and Presentation HUD (skipped fragile canvas PNG export) | Done |
| PT-1.5 | Never feel lost | **[Done]** Location breadcrumb (`World › [Parent ›] Place [› Site]`) above area details (`details.ts`), metric scale bar (`ScaleControl`), place search, `× Whole ocean`, World button, browser Back/Forward | Done |

### 2. Progress over time

**[Ours]** 2026-12-14: **no map layer or PMTiles rebuilds** for this theme — show progress as
a clean protection-over-time curve using WDPA `STATUS_YR` (`valid_from`), which is already in
the curated WDPA parquet (`pipeline/adapters/wdpa.py`, though not in vector tile `PROPS`).

| ID | Dimension | Today | Agreed approach |
|---|---|---|---|
| PT-2.1 | Protected share over the years (world, region, country) | `valid_from` is kept in curated WDPA parquet, not yet aggregated into a release table | Precompute a small cumulative `% protected by year` (e.g. 2000–2025) table per place; render a lightweight SVG protection curve on Home (global) and Country details (national); expose via REST + MCP `protection_timeline` |
| PT-2.2 | Progress toward 30×30 by 2030 & honest limits | 30% gauge shows today only; `status_year_not_reported` is already flagged in pipeline | Ship **with PT-2.1**: add the dashed pace line needed to reach 30% by 2030, highlight milestone jumps, and state plainly underneath that WDPA lacks removed/downgraded parks (PADDD), `X%` of area has no recorded year (shown, never guessed), and MPAtlas/GFW are snapshots |
| PT-2.3 | *(Deferred)* Time slider on the map | `valid_from` is not in `wdpa-mpa`/`wdpa-oecm` tile `PROPS` (`build_tiles.py`) | Skip for now to avoid rebuilding PMTiles; if ever wanted later, use either a tile property or a lightweight `feature-state` lookup |

**[Ours]** 2026-12-14, built (asked for on the
landing page instead of the 0–50% bar, no map layer changes): one module,
`ocean_core/progress.py`, behind `GET /api/v2/progress` and MCP `protection_progress` (in the
in-app chat for `/v1/` and v2 since 2026-12-14, package 8, [chat-contract.md](chat-contract.md) "Tools").

- **Two series**, both shares of the whole scope (default the world): *designated* (MPAs + OECMs,
  as `pct_protected`, by WDPA `STATUS_YR`) and *confirmed fully or highly protected* (MPAtlas
  full + high, by the zone's implementation date, else its designation date; MPAtlas has dates
  for 1,229 of 1,564 zones in release 2026-12-13.2). Each ends at the indicator's own value, so
  the curve and the home tiles agree; area with no year is `no_year_share` (today only, never
  spread back).
- **Pace**: the average yearly gain of the last five complete years (release year − 6 to − 1),
  projected to 2030, against `needed_per_year` to reach 30%. Release 2026-12-13.2 (yearly table,
  built 2026-12-14): 0.4% in 2000 → 2.6% in 2010 → 7.7% in 2020 → 10.0% today, +0.40 points a
  year (2020–2025), 11.6% by 2030 at that pace; 30% needs +5.0 points a year (13× faster).
  Strict: 0.06% in 2000 → 2.0% in 2020 → 2.7% today, +0.14 points a year, 3.3% by 2030; 30%
  needs +6.8 points a year (50× faster). Area with no year: 0.25% (designated), 0.03% (strict).
- **Overlaps once**: `pipeline/v2/build/progress.py` writes `release/v2/tables/progress_units.parquet`
  (unit, group, year, km²): per 0.1° cell, each year's new area is measured as the union of the
  source polygons of that year onwards (older park first) and applied to the cell's protected sea
  area from `grid_cells`. It needs the curated WDPA/MPAtlas geometries, so it runs on the build
  laptop ([release-runbook.md](release-runbook.md) "Smaller rebuilds"). Without the table the
  server shows an **estimate** (each park's area by year, scaled to today's value, overlaps shared
  out) and says so (`status: "estimate"`, caveat `progress_estimate`).
- **Honest limits** (caveats in every answer, listed under the chart): removed or downgraded parks
  are not in today's WDPA (the past is drawn from today's map); MPAtlas levels are today's,
  drawn back; a few giant remote MPAs make most of the growth.
- **UI**: `/` "30×30 on paper" band: the four tiles stay; the bar is replaced by a step chart
  (2000 → today → 2030) with the 30% goal, a dashed "recent pace" line and a dotted "needed" line,
  a one-sentence summary and "About these numbers" (caveats + a table of every fifth year).
  The old bar comes back only if the endpoint fails.
- **Country details, built** **[Ours]** 2026-12-14 (package 5 of
  [v2-workflow-review.md](v2-workflow-review.md) §11,): the
  `/map` Summary of a country, territory or EEZ shows the same chart (`progressChart(p, {scope:
  "place"})`, not a copy) under "Against the 30% goal", between the distance rows and "What
  holds <place> back". It loads on its own (`GET /api/v2/progress?place_id=`), so the key
  figures never wait for it, and it prints. For a place there is **no "N× faster"** (Portugal's
  ratio is 338, Morocco's 2,267: meaningless with a pace near 0); the pace is in km² a year from
  new API fields `per_year_km2`, `needed_per_year_km2`, `remaining_km2`. Release 2026-12-13.2,
  Portugal: "4.5% designated · 25.5 points (440,127 km²) to 30%. Recent growth (2020–2025) about
  325 km² a year; 30% by 2030 would need about 110,000 km² a year." 30% is named as the global
  benchmark, not a binding national target (visible line + caveat `progress_global_benchmark`,
  sent for every scope except the world). The strict series is left out where it is not
  assessed (Fiji, Morocco: "Not assessed" in the legend and the table). Dated growth after the
  pace window (the release year; Portugal's strict 0.16% → 9.5% in 2026) is a pale band
  "After 2025: not in the recent pace" and a sentence, from `since_to_year_share`/`_km2`.
  Reconstructed years are the step areas; today's figure is a bar of its own per series, with
  the no-year part dashed on top (Home shows the same).

### 3. Comparing and prioritizing countries

**[Ours]** 2026-12-14: build this in **v2** (`/plan` and `/map` country details), and add a
safe link from v1's Place/Analysis area to `/plan` (at the bottom so v1 click positions do
not shift).

**[Ours]** 2026-12-14, built: one module,
`ocean_core/countries.py`, behind REST, MCP and the v2 UI.

- **Neighbours** come from `release/v2/tables/unit_neighbours.parquet` (units that share or
  touch a 0.1° grid cell; `pipeline/v2/build/neighbours.py`, written with the grid's area
  tables). Mapped to countries with `place_units`, so disputed waters follow ADR 0016. Home
  waters first (France: UK, Spain, Italy, Monaco, Belgium), then neighbours met only through
  overseas waters (France: Australia via New Caledonia, Brazil via French Guiana). Sea borders
  only: two countries with a land border and no shared sea are not neighbours.
- **"What holds this country back"** (in the UI since 2026-12-15 "Screening checks (our
  thresholds)", neutral "Below / Above threshold" pills, [Ours] scientific remediation WP4; the API
  fields are unchanged) is six checks, each with its value, its threshold in
  `rule` and holds back yes / no / not measured: protected share under 30%; strictly protected
  share under 10% of its waters (whole area since 2026-12-15.1, [Ours]; the sentence says "most
  protection still allows fishing" only when the breakdown's less protected area outweighs the strict); important wildlife areas under 30% protected;
  GFW fishing level high or very high; WGI rule of law below 0 (world average); IUU risk score
  3 or worse. The thresholds are ours and are stated on the card. No score, no ranking.
- **v1**: one country picked -> a "Compare with neighbours ↗" text link at the end of the
  results row "Well protected (MPAtlas) … 2+ types overlap …" opens
  `/plan?view=compare&place=<country>` in a new tab (2026-12-14: in the country details,
  in free space, no new line). A text link, not a button, so the row keeps its height and
  nothing below moves. It shows only with a single place, when v1's own "Compare (n)" is not on
  screen. (A first version put a card at the end of the Analysis tab; removed.)

| ID | Dimension | Today | Agreed approach |
|---|---|---|---|
| PT-3.1 | Compare a country with a neighbour | **Built 2026-12-14**: "Compare with neighbours" in `/map` country details and on `/plan` opens `/plan?view=compare&place=country:SEN` (the country and up to 6 home-water neighbours); each compare row has a "Neighbours" button. **[Ours] 2026-12-14** (package 6): the table also has Strictly protected (MPAtlas, fully or highly) and Wildlife areas covered, sortable, missing last, in the scatter too. API `GET /api/compare?with_neighbours=true`, `GET /api/v2/neighbours`; MCP `compare_places(with_neighbours=true)` | Sea neighbours from the 0.1° grid (above) |
| PT-3.2 | Where to focus first (per country) | **Built 2026-12-14**: `/plan?place=country:FRA` ranks only inside that place ("Only in France ×" chip, or "Only in a country or sea" box, on one row with the other filters); linked from `/map` country details ("Rank unprotected sites in France", renamed from "Where to focus first in France" 2026-12-14 so it does not read like a repeat of "What holds France back"). **[Ours] 2026-12-14** (package 4, WWF office hours 2026-11-26 **[Official]**: descriptive, not optimization): `/plan` is a screen, not advice: heading "Which areas deserve a closer look?", "Screening rank", badge "High under every strategy", and the line "A first screen of global data to choose what to investigate, not advice to protect a site." | `GET /api/v2/priorities?place_id=` (already in the API) |
| PT-3.3 | Against the 30% goal | **Built 2026-12-14**: "Against the 30% goal" in the `/map` Summary tab (countries, territories, EEZs): share, points and km² still to go for all protection and strict protection; "Still to protect for 30%" column in the `/plan` compare table. API: `target_30` on `/api/compare` rows and in `/api/v2/drivers` | km² = 30% of the place's area minus what is protected (strict: of the whole area since 2026-12-15.1, [Ours]; before, of the MPAtlas-"assessed" area) |
| PT-3.4 | What drives the problem in each country | **Built 2026-12-14**: "What holds <country> back" (six checks, above) under the 30% block. API `GET /api/v2/drivers`, MCP `country_drivers` (in the in-app chat since 2026-12-14, package 8) | Still no country league table ([product-vision.md](product-vision.md) §4) |

### 4. Trust in the data

**[Ours]** 2026-12-14: most of this is **already met** by `/methods`, `/data` (sources,
licences, quality checks), `/api/indicators/{id}/explain`, release IDs in exports/footer, and
the `Methodology` button already present on `/map` and v1's Data tab (`v1/index.html`).

| ID | Dimension | Today | Agreed approach |
|---|---|---|---|
| PT-4.1 | Direct path from every key figure to its method & limits | `/methods` and `/api/indicators/{id}/explain` exist; `/map` and v1 Data tab link to `/methods`. **[Ours]** 2026-12-14 (built, REQ-129): `/methods#<section>` keeps its hash and opens at that section with focus on its heading; v1's Analysis tab ends with a Methodology button to `/methods#m-important` (gap, well-protected and overlap rules), after the export so nothing moves. **No per-figure links** (2026-12-14: one Methodology button per view is enough, repeating it on every card is bad UI); `/map` keeps its one button in the Key figures row | Deep-link key figures to their exact section anchor on `/methods` (e.g. `/methods#pct-protected`) and keep real coverage/uncertainty notes inline (e.g. MPAtlas assessed share, WGI bands). **Skip synthetic High/Med/Low confidence labels** |
| PT-4.2 | Defend it in a report | Exports carry release id, time and disclaimer. **[Ours]** 2026-12-14 (built, REQ-129): one "Cite as" line (`Ocean Protection Gaps, data release <id>, <site>/methods (accessed <day>). Original datasets and licences: <site>/data.`) in `GET /api/report` and `/api/analysis-export` (JSON `cite_as`, CSV second comment line; MCP `get_report`, `export_analysis` too), the v1 gaps CSV, the v2 CSV and GeoJSON exports; `/methods#m-cite` "How to cite" shows it with a Copy citation button. Wording in `cite_as()` (`report.py`) and `citeAs()` (`frontend/src/cite.ts`) | Add a plain **"Cite as"** line (release ID, sources, URL) to exports and a "Copy citation" action on `/methods` / details. **Skip per-figure REST/MCP snippets** (developers already have `/data#api`) |

### 5. An assistant that fits real work

**[Ours]** 2026-12-14: **lead with MCP (`/mcp`, `/data#api`)** for partners' own sources,
private documents, and long-running work. Connecting their own assistant (Claude, Copilot,
internal agent) to our open MCP server keeps their confidential files and chat history on
their own side — safer and more capable than uploading documents into our web chat.

| ID | Dimension | Today | Agreed approach |
|---|---|---|---|
| PT-5.1 | Own sources, own ideas & data privacy | **Built 2026-12-14** (REQ-132): the v2 drawer ends with "Your own documents or ideas? Connect your own assistant to our MCP server, so your files and chats stay on your side" (link to `/data#api`). A selected drawn or uploaded area goes to `/api/chat` as `context.area` (name, box, GeoJSON up to 512 KB); the model sees only name and box and calls `analyze_area` with `geojson: "drawn_area"`, which the server replaces with the shape (`with_area`, `backend/api/chat.py`). While an area is selected the first example question is "What would protecting my drawn area add?". No in-app document upload | Make MCP the primary story for own documents/private work, with a clear 1-line callout in the chat drawer pointing to `/data#api`. Fix `v2/chat.ts` so drawn/uploaded areas are passed to the in-app chat for quick "what if" area questions. **Skip in-app document uploads** |
| PT-5.2 | Trust what the in-app assistant says | **Built 2026-12-14** (REQ-132): each v2 answer ends with "Used: place search, protection figures, …" in plain words (failed tools say "(failed)"); figures link to their `/methods` section in a new tab (`get_indicators` → `#m-protected`, `get_gaps` → `#m-important`, `analyze_area` → `#m-drawn`, …; lookups such as place search have no link). Honesty checks on map changes stay in `chat.py`. **[Ours] 2026-12-14, package 8:** the chat (shared by `/v1/` and v2) now has the analytical MCP tools too: `protection_progress` ("protection over the years" → `#m-protected`), `country_drivers` ("what holds it back" → `#m-wiring`), `rank_priorities` ("priority screening" → `#m-missing`) and `species_in_area` for places and sites ("wildlife records" → `#m-species`); only `upload_geojson` stays out. The prompt asks for progress in points and km² (never "N times faster"), 30% as a global benchmark, WDPA vs MPAtlas disagreements said plainly and rankings as a screening, never advice; a wording check (EN + FR) asks once for a rewrite otherwise ([chat-contract.md](chat-contract.md) "Tools") | Render the tools/figures used in `v2/chat.ts` too, with links to `/methods`. **Skip claim-by-claim verification** (too brittle/slow) |
| PT-5.3 | Not lose work & stay in control | **Built 2026-12-14** (REQ-132), v2 only: the chat and the unsent draft are kept in `localStorage` (`gdsc-v2-chat`, last 60 bubbles; the last 20 messages go back as history). "Clear chat" asks first in the drawer ("Clear chat" / "Keep it"). The answer that changed the map carries "Undo map change" (page, place, site, layers, tab and camera from before; only the newest change). While an answer runs, Stop replaces Send; it aborts the request and the server ends the agent (no more model calls, nothing cached). The v2 drawer now reads the streamed reply too, so map changes apply as they arrive. `/v1/` chat unchanged | Persist chat in `localStorage` with a confirm-before-clear button, Undo for the last chat map change, and a Stop (`AbortController`) button |

### 6. Reaching our partners

| ID | Dimension | Today | Agreed approach |
|---|---|---|---|
| PT-6.1 | The site in several languages | **[Done]** **[Ours]** 2026-12-14: classic `/v1/` and v2 (`/`, `/map`, `/plan`, `/research`, `/data`, `/methods`, `/play`) in English and French with one switch: globe button (v2: first in the top bar), `?lang=fr` kept in every in-site link and in the URL, the choice saved in the browser under one key for both, no guessing from browser settings; one JSON file per language, fetched only when that language is active (`frontend/src/locales/fr.json`, number templates `{0}`; 2026-12-14 moved out of TypeScript, [language-packs.md](language-packs.md)) | Done. More languages: one JSON file each. Stays English on purpose: names from the data (places, sites, species, bioregions), Field Brief and Research Lab texts (research records with verbatim quotes; a note says so in French), quotes, citations, code samples and copied agent prompts |
| PT-6.2 | The assistant in the user's language | **[Done]** **[Ours]** 2026-12-14: the model answers in the language it is asked in; the honesty checks know English and French and run for v1 and v2 alike (same `POST /api/chat`, [chat-contract.md](chat-contract.md)); French example questions ask in French on both pages; the answer is shown as written | Each new language adds its words to the checks, or the check moves model-side |
| PT-6.3 | Exports and caveats in the chosen language | **[Done]** **[Ours]** 2026-12-14: in French the v2 CSV (comment lines, standing notice, cite-as, section and measure labels) and GeoJSON (`cite_as`, `method`), the classic gaps CSV and the classic Export report (`GET /api/report`, `GET /api/analysis-export` with `lang=fr`: disclaimer, rules, cite-as, comment lines, "Combined" label) are French; column names, JSON keys, ids, statuses and numbers never change (machine form in files, French style on screen). Decision: `lang` only on those two REST downloads because the classic page's buttons link to them; English is the default and leaves the files unchanged; **no MCP `lang`** (agents translate JSON themselves). Map labels skipped: country and ocean names are not in the PMTiles but in `frontend/public/geo/*.geojson` built from world-atlas, which has English names only; French names need a new label build (e.g. Natural Earth `NAME_FR`) | Done, except map labels (needs a label-data rebuild) |

## Suggested order

**[Ours]** 2026-12-14, updated after review; effort S/M/L.

| # | Item | Effort | Why in this order |
|---|---|---|---|
| 1 | **PT-3.1–3.4** Country comparison, distance to 30%, per-country `/plan` filter & drivers (+ v1 link) | S–M | **[Ours]** 2026-12-14: built (see theme 3 above) |
| 2 | **PT-2.1–2.2** Protection growth curve (2000–2025) + 30×30 pace line + honest caveats | M | Strong visual story from curated WDPA `valid_from`, zero map-layer/tile changes. **[Ours]** 2026-12-14: built on Home (REQ-131); country details built 2026-12-14 (package 5, km² pace, no ratio) |
| 3 | **PT-5.1–5.3** Chat MCP pointer, `v2/chat.ts` persistence/tools/Undo/Stop + drawn-area context | S | **[Ours]** 2026-12-14: built (REQ-132, see theme 5 above) |
| 4 | **PT-4.1–4.2** Deep links to `/methods#<anchor>` + "Cite as" in exports | S | Small finish on top of `/methods` and `/data` that we already have. **[Ours]** 2026-12-14: built (REQ-129); open question for trust: MPAtlas zones carrying whole-park geometry are only flagged by caveat `mpatlas_shared_zone_geometry`, not fixed |
| 5 | **PT-1.2, 1.4, 1.5** Presentation mode, print/PDF layout, breadcrumb & scale bar | M | High-visibility board/public polish without canvas PNG fragility |
| 6 | **PT-6.1–6.3** EN/FR language switcher (globe + endonym) + multilingual chat honesty check | M–L | **[Ours]** 2026-12-14: done on `/v1/` (EN + FR) and on v2 with French exports (REQ-131); map labels left English (label-data rebuild) |
| 7 | **PT-1.1, 1.3** Saved views / story stepping + v2 display controls (font size, colour-blind, opacity) | M | Nice-to-have polish after the core six themes are covered |

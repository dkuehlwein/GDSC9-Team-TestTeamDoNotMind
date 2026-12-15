# Product Vision, Story & UX Architecture

**[Ours]** 2026-12-12: Single source of truth for **what we are building, who it is for, and how the site fits together**. Read this page first for the big picture.

- For API contracts and tables, see [v2-app.md](v2-app.md) and [contracts.md](contracts.md).
- For the shared evidence backend, see [evidence-record.md](evidence-record.md).
- For architectural decision records (ADRs), see [decisions/README.md](decisions/README.md).

---

## 1. Who We Are Building For

People who have **never read our ADRs, wiki, or chats**. When someone lands on the site cold, every page must answer three questions in plain English within 5 seconds:
1. **What is this page about?**
2. **Why should I care?**
3. **What do I do here / what do the other pages do?**

No internal schema jargon (`composite_score`, `not_available_yet`, `Robust`, `Core challenge data / v2 additions`, cryptic `kept · fixed · flagged` counts, or `GET /api/...` pills on human-facing sections) on non-technical pages. Always write for a human reader first.

### Honesty & Transparency Rule (Every Number)
Every number we present must be 100% clear on:
1. **What it actually measures** (plain-English definition, unit, and coverage — e.g., *"X% of the whole ocean confirmed fully or highly protected; MPAtlas gives a level for Y% of the recorded protection"*; [Ours] 2026-12-15: one denominator, the whole area).
2. **Its limitations** (what global data cannot see, missing values kept honest and never turned into `0`, uncertainty bands where available).
3. **How to dig deeper** (direct path to inspect sources on `/data`, investigate a shortlist with your own AI agent via `/mcp`, and share findings for others to check in `/research`).

### Consistent 3-Pillar Vocabulary (Everywhere)
Across `/map`, `/plan`, and `/play`, always use the exact same three plain-English pillar names:
1. **Wildlife value** — protection gaps, important wildlife habitats, coral reefs, seamounts, under-protected ecosystems
2. **Human use** — fishing intensity, commercial shipping, seabed mining claims, port distance
3. **Governance** — national rule-of-law & enforcement bands (with uncertainty) or international high-seas bodies (UN High Seas Treaty / BBNJ, regional fisheries, ISA)

---

## 2. The 3-Act Story (and the Shortlist Thread)

The site tells one coherent story about the global **30×30** ocean protection goal (protecting 30% of the ocean by 2030):

1. **Act 1 — The Reality Check (`/` Home):**
   **[Ours] 2026-12-15, the team’s desktop review.** Home shows protection on paper and confirmed strong protection as shares of the whole ocean. Four live figures lead directly to the 2030 progress chart. A single link to Methodology (`/methods#m-global`) explains sources, unresolved areas, the protection ladder and the historical data. Wildlife sites below 0.1% coverage have almost no recorded protection. They can still have local protections.
2. **Act 2 — Explore, Plan & Play (`/map`, `/plan`, `/play`):**
   Which areas deserve a closer look? Inspect **Wildlife value**, **Human use**, and **Governance** on the map; explore transparent priority rankings and trade-offs; solve real-place cases in the Ocean Case Files game; and build a shortlist to see how much it moves the needle toward 30%.
3. **Act 3 — Beyond Global Maps: Local Reality & Agent Collaboration (`/research`):**
   Global datasets hit an honest wall — every site in a country gets the same national governance score, and maps cannot see a local fishery dispute, a draft management plan, or a Blue Bond. Partner offices and researchers point their own AI agents at our open data (`/mcp`), verify numbers deterministically, quote primary sources verbatim, and pool findings into **Research Briefs** and the **Shared Evidence Record** (the PequalNP federated research model).

### The Shortlist Thread
The **30×30 Shortlist** runs through every act as the connective glue:
- **On `/map`:** Click an unprotected habitat (or draw a proposed reserve) → `+ Shortlist`.
- **On `/plan`:** Screen candidates → add sites worth a closer look to the shortlist and watch the 30% gauge move.
- **On `/play`:** A solved case offers *Add these sites to my shortlist* (the important wildlife areas the player's park covers; never ISRA).
- **On `/research`:** Shortlisted places highlight matching Research Briefs / Evidence findings, or generate an agent research prompt for the remaining sites.
- *UX guardrail:* Keep the shortlist quiet/hidden when empty (especially on Home) so it never clutters first-time visitors.

---

## 3. Site Map & Real Routes

Real paths replace `/v2?page=...` (keep `/v2?page=...` redirecting for backward compatibility).

**[Ours] 2026-12-15** (the team): these routes run on the one app,
[d31hwvaa0dwkwk.cloudfront.net](https://d31hwvaa0dwkwk.cloudfront.net); the first shared link
(older v1 build) was shut down. See [testing-deploy.md](testing-deploy.md#the-app).

| Route | Nav Label | Role | Core Contents |
|---|---|---|---|
| **`/`** | **Home** (and Logo) | **Home (Act 1)** | Compact 3-section page + minimal footer: (1) Hero explaining the 30×30 gap + Explore/Plan/Play CTAs + live "Ocean protection today" figures & a protection-over-the-years chart (since 2000, recent pace vs the pace needed for 30% by 2030), (2) plain-English 6-card (`3×2`) guide to every major area (**Explore Map** highlighting recorded marine animals, **Plan 30×30**, **Play: Ocean Case Files**, **Research**, **Methodology**, and **Data & API**) + 3-lens strip, and (3) 4 concrete real-place story teasers that all have real Research Briefs + map links (**Dogger Bank · Seychelles · Sargasso Sea · Torres Strait**). |
| **`/map`** | **Explore Map** | **Act 2 — Inspect** | Interactive MapLibre view, Layer Studio, place dossiers (**Wildlife value · Human use · Governance** + **Field Evidence**), Draw Area, and **`Ask the map`** chat (lives on `/map`, **not** in the global header). |
| **`/plan`** | **Plan 30×30** | **Act 2 — Prioritize** | **ONE unified Priority Leaderboard** (see §4) + Shortlist builder + honest-limits bridge to `/research` and `/data`. |
| **`/research`** | **Research** | **Act 3 — Evidence & Agents** | Dedicated space for the federated agent-collaboration (PequalNP) story: why global maps aren't enough, how verification works, curated **Research Briefs**, and the **Shared Evidence Record** (`/evidence`). Zero raw API/JSON-RPC clutter. |
| **`/data`** | **Data & Methods** | **Trust & Integration** | **[Ours] 2026-12-13** (the team): renamed from "Data & API"; one section bar `Sources & Licences` · `Methodology` (`/methods`) · `API, MCP & GIS` (`/data#api`) as pill links, the same bar on `/data` and `/methods` (`v2/datanav.ts`), replacing the separate Methodology button above two tabs. Unified technical & transparency hub: all datasets, licences, quality checks, and data standards on `Sources & Licences`, plus 3-card Integration Overview (MCP, REST/OpenAPI, GIS/STAC/PMTiles), Connect snippets, live MCP/REST playground, and full-width MCP tools grid on `API, MCP & GIS` (`/llms.txt` stays machine-discovery-only in `<head>`). |
| **`/play`** | **Play** | **Act 2 — Game** | **Ocean Case Files**: an investigation game for ages about 10 to 14 and curious adults, played inside the real `/map` with the same public APIs (see §9). `/play` lists the cases; a case opens on `/map?case=<id>`. |
| **`/methods`** | *(Data & Methods)* | **Trust** | **[Ours] 2026-12-12** (WWF office hours 11-26: plain-language limits plus a link to detailed methods): how every figure is calculated, in plain words, each section linking its `/api/indicators/{id}/explain`. The `Methodology` section of Data & Methods (that nav tab stays current here); also linked from the `/map` details and v1's Data tab; not in the footer (footer stays link-free). **[Ours] 2026-12-13** (not hidden at the bottom): the `/map` details show the Methodology button high up, right of a "Key figures" row above the summary cards, or in the selected-site header when a site is open. **[Ours] 2026-12-13** (the plain underlined links didn't fit the look): every entry point is a soft accent button with a book icon (`methodsButton` in `v2/ui.ts`, `.methods-btn` in v1), and the page has self-made SVG diagrams (since 2026-12-13 first "Where the numbers come from": sources → one release → one API → map, assistant/MCP and own tools, plus the site-vs-place scope rule in plain words, the team asked for it with [architecture.md](architecture.md); then country waters and disputed waters, MPA + OECM overlap counted once, MPAtlas levels, gaps, the 0.1° draw grid) in the map's own colours, so no image licences. **[Ours] 2026-12-13** ("still messed up, do it properly"): reworked so the drawings carry only shapes and numbered markers and every word sits in an HTML key beneath (no label can cross a line, readable on phones, dark mode via tokens); the EEZ drawing shows the neighbour's own zone, so the disputed part reads as the overlap of the two; each section puts its diagram in a right-hand column beside the text on wide screens (stacked under 1040 px). **[Ours] 2026-12-14** (partner theme 4, [partner-themes.md](partner-themes.md) PT-4.1–4.2): sections can be deep-linked (`/methods#m-important`; the page keeps the hash and opens there), v1's Analysis tab ends with a Methodology button to the gap rules, and a closing "How to cite" section gives the same "Cite as" line every export carries, with a Copy citation button. 2026-12-14: one Methodology button per view, no per-figure "How it's measured" links. |
| **`/v1/`** | **Classic v1** | **Original / Grader View** | The original v1 view, unchanged. Automated competition grader is pointed to `/v1/`. **[Ours] 2026-12-13** (the team): one addition, an `Explore the full tool` header button next to `Link` that opens `/` in the same tab (hidden on phones under 480 px, where the header has no room). **[Ours] 2026-12-14** (the team): a language switch, English and French, as a globe button right after `Explore the full tool` (Link, Display and Ask keep their place). English stays the default whenever there is no `?lang=` and no saved choice, so the grader's view is unchanged; French is kept in every link the page writes. Translated: the page's own text, caveats, glossary and dataset titles; not translated: place and site names, map labels, the MCP text. The chat answers in the language it is asked in. **[Ours] 2026-12-14** (PT-6, REQ-131): v2 has the same switch, so French is offered on every page only now that every v2 page works in it (we show only languages that work; a "coming soon" entry reads as broken). Downloads follow the page language: the classic Export report adds `lang=fr` to `GET /api/report` and the gaps CSV, v2 its CSV and GeoJSON, with French notes and labels but the same columns, keys and numbers. See [visual-identity.md](visual-identity.md#languages) and [partner-themes.md](partner-themes.md) PT-6. **[Ours] 2026-12-14** (the team approved): two fixes from eval 2026-12-13, no layout change: each layer row's label reaches over the indent to the panel edge, and the Export report hint names no file format. |

### Global Chrome Rules
- **Header:** Logo (`/`) · Nav tabs (`Home`, `Explore Map`, `Plan 30×30`, `Play`, `Research`, `Data & Methods`, `Classic v1`) · right controls (`Theme`, `Share`). **[Ours] 2026-12-13** (the team asked): a plain `Home` tab leads the nav, besides the logo. **`Ask the map` belongs on `/map` only**, not site-wide. **[Ours] 2026-12-14** (the team, [UX review](ux-review-2026-12-14/README.md) §4): nav order `Home · Explore Map · Plan 30×30 · Research · Play · Data & Methods` (Home stays); `Classic v1` moved out of the nav to the end of the right controls as a quiet button, same `/v1/` link. The bar folds by what fits, not by fixed widths (`v2/header.ts`): first the right buttons' labels, then the site name, then tighter nav padding; checked for EN/FR at 1280–1920 px and 100/125 % text (`ux-map-first.spec.ts`).
- **Footer:** Minimal single-line trust bar — indicative-data caveat + active data release ID. Do **not** repeat header links (`Classic v1`, `Data & Methods`) in the footer.
- **Language:** English by default; `?lang=fr` (or the saved choice) shows French on every page, `/v1/` included. Each language is one JSON file (`frontend/src/locales/fr.json`) fetched only when it is active; English loads nothing. Format and how to add a language: [language-packs.md](language-packs.md).

---

**[Ours] 2026-12-15, the team’s second desktop review.** V2 opens over the Atlantic. Compact map tools reveal their names on hover and keyboard focus. A country Summary prints a briefing with the map, key figures, protection breakdown, neighbouring waters when available, progress, screening checks and a dated citation. Screening uses neutral subjects with “Flagged”, “Not flagged” or “Not measured”. A shortlist question carries the site name, place and an editable question into Research. No question is posted until the user submits it. Missing measurements do not imply a future data release.

## 4. `/plan` Design: Unified Screening Ranking & Transparent Weightings

**[Ours] 2026-12-15, desktop review and `priorities.ts`.** Presets remain visible. Customize weights opens the pillar sliders and dataset settings. Plan links preserve strategy, weights, modes, search and filters. Shortlist gains mean additional protection on paper. Comparison uses indicator data when a comparison request fails and offers Retry. The Summary explains why confirmed strong protection can exceed protection on paper beside the figures.

**[Official]** WWF office hours 2026-11-26: the tool does descriptive analysis, not conservation
optimization; a standing line says it is not a recommendation. **[Ours] 2026-12-14** (package 4,
[v2-workflow-review.md](v2-workflow-review.md) §11): `/plan` uses screening words. Heading
*"Which areas deserve a closer look?"*, the table is the **Screening ranking** with a
**Screening rank** column, and one line above it: *"A first screen of global data to choose what
to investigate, not advice to protect a site."* The `/map` country button that opens it says
"Rank protection gaps in <place>".

Replaces the current 3 disconnected subtabs (which had no cross-type ranking and no global sorting).

- **Consistent 3-pillar framework (same as `/map`):**
  1. **Wildlife value** *(protection gap, wildlife habitats, coral reefs, seamounts, under-protected bioregions)*
  2. **Human use** *(fishing intensity, commercial shipping, seabed mining claims, port distance)* — with an explicit plain-English toggle: **`Urgent threat`** vs. **`Higher conflict / cost`**
  3. **Governance** *(national rule-of-law & enforcement bands with uncertainty)* — with an explicit plain-English toggle: **`Harder to enforce`** vs. **`Needs support first`**
- **No country league table & clear scope switch (never mix incomparable things):** Do **not** rank countries worst-to-best by rule of law inside a WWF tool. Above the leaderboard, provide a clear switch with a **1-line plain-English subtitle** explaining each scope:
  - **Wildlife sites** *(specific places mapped for marine life — EBSA, IMMA, KBA, ISRA; these feed `+ Shortlist`)*
  - **Ocean ecosystems** *(the 269 broad coastal & open-ocean biomes — MEOW/PPOW — to check that 30×30 protects every type of habitat)*
  - **Deep-sea features** *(seamounts & hydrothermal vents — filterable by mining claims; not shortlistable yet)*
  - Keep **Countries & EEZs** as a side-by-side comparison view, not a country league table.
    **[Ours] 2026-12-14** (partner theme 3, [partner-themes.md](partner-themes.md)): one click
    compares a country with the countries whose waters touch it (`/plan?view=compare&place=`),
    each row shows how far it is from 30%, `/plan?place=` ranks only inside one country, and
    `/map` country details say "Screening checks (our thresholds)" (until 2026-12-15 "What holds
    <country> back") as six stated checks, never a score.
    **[Ours] 2026-12-14** (package 6): the compare table also shows **Strictly protected
    (MPAtlas)** (fully or highly protected; "MPAtlas checked N%" under the value when MPAtlas has
    not assessed all of the place) and **Wildlife areas covered** (`pct_important_protected`),
    each from `GET /api/compare?indicator=`, sortable, missing values last as a status, and both
    in the scatter's measure lists. It fits 1920x1080 and 1280x800 without sideways scroll
    (`tests/frontend/countries.spec.ts`).
- **Governance for High Seas & multi-country areas:**
  - **High Seas:** Never show a cold `N/A`. Display *"International waters (UN High Seas Treaty / BBNJ, regional fisheries & ISA)"* and state plainly that the row is ranked on **Wildlife value** and **Human use** only.
  - **Multi-country / shared areas** (e.g., Dogger Bank, Torres Strait, Costa Rica Thermal Dome): Never average governance across countries. On **Wildlife sites**, display **each country's band** (plus `International waters` if partly high seas), and rank using the **weakest-link country** with a transparent note (*"Shared area · uses lowest national band"*).
  - **Ocean ecosystems:** One ecoregion/pelagic province can span a dozen countries, so leave Governance **out of the ranking** in the Ecosystems scope (rank on **Wildlife value** + **Human use**) and display governance bands for context only.
- **Missing values inside a pillar:** Never turn missing data into `0`. When a site lacks one dataset in a pillar (e.g., no coral in deep water), rank that pillar on the **remaining applicable datasets** (re-normalizing their weights) and note it honestly on the row (*"based on 2 of 3 datasets"*).
- **Two-level transparent weighting + sensitivity cues:**
  - **Default view:** 3 pillar sliders (**Wildlife value · Human use · Governance**) + 4 one-click strategy presets (*Balanced 30×30*, *Urgent Threats*, *Easier to Enforce*, *Wildlife First*).
  - **Expandable dataset controls:** Inside each pillar, toggle individual datasets on/off and adjust their relative weight.
  - **Teaching cues in plain English:** Mark sites that stay in the **top 10 or top 20% of the current scope, whichever is smaller** (minimum #1; hidden when fewer than 4 items) under all four strategies with a **`High under every strategy`** badge (was `Top pick across strategies` until 2026-12-14) (*"Stays near the top whether you prioritize urgency, support, or wildlife"*), and show rank-movement arrows (`↑ / ↓` vs. Balanced) so users see which results hold under any weighting vs. depend on it.
  - **Each pillar keeps its own real column:** Native values (`% protected`, `km²`, fishing, national governance band + uncertainty) are always visible. `GET /api/v2/context` keeps `composite_score: null`; ranking lives on a dedicated public endpoint (`GET /api/v2/priorities`).
- **Honest-limits callout (bridge to Act 3):** Explicitly note that this ranking is still a naive global first pass — to go deeper on a shortlist, connect your own AI agent via **Data & Methods (API, MCP & GIS)** and share findings for others to check in **Research**.
- **Auto-growing shortlist list:** As sites are shortlisted, the sticky shortlist chip container grows naturally (up to several rows) and offers a **`Show all`** toggle at 6+ sites so users can inspect all their selections on the way to 30%.

---

## 5. `/research` Design: Collaborative Ocean Research Lab

Dedicated, human-readable home for **Act 3** (inspired by `opengoat.com/rd`'s collaborative research desk, zero raw JSON-RPC clutter):

- **2-Column Visual Hero + Primary Actions + Quiet AI Assistant Bar + Lab Pulse:**
  - Left column: plain-English story (*"What global maps can't tell you"*), human-first CTAs (**`Read Field Briefs`**, **`+ Ask a question`**, **`+ Submit a finding`**), and stored team/handle pill.
  - Right column: matching editorial marine illustration (`/images/hero-research.png`).
  - Quiet AI assistant bar below hero top: 1-line explanation + **`Copy 1-line AI prompt`** (`#copy-join-line`) + plain-English **`Read agent instructions`** link (`/evidence/join.txt` — never bare `join.txt`).
  - **Lab Pulse strip (`GET /evidence/stats`):** live counts for `Open questions` · `Waiting for confirmation` · `Corroborated` · `Places covered` · `Contributing teams`.
- **Shortlist Bridge (when non-empty):** Highlights matching briefs/findings for the user's shortlisted places + **`Ask a question for my shortlist`** + **`Copy AI research prompt for my shortlist`**.
- **3-Card Orientation Strip (`How this page works`):** Explains the progression from **1. Field Briefs** (curated illustrated deep dives) → **2. Open Questions** (local questions waiting to be answered) → **3. Needs Confirmation → All Evidence** (community research leads awaiting independent review).
- **4-Tab Research Lab Workspace (`Field Briefs` is default on plain `/research`):**
  1. **`Field Briefs` (default):** Curated illustrated case studies (Dogger Bank, Seychelles, Sargasso Sea, Torres Strait) with `/research?brief=<id>` auto-activating this tab and linking back to the Research Desk.
  2. **`Open Questions` (The Research Desk):** Seeded on day one with the 13 open questions from our 4 Field Briefs plus 7 curated 30×30 global questions (20 total), searchable/filterable by place, topic, and status (`open` · `has_leads` · `answered`), with **`Investigate with your agent`** and **`Submit a finding`** actions on every card.
  3. **`Needs Confirmation`:** Active peer-review queue of live community `lead` findings (clearly distinguished from curated Field Briefs) with a 3-item verification checklist (figures recomputed against `ocean_core`, primary quotes checked offline, independent confirmation by a second team), plus **`Confirm / Dispute`** and **`Verify with your agent`**.
  4. **`All Evidence`:** Full searchable/filterable Live Shared Evidence Record (`GET /evidence/findings`; auto-selected when arriving from `/map?place=...`).
- **In-Browser Collaboration Modals (`<dialog>`):** Lightweight `team + handle` registration (`POST /board/register`, saved in `localStorage`) powers **Ask a Research Question**, **Submit a Finding** (with live **`Check figure now`** against `POST /evidence/check`), and **Confirm / Dispute**.
- **Bidirectional Link to Core Data (Living Knowledge Loop):**
  - **`/map` Place Details & `/plan` Shortlist:** Surface matching Field Briefs & Evidence findings AND a quiet **`Ask a question`** action that opens `/research?place=...&view=ask` with the place pre-filled.
  - **`/research` → `/map`:** Every question, brief, and finding links back to the place/lens on `/map`.
- **Verification Matrix & Contributing Teams:** Explicit **"How results are checked"** table (Automated checks vs. Independent review), **"What we never claim"** guardrail, and live **Contributing teams & offices** list (`GET /evidence/stats`).

---

## 6. `/data` Design: Data Sources & API Hub

Merges the old `Data & Sources` page with the technical API/MCP/GIS sections from the old `Agents` page into one predictable technical & transparency hub.

- **Hero (2 lines):** *"Open data, clear licences, and one public API"* — clean intro without raw `/llms.txt` button clutter (`/llms.txt` stays linked via `<link rel="alternate">` in `<head>` for automated agent discovery).
- **2-Tab Switch:**
  1. **`Sources & Licences` *(default)*:**
     - Filter by the **human categories** (`All` · `Protection` · `Wildlife value` · `Human use` · `Governance` · `Reference`) and keyword search (`#data-search`), plus click-to-sort column headers (`aria-sort`, missing values always sorted last) — drop internal `Core challenge data` / `v2 additions` labels and internal `extra datasets` release split strings (`releaseLine` shows one clean `Data release <id>`).
     - Table (**[Ours] 2026-12-13**, the team: it was wider than the page and cut off the Quality column): 5 columns that fit the page without sideways scrolling — Dataset (with its category), Updated, Licence (short name; full text in Details), **What's allowed** (the 4 licence questions in plain words in one cell: `Download` · `On the map` · `Figures` · `Commercial use`) and a `Details` button per row that opens a row underneath with `Cite as`, the **Quality check** in plain English (e.g., `17,716 records · passed`, then repaired geometries/codes, missing optional fields kept, excluded rows — never cryptic `fixed · flagged` counts), the full licence and the source link. On phones (≤ 640 px) each dataset is a card.
     - **Data standards strip (`How this data is handled`):** 3 compact cards below the table covering pinned releases, honest missing data, and original units & uncertainty.
  2. **`API, MCP & GIS` *(deep-linkable via `/data#api`)*:**
     - **Integration Overview (`grid-3`):** Equal-weight cards for **AI Agents (MCP)** (`Copy MCP endpoint`, `Discovery JSON`), **REST API (OpenAPI)** (`Open API docs`, `OpenAPI schema`), and **GIS & Map Tiles** (`STAC catalogue`, `Tile config`).
     - **Connect in 30 seconds** (`Claude / Cursor (MCP)` · `Python / Jupyter` · `QGIS / STAC / Map tiles`)
     - **Try it: live playground** (real `/mcp` call, request/response JSON, `Open on map →` link)
     - **Available MCP tools (full-width grid)** with a header link to matching REST routes in `/api/docs`.
- **GeoJSON Upload moved to `/map`:** `Upload area (GeoJSON)` moves directly onto `/map` next to `Draw area`, where users expect to add shapes to the map.

---

## 7. `/map` Design: Explore Map, Layer Studio & Place Details

Keeps the strong map workbench while removing internal v1/v2 jargon and wiring in the Shortlist and Field Evidence threads:

- **Layer Studio decluttering & source labels:** Remove the internal `All / Core / New` filter and `"New"` tags on Quick Views. Organize layers cleanly by search + consistent human groups (**Protection · Wildlife value · Human use · Governance · Reference**). Show **Plain English + Dataset/Acronym in brackets** in both Layer Studio and Legend — e.g., `Industrial fishing (GFW)`, `Protected areas (WDPA)`, `Unmonitored fishing (SAR)`, `Seabed mining claims (ISA)`, `Rule of law (WGI)` — so newcomers understand the layer immediately and experts recognize the source at a glance.
- **Map-first desktop layout (2026-12-14 [Ours], the team, [UX review](ux-review-2026-12-14/README.md) §1–§2, P1A):** the map dominates on first load (≥ 55 % of a 1366×768 screen, ≥ 40 % with a country open). A bare `/map` (no `layers`, `lens` or `case` in the URL) opens a simplified protection-gaps view, `gaps` + `wdpa-mpa` + `wdpa-oecm` (`MAP_DEFAULT_LAYERS` in `v2/urlstate.ts`), once per page load; Home's Explore Map gets it too. An emptied map is written as `layers=`, so a shared link, a reload and Back/Forward keep it empty. With nothing selected the details panel is one strip (name, a hint, `Show whole-ocean figures`; opening it is remembered in `gap-v2-world-details`); a place, site or drawn area opens the full panel, now at most 40 vh. Below 1440 px Layer Studio starts folded behind `Layers (n)`; an open/close choice is kept (`gap-v2-studio`). Below 1600 px the secondary map tools are icon buttons with tooltips; `Ask the map` keeps its label. Restoring the last visit on a bare `/map` is not built yet (requirement stays *Partly*).
- **Map Search & Toolbar:** Place search (`Find a country, sea or region…`) floats cleanly at top-left of the map so it stays visible even when the details drawer is collapsed. Top-right toolbar consolidates all map-specific actions: **`Ask the map`** (moved from the global header, styled as the **single primary labelled button**; docks cleanly to the right on desktop without overlapping map controls or place details) · **`Draw area`** · **`Clear selection`** *(shown when a place/site is selected or a polygon is drawn/uploaded; clears both back to the whole ocean)* · **`Upload GeoJSON`** (moved from `/data`) · **`World`** · **`+ / −`**. Layer Studio, `Ask the map`, the Case drawer, and Area Details all have draggable, keyboard-accessible resize handles (`role="separator"`, persisted in `localStorage`). The selected place and drawn/uploaded polygons are listed in a **`Selected areas`** section in Layer Studio (renamed from `My areas` 2026-12-12 [Ours], the team: there was no visible way to clear a map selection). The selected place sits on top (click to zoom, `×` to clear); polygons below (visibility toggle, click to inspect/zoom, export, remove); **`Clear all`** clears both. The section is hidden when nothing is selected, so the sidebar stays compact. Drawn polygons remain clickable on the map even after selecting another place, and automatically open a structured 3-column details dossier with horizontal **`Export GeoJSON`** and **`Clear drawn area`** header controls. A **`× Whole ocean`** button clears selected places back to the global view.
- **Selected Site Dossier (`?site=` from `/plan`, Home/Briefs, or map popups):** When a specific wildlife site (EBSA, IMMA, KBA, ISRA), protected area, or deep-sea feature is opened on `/map`, the map highlights and frames the site itself, the details header displays the **site's name**, type, size, `+ Shortlist` toggle, and a **`View all of <Place> →`** button, and on Summary the site's own **Key figures** replace the place's (site protection, strict protection, size & type, tracked fishing or depth, and a 5th card "Wildlife at this site", in the same cards as a place). **[Ours] 2026-12-14** ("the detail view is a mess"): the whole place moves to one folded section **"<place> as a whole"** that says "surrounding region" once; it is folded on Summary and open on Full context and, when the site has no animal count, on Wildlife & sites. Layout: [visual-identity.md](visual-identity.md) "Detail panel". **[Ours] 2026-12-13** (an MPA's Summary showed the Canadian EEZ's animals while its Wildlife tab showed none): one scope rule for every panel, see [architecture.md](architecture.md) "Scope rule". Place-level figures under a selected site sit in that folded section; a site without a figure of its own in the release (MPAs, OECMs, seamounts and vents get wildlife counts from the next species build, 2026-12-13) says "Not measured", never the region's number or 0; headings use names, never raw ids.
- **Consistent 3-Pillar Place Details (`Full context` tab):** Use the exact site-wide pillar names (**`Wildlife value` · `Human use` · `Governance`**). On the High Seas, show *"International waters (UN High Seas Treaty / BBNJ, regional fisheries & ISA)"* in the Governance card instead of a cold missing-data pill.
- **Field Evidence in Place Details (Act 3 loop):** Automatically check `/api/v2/briefs` + `/evidence/findings?place_id=...` for the selected place and surface a `Field Brief / local evidence findings → Read on Research` banner at the top (or, 2026-12-14, a muted *"Global data only — no local field evidence yet"* line with `Ask a question` and `Investigate on Research →` buttons at the end of the tab, never a callout at the top).
- **Shortlist Thread on `/map`:** Add **`+ Shortlist`** toggles on wildlife sites in the `Wildlife & sites` tab (renamed from `Key habitats & sites`) and in map popups, sharing state directly with `/plan`.
- **Marine Wildlife ("What lives here", 2026-12-13 [Ours]):** Built in two active layers (with modelled ranges / AquaMaps deferred):
  - **Known for (IMMA & ISRA):** A `Known for` line sits under the site's key figures on selected IMMAs/ISRAs (hidden where no designation names species) and at the top of `Wildlife & sites`, with WoRMS/everyday common names (ISRA names follow the challenge-only rule and stay out of `/play`).
  - **Recorded here (OBIS + GBIF):** A 5th Summary card (`Wildlife recorded`) links straight into the `Wildlife & sites` tab (headline cards with threatened species first, plain animal groups, Wikimedia photos linked by WoRMS id with an author and licence credit and a line-drawn group icon as fallback, searchable full list, and a calm survey-effort label combining record count + % sea cells sampled). Drawn/uploaded areas query OBIS live through our server cache (`Live from OBIS`), returning `unavailable` on error (never `0`). Per-species IUCN assessment years are omitted; the Red List `2023-1` snapshot and OBIS/GBIF/WoRMS sources are cited on `/data` and `/methods`. Species counts never enter the `/plan` ranking. With a site selected, the 5th card moves into the site's key figures and the tab shows that site's animals ("Wildlife in <site name>"); where the site has no count of its own the tab says "Not measured here" and shows the surrounding region's animals under their own heading (2026-12-13, [architecture.md](architecture.md)). Look and feel follow [visual-identity.md](visual-identity.md): OBIS and Red List are small soft buttons with an external-link icon, not bare links.
- **Lists in Wildlife & sites (2026-12-14 [Ours]):** unprotected wildlife areas, seamounts and vents use one site card (name, type · size, status pill, `Show on map` and `+ Shortlist` as small buttons) and show the first 6, then `Show all N`, which loads the rest on demand (up to 500 seamounts or vents; the API and CSV have them all).
- **Honest Summary Subtitles:** Keep the 4 headline cards clear on coverage and limits. "Strictly protected" on `/` and `/map` is the same share of the whole area ([Ours] 2026-12-15, one denominator); the sub names how much of the recorded protection has a known MPAtlas level and any unresolved km² (see [v2-app.md](v2-app.md)).
- **"Open on map" from a Field Brief** frames the brief's site (e.g. the Dogger Bank), not the whole surrounding sea.
- **Protection over the years in country details (2026-12-14 [Ours], partner theme 2, package 5):** the Summary of a country, territory or EEZ shows, under "Against the 30% goal", the same chart as Home for that place: designated and confirmed fully/highly protected since 2000 (reconstructed from the parks listed today), today's figure as its own bar, the 30% line named as the **global benchmark, not a national target**, and the pace in **km² a year** rather than "N× faster" (Portugal: about 325 km² a year recently, about 110,000 km² a year needed). Strict is left out where not assessed; growth in the release year is marked as outside the recent pace. It loads on its own and prints. Details: [partner-themes.md](partner-themes.md) PT-2, [v2-app.md](v2-app.md) "Progress over time".
- **`Ask the map` fits real work (2026-12-14 [Ours], partner theme 5, REQ-132):** the drawer keeps the chat and the unsent draft in the browser (`Clear chat` asks first), each answer names the data used ("Used: protection figures, …") with links to `/methods`, the answer that changed the map carries `Undo map change`, and `Stop` replaces `Send` while an answer runs. A selected drawn or uploaded area goes to the chat, so "what would protecting my drawn area add?" works. For their own documents, partners connect their own assistant to our MCP server (`/data#api`, one line at the foot of the drawer); there is no document upload into our chat. `/v1/` chat UI unchanged. **[Ours] 2026-12-14, package 8:** the shared chat (`/v1/` and v2) also answers with the analytical tools — protection over the years, what holds a country back, the priority screening and wildlife records for places and sites — reporting progress in points and km², 30% as a global benchmark, WDPA/MPAtlas disagreements said plainly and rankings as a screening, not advice ([chat-contract.md](chat-contract.md) "Tools").
- **One rule for where the map points (2026-12-13 [Ours]):** every way into `/map` (Home buttons, briefs, `/plan`, the game, the chat, deep links, Back/Forward) goes through one camera function. The newest request wins (a slow lookup or a drag never gets overridden by an older one); in-app moves frame box > site > place > whole ocean; a URL's exact camera (`at`) counts only on a full load and on Back/Forward. Details: "Where the map points" in [v2-app.md](v2-app.md).

---

## 8. Design Review Status (2026-12-12)

- [x] Overall 3-act story, real routes (`/`, `/map`, `/plan`, `/research`, `/data`, `/play`, `/v1/`), and shortlist thread
- [x] `/` Home (compact 3-section layout: 2-column Hero with editorial marine illustration + Explore/Plan/Play CTAs + full-width Act 1 tiles and protection-over-the-years chart below (partner theme 2, 2026-12-14), 6 icon-led subpage cards covering Explore Map & recorded marine animals, Plan 30×30, Play: Ocean Case Files, Research, Methodology, and Data & API + 3-lens strip, 4 illustrated real-place teasers with briefs)
- [x] Global header (`Ask the map` moved to `/map`) & minimal footer
- [x] `/plan` (scope switch for Wildlife sites / Ocean ecosystems / Deep-sea features with plain subtitles, 3-pillar `Wildlife value · Human use · Governance` + per-dataset weights, visual protection bars & governance band pills, `High under every strategy` badge for top-20%-capped-at-350 across all 4 strategies + movement arrows, weakest-link multi-country & High Seas rules, honest missing-dataset re-normalization, sortable side-by-side country comparison with missing values always sorted last, auto-growing shortlist chip list with `Show all` toggle, honest-limits bridge)
- [x] `/research` (collaborative Research Lab: 2-column visual hero with human-first CTAs + quiet 1-line `/evidence/join.txt` prompt bar, live Lab Pulse, 3-card "How this page works" orientation strip, 4-tab workspace starting on Field Briefs by default, Open Questions Desk seeded with 20 questions, Needs Confirmation queue, All Evidence, in-browser Ask/Submit/Review `<dialog>` modals with live figure check, validation matrix, contributors list, and bidirectional links from `/map` & `/plan`)
- [x] `/data` (2 tabs: `Sources & Licences` + `API, MCP & GIS`; human category filters; plain-English expandable Quality check; GeoJSON upload moved to `/map`)
- [x] Office hours gaps (2026-12-12, [office-hours-check.md](office-hours-check.md)): disputed waters left out of country figures ([ADR 0016](decisions/0016-disputed-waters-excluded.md); v1 "Include disputed waters" switch, `/map` summary names them), MPAs and OECMs shown apart under % protected, MPAtlas map legend splits less protected from not assessed (2026-12-13: and their shares under the strict figure, once the release is rebuilt), `/methods` page
- [x] `/map` (Layer Studio decluttered + `Selected areas` list (selected place + user polygons, each removable, Clear all); floating map place search; non-overlapping docked `Ask the map` drawer + `Upload GeoJSON` + `Clear selection` on map toolbar; drawn/uploaded polygons auto-open a 3-column structured dossier with inline `Export GeoJSON` & `Clear drawn area` and clickable map/place switching; selected wildlife/deep-sea sites via `?site=` highlight & frame the site and open a Selected Site Dossier above surrounding-region context; `× Whole ocean` selection reset; consistent 3-pillar names; `+ Shortlist`; Field Evidence banner)
- [x] `/play` Ocean Case Files, four cases playable with 2-column visual hero, illustrated case cards above a 4-step "How a case works" strip, and single-step guided drawer with Back/Next navigation (2026-12-12; see §9)

---

## 9. `/play`: Ocean Case Files (2026-12-12)

**[Ours]** 2026-12-12. Concept B of the game design doc, chosen over a
SimCity-style management sim because it teaches the real tool instead of a separate one.

- **Who it is for:** players about 10 to 14, and any adult who has never used the map. Every
  text is plain English; numbers say what they count and what they miss (for example, small
  boats without trackers).
- **Landing page (`/play`):** Welcomes cold visitors with a 2-column visual hero (`/images/hero-play.png`), plain-English appeal pills (`5–6 min per case`, `Real satellite & ocean data`, `Earn up to 3 stars`, `No signup needed`), and an immediate Case 1 CTA, followed by the 4 illustrated case cards (`/images/case-*.png`) in a 2-column grid and a compact 4-step *How a case works* strip underneath.
- **How a case works:** `/play` lists the cases. *Start case* opens `/map?case=<id>` with the
  case's place and layers, keeping Layer Studio visible on the left while docking a guided
  case mission drawer in the right-hand slot (where *Ask the map* normally sits; non-case map
  search, GeoJSON upload, CSV, and research banners are hidden to keep the map uncluttered):
  1. a sticky header with a live 4-step progress strip (`Sites · Ask · Clues · Park`) and a dynamic *Next:* prompt; only one step is shown at a time with `← Back` / `Next →` buttons (and clicking any progress pill jumps directly to that step, while adding a clue or finishing a park drawing jumps to Step 3 or Step 4 automatically);
  2. the story, goal, and candidate places, each with *Fly to*;
  3. scripted questions to made-up characters (a biologist, a fisher, a coast guard officer…),
     only 2 of 5 can be asked, and the answers quote real numbers;
  4. three evidence slots, filled with *Use as clue* buttons on the real *Full context* cards:
     *Why here?* (Wildlife value), *What's the trade-off?* (Human use), *Will it actually work?*
     (Governance);
  5. draw a park with the normal *Draw area* tool and submit.
- **Scoring is on the server** (`POST /api/v2/cases/{id}/score`, same grid analysis as *Draw
  area*). Three stars: *Protects what matters* (covers most of an unprotected candidate site and
  mostly unprotected sea), *Fair to fishers* (tracked fishing under the case's limit) and *Strong
  evidence* (a good clue in every slot). The result shows the expert's choice and why, and offers
  *Add these sites to my shortlist*.
- **Guardrails:** real places only; ISRA is left out of the game (layers, shortlist); no live
  chat model (*Ask the map* is hidden during a case); a case that blames a country's governance is
  reframed around how hard a place is to patrol.
- **Numbers in case text** use the research-brief format (`{num:<id>}`), recorded with
  `scripts/record_brief_numbers.py --cases local` and checked against the release by
  `tests/backend/test_cases.py`.
- **Cases** (2026-12-12, all four checked against release 2026-12-13.1). Each case has three
  stars: *Protects what matters* and *Strong evidence*, plus one star for the case's own lesson:
  1. *Fiji's next marine park* (Fiji): *Fair to fishers*, don't close the busiest fishing grounds.
  2. *The mountains under the sea* (South Pacific high seas, Louisville seamounts): *Protects the
     seamounts*, a park needs at least 10 seamounts inside; the high seas belong to no country.
  3. *The park far away* (four remote atolls, Marshall Islands): *Patrols can reach it*, the park
     must lie within about 400 km of a port on average. Framed around distance and patrol trips,
     never around the country's governance.
  4. *The claim* (Clarion-Clipperton Zone, North Pacific high seas): *Keeps clear of mining
     claims*, at most 5% of the park inside ISA exploration contracts.
- On the high seas the Governance card has no country measures, so its clue is the card itself:
  *International waters, no single country is in charge*.

- **Backlog (later, not scheduled)** **[Ours]** 2026-12-13: animals are a good hook,
  but the game extension waits for budget. Ideas, in rough order of value per effort, all built
  on §10 *What lives here*:
  1. *Animal clue cards*: a clue that quotes a recorded threatened animal ("Basking sharks have
     been recorded here"), from the precomputed species summary.
  2. A star *Protects a threatened animal* (the park covers cells where one is recorded).
  3. An animal collection across cases (each solved case adds the animals its park covers).
  4. A case built around one animal (for example a turtle nesting coast).
  ISRA species stay out of the game, like the ISRA layer.

---

## 10. *What lives here*: animals in a place (2026-12-13)

**[Ours]** 2026-12-13: which animals live in an area ("what we're protecting"). Built the
same day; how it looks on `/map` is in §7 ("Known for" and "Recorded here"), the API and data in
[v2-app.md](v2-app.md) (`/api/v2/species`). Decisions behind it:

- **Three answers, each labelled for what it is:** *Known for* (species named by IMMAs and
  ISRAs), *Recorded here* (OBIS + GBIF speciesgrids, with survey effort beside every count), and
  later *Likely here* (AquaMaps modelled ranges, a new dataset, CC BY-NC 3.0; not built).
- **A short list usually means nobody looked.** [Ours] 2026-12-13, OBIS checklist API: a
  2° × 1.2° box on the Dogger Bank has 2,256 recorded taxa, a bigger box in the open South
  Pacific (30° S, 130° W) has 6. So species counts stay out of the `/plan` ranking, and the
  wording is "recorded here", never "no threatened species".
- **No species points on the map:** lists per place and site only (rare species locations help
  poachers).
- **Photos are linked from Wikimedia, never copied**, each with author and licence (the team
  2026-12-13). [Official] 2026-12-13: the deployed server can reach the public internet,
  so drawn areas ask OBIS through our API.

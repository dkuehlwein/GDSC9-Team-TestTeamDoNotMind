# Visual identity

**[Ours]** 2026-12-13, the team asked for one guide after the animal cards shipped with plain
underlined links that did not match the rest of the site. Derived from `frontend/src/v2/v2.css`
as it is today. Read this before any UI change; when you add a new pattern, add it here in the
same PR. Applies to the v2 site (`/`, `/map`, `/plan`, `/play`, `/research`, `/data`,
`/methods`). `/v1/` keeps its own `style.css` and follows the same token rule.

## The look in one paragraph

A calm, ocean-blue research tool: white cards on a pale blue-grey page, one deep sea-blue accent
(`--accent`, #0b5f8f), a dark navy header, and dataset colours on the map. Colour carries
meaning (a status, a dataset), never decoration. Text is plain English for people who have never
seen the wiki (see [product-vision.md](product-vision.md) §1).

## Colour

- **Every UI colour is a token** in the `:root` block at the top of `v2.css` (`style.css` for
  v1). Rules never use a literal colour. Dark mode only redefines the tokens in the
  `:root[data-theme="dark"]` block. A new colour = a new token in both blocks.
- **Dataset colours stay fixed in both modes**: `COLORS` in `layers.ts`, `V2_COLORS` in
  `catalog.ts`. Diagrams and legends reuse them so a dataset looks the same everywhere.
- **Meaning of the token families** (use them for that meaning only):

| Tokens | Means | Used by |
|---|---|---|
| `--accent`, `--accent-soft`, `--accent-line` | Action, selection, "leads somewhere" | buttons, active tab, Known-for line, info callouts |
| `--good*` | Available, passed, fine | `pill-available`, `callout-good` |
| `--warn*` | No data, caution | `pill-not-available-yet`, `callout-warn`, mining |
| `--bad*` | Protection gap, harm | `pill-gap`, high pressure |
| `--error*` | Something failed | error boxes |
| `--na-*` | Not assessed / not applicable (never "0") | `pill-not-assessed` |
| `--new-*` | Our v2 addition | `pill-new` |
| `--rl-cr-*`, `--rl-en-*`, `--rl-vu-*` | IUCN Red List: critically endangered, endangered, vulnerable | `.rl-badge` on species cards |
| `--map-*` | Base map | `layers.ts` baseColors |
| `--md-on-*` | Text on dataset colours in `/methods` diagrams | `methods-diagrams.ts` |

- Text meets WCAG AA contrast on its background in both modes (`tests/frontend/theme.spec.ts`
  checks v1; check v2 by eye in both themes until it is tested).

## Type and spacing

- System font stack (`system-ui`, Segoe UI, Roboto…). No web fonts.
- Sizes only from the scale: `--fs-1` 0.72rem (captions, badges, pills), `--fs-2` (small body,
  hints), `--fs-3` (body), `--fs-4` (card headings), `--fs-5` (section titles), `--fs-6` (big
  stat values), `--fs-7` (page title). Nothing smaller than `--fs-1`.
- Headings use `--heading`; secondary text `--ink-2` (`.muted`). Numbers in stats use
  `tabular-nums`.
- Corner radius `--r` (8px) for cards and panels; 999px for pills and chips; 6px for buttons.
- **Spacing only from the scale** (2026-12-14): `--sp-1` 4px, `--sp-2` 8px, `--sp-3` 12px,
  `--sp-4` 16px, `--sp-5` 24px, `--sp-6` 32px, for every padding, margin and gap. 1-2px nudges
  for borders are fine. Inside a card `--sp-2`/`--sp-3`; between cards `--sp-3`; between
  sections `--sp-5`.
- **Enforced** by `frontend/src/css-guard.test.ts` (Vitest, runs in `check.sh`): the strict files
  (`src/details.css`, `src/v2/details.css`) may use tokens only; `style.css` and `v2.css` have a
  baseline count of raw values that may only go down. A new raw size fails the test.

## Detail panel

**[Ours]** 2026-12-14: the detail views of v1 and v2 had "different styles, uneven
info, no proper whitespace". One shape for both versions, top to bottom:

1. **Header**: the name (`--fs-5`, `--heading`), then one muted meta line: kind · size · scope
   chip. Actions in one group on the right, the main one first. Nothing else in the header.
2. **Key figures**: one grid of stat cards (`.stat`). Each card: title on one line (short,
   uppercase `--fs-1`), value on one line (`--fs-6`; a level word like "High" is a pill beside
   the number, not part of it), a sub-line of at most two lines. Longer explanations go behind
   the Methodology button or a `title`. All cards in a row are the same height.
   The same four figures in the same order everywhere: protected, strictly protected, key
   wildlife areas covered, tracked fishing (v2 adds wildlife recorded as a fifth).
3. **One callout** at most under the figures (the gaps line). A "no local evidence" note is a
   muted line, not a callout.
4. **Sections**: one heading style (`--fs-4`, `--heading`, `--sp-5` above, `--sp-2` below),
   an optional muted note on one line. No link or button styled as a heading.
5. **Metric row**: label left, value right (`tabular-nums`, never wraps the label onto 3 lines:
   the unit goes in the muted line if it is long), an optional bar, one muted source line.
6. **Site card**: name, "type · size", status pill, then the actions as `.btn-sm` buttons in
   the same place on every card (Show on map, + Shortlist). Same card for gaps, seamounts,
   vents and sites in view.
7. **Lists**: show the first 6, then a "Show all N" button. Columns of cards are one grid, so
   no column runs far past the others.
8. **Footer**: one `.details-foot` block at the end, `--fs-1`, `--ink-2`: scope notes (overseas
   waters, disputed waters), then the disclaimer, once.
9. **A selected site** replaces the key figures with the site's own (same cards); the whole
   place moves to a folded section "<place> as a whole". Say "surrounding region" once. No box
   inside a box inside a box: at most a card inside the panel.
10. **Units and rounding** come from one formatter: `km²` (never `km2`), `h/km²/yr`, the same
    decimals for the same metric in every tab.

v1 keeps its element ids, its tab and button labels and the order of its controls (graders and
eval specs click them); its changes are spacing, type and card shape inside that order.
In v1 (2026-12-14) the rules live in `src/details.css`; a selected site's buttons (Close, Show
stats for …) sit on the right of its "Selected area" row by CSS grid, after the cards in the DOM,
so the tab order did not change. A stat title that does not fit a narrow card wraps rather than
being cut off.
Checked by `tests/frontend/detail-panel.spec.ts` (screenshots of both panels).

In v2 the shapes are built once in `frontend/src/v2/panel.ts` (`section`, `foldSection`,
`statCard`, `metricRow`, `siteCard`, `cardList`, `setFootNotes`) and styled in
`src/v2/details.css`; `details.ts` and `species.ts` only call them. Units: `fishingRate()` and
`metricParts()` in `src/v2/format.ts` (a unit longer than "km²"/"km"/"t" goes to the muted line).
Two v2 details (2026-12-14): the "<place> as a whole" fold is a `<details>` with a
`--fs-4` summary, no box; the "global data only" note is a muted line at the end of the tab
with its two buttons, while a Field Brief banner still leads the panel. A WGI estimate row uses
the same bar as the other rows (its rank), with the ± error beside the value and the
−2.5…+2.5 scale in the tooltip.

## Buttons vs links

The rule the team asked for: **an action or a destination outside the sentence is a button, not
an underlined word.**

- `.btn` (bordered, neutral): ordinary actions. `.btn-primary` (filled accent): the one main
  action in a view. `.btn-soft` (pale accent with accent text): secondary actions that *lead
  somewhere*, like Methodology, OBIS, Red List.
- Sizes: default 34px, `.btn-sm` 30px, `.btn-xs` 24px pill (only inside dense cards, e.g. the
  OBIS / Red List links on species cards).
- **Icons in buttons**: `svgIcon(name)` from `pillars.ts` (24-unit line icons, `currentColor`,
  stroke 2). A link that opens another site gets the `external` icon after its label and
  `target="_blank" rel="noopener"`. Examples: `methodsButton()` in `ui.ts`, `sourceLink()` in
  `species.ts`.
- A plain underlined link (`a`, `.link-btn`) only **inside running text**, e.g. "See habitats,
  pressure and governance →" at the end of a sentence, or a photo credit.
- No emoji as icons. Group or object icons are line drawings like the rest
  (e.g. the animal group icons in `species.ts`).

## Pills, chips and badges

- **Status pill** (`statusPill()` in `ui.ts`, `.pill .pill-<status>`): small, bold, rounded;
  says what a value's status is (`Available`, `No data`, `Not assessed`). Its `title`
  explains it. In a wide table (the `/plan` compare table) a status pill may wrap to two lines
  so the table fits 1920 px without sideways scrolling (2026-12-14).
- **Filter pill** (`.group-pill`): a toggle button with `aria-pressed`; selected = filled accent.
- **Chip** (`.chip`): a suggestion you can click (quick views, example questions).
- **Effort pill** (`.effort-pill`) and **Red List badge** (`.rl-badge`): read-only labels; the
  badge shows the code in bold and the words after it ("**VU** Vulnerable").
- **Origin pill** (`.pill .pill-accent`): says who wrote a piece of content, e.g. "Field Brief"
  on map banners and "Seeded by the project team" on `/research` questions and findings
  (2026-12-14), so seeded content reads apart from community contributions.
- A pill never stands in for a missing number: missing is `null` with a status pill, never `0`.

## Cards and panels

- **Stat card** (`.stat`): uppercase `.stat-title`, big `.stat-value`, one `.stat-sub` line of
  what it measures and its limits. A card that opens something is a `<button>` with a
  hover border in `--accent` (e.g. `.wildlife-summary-card`).
- **Stat grids wrap**: `repeat(auto-fit, minmax(180px, 1fr))`. Any grid of cards uses
  `minmax(min(<size>, 100%), 1fr)` and `min-width: 0` on its children, so nothing runs past the
  right edge of a panel (2026-12-13: species cards).
- **Callouts** (`.callout`, `-good`, `-warn`, `-wait`): one short message with at most one action.
- **Check list card** (`.drivers`, 2026-12-14; reworded 2026-12-15, scientific remediation WP4):
  "Screening checks (our thresholds)", with the "not an official assessment" note right under the
  heading. A card of small bordered rows (`.driver`), each led by a neutral pill (`.pill-check`:
  "Flagged" / "Not flagged" beside a neutral subject such as "Rule of law") or the
  status pill "Not measured"; no red/green verdict ("Holds back" / "OK" are gone) and no
  `--bad-fill` border. Each row says its number in a sentence and its rule in muted text. Never a
  total or score. The API fields (`holds_back`, `summary`) stay as they are for agents.
- **Provisional pill** (`.pill-partial`, 2026-12-15): `--warn-bg`/`--warn-ink`, beside the world
  "strictly protected" figure on `/map` while the API status is `partial`.
- **v1 exception** (2026-12-14): the "Compare with neighbours ↗" link in v1's results row is
  an underlined text link, not a button, so the row keeps its height and no grader target moves.
- **Filter chip** (`.chip-filter`, `/plan` "Only in France ×"): a chip that says
  which filter is on, with a `×` button whose label says what clearing it does.
- Cards sit on `--card` with a 1px `--line` border; no heavy shadows (only floating map panels
  use `--shadow`).
- **Details strip** (2026-12-14): with nothing selected on `/map` the detail panel is one header
  row (`.details.is-strip`: name, a muted hint, one `.btn-soft` to open it); tabs, actions and
  body show once a place, site or area is picked.
- **Top bar** (2026-12-14): `.top-btn-quiet` (no border, `--header-ink-2`) for a secondary
  destination among the utility buttons (Classic v1). The bar folds by fit (`header.ts`
  `hdr-compact-1..3`), never by a width breakpoint, so longer languages and larger text fit.

## Map legend

- One row per layer: swatch (12px) on the first text line, label "Plain English (Acronym)"
  (`formatLayerLabel()`); a long label wraps beside the swatch, never under it.
- Legend head: small uppercase title in `--ink-2`.
- **Groups** (2026-12-14, UX review): MPAs and OECMs under "Designated conservation areas"
  (never "Already protected": designation is not effective protection), the four important
  wildlife area types under "Important wildlife areas", each still its own row (WWF reports MPAs
  and OECMs apart). Once one group has a heading every grouped row sits under its own; three or
  more wildlife types fold into one `<details>` line with their swatches. Protection gaps lead,
  with their rule in the label.
- **Gaps lead in the gaps view**: with `gaps` on, the wildlife area layers keep their outlines and
  their fill fades to a tint (`GAPS_CONTEXT_FILL` in `v2/map.ts`); the orange gap is the one
  strong fill. Shark & ray areas have their own slate blue (`V2_COLORS.isra`, wine `israCb` in
  the colour-blind palette), no longer the OECM teal.

**[Ours] 2026-12-15, desktop review.** Compact map buttons reveal the text label to the left on hover or keyboard focus. The printed country Summary uses the same tokens, keeps the map and legend together, hides interactive actions and starts the progress and screening section on a fresh page. The source line includes the release and access date.

## Charts

- **[Ours] 2026-12-14** Time charts (Home "protection over the years", `progress-chart.ts`):
  self-made SVG, `stroke: none` on the root (the global `svg` rule strokes everything for
  icons). Designated = `--accent-line` area, confirmed fully/highly = `--accent` area (the same
  pair as the old gauge keys `.g-paper` / `.g-strong`), the 30% goal a thin solid `--heading`
  line, "recent pace" dashed `--accent`, "needed" dotted `--bad` (the gap still to close); grid
  `--chart-grid`, ticks `--ink-2`, strong labels `--heading`.
  Labels sit at line ends (no number on every point); one native tooltip per year column; the historical table in Methodology for Home and in "About these numbers" for country charts.
- **A chart is a card** (2026-12-14: the full-width chart "doesn't really fit the VI"):
  `--card` with a `--line` border like the stat tiles, a `--fs-4` heading and one muted line. The
  plot keeps about its drawn size (max 760 px for a 760-wide viewBox) so its text matches the
  page's type scale instead of being blown up; the legend and the sentences sit beside it, and
  under it below 1100 px.
- **[Ours] 2026-12-14** Reconstructed years vs today (package 5): the past is the step areas;
  today's figure is a narrow bar per series just after the release year (`.pc-bar`, same fills
  as the areas), with area that has no recorded year as a dashed `--card` block on top
  (`.pc-bar-noyear`). Dated growth after the pace window is a pale `--chart-grid` band
  (`.pc-since`) with a legend key. The same chart sits in the `/map` Summary of a country,
  territory or EEZ (`.place-progress`, heading `h4` under the section's `h3`).
- **[Ours] 2026-12-15 Protection ladder** (`ladder.ts`, styles in `src/v2/details.css`; scientific
  remediation WP3): one card under the /map Summary key figures (`#protection-ladder`), in Methodology under the global figures explanation (`#reality-ladder`, `.is-compact`: shares only, no km² column) and in
  the drawn-area panel (`#area-ladder`). A 12 px stacked bar (`.ladder-bar`, `aria-hidden`: the list
  carries the same numbers) whose seven steps add up to 100% of the sea area, then a legend list
  (`.ladder-row`: swatch, label, share, km²). Step colours are tokens `--ladder-strict` (= accent),
  `--ladder-lower`, `--ladder-unknown`, `--ladder-nompatlas` (paling blues: designated),
  `--ladder-mpatlasonly` (violet: the other source), `--ladder-unresolved` (warn yellow),
  `--ladder-none` (the page background: no record), each defined in both theme blocks. Labels are
  fixed (2026-12-15): "Fully or highly protected (MPAtlas)", "Designated, lower protection",
  "Designated, level unknown", "Designated, not in MPAtlas", "MPAtlas only, not in WDPA", "Level
  unresolved (zones share one shape)", "No protection recorded in either source"; never
  "unprotected" or "checked waters". Muted notes under it: the source difference (MPAtlas strict
  area outside WDPA) and the unresolved area.

## Diagrams

- Self-made SVG only (no external images, no licence questions), in `methods-diagrams.ts`.
- Neutral fills from tokens through `.md-*` classes; dataset fills from `COLORS` / `V2_COLORS`;
  text on dataset colours uses `--md-on-*`. Every diagram has `role="img"`, an `aria-label` and
  a caption that says the point in one sentence.

## Photos

- Animal photos are linked from Wikimedia Commons, never copied (`photos.ts`), and every photo
  shows "Photo: author, licence" linking to its Commons page. While a photo loads, or when there
  is none, the card shows its group icon. Mock data never calls Wikimedia.

## Dark mode

- Set by the Theme menu (`data-theme` on `<html>`) or the OS. Only tokens change; check every
  new screen in both modes before the PR (screenshots of both for visual changes).

## Languages

**[Ours]** 2026-12-14 ("a language switch button according to best practices", French
first, v1 only). A globe button in the header right after "Explore the full tool" shows the
current language code (EN, FR) and opens a small panel like Display. Each language is named in
its own language ("English", "Français"), never with a flag, as a link with `lang` and
`hreflang`; the current one is ticked. On phones (≤ 480 px) the button moves into the Display
panel. French spacing: a no-break space before ":" and a narrow no-break space before "%" and in
thousands (7 607 834 km², 79,8 %). Dataset short names (MPA, OECM, EBSA, ...) and place and site
names from the data stay as they are. Translations live in `frontend/src/locales/fr.json` ([language-packs.md](language-packs.md)), keyed by
the English text; see [product-vision.md](product-vision.md) for what is and is not translated.

**[Ours]** 2026-12-14 (PT-6, v2): the same switch on every v2 page, as the first button of the top
bar (globe + code, the code stays visible on phones), sharing the saved choice with the classic page.
The v2 strings are in the same file; a key with `{0}`, `{1}` stands for
the same text with any numbers, so figures from the data need no pattern. Texts that are research
records (Field Briefs, Research Lab questions and findings, quotes) stay as written, with one note in
French saying so. In French a status pill may wrap (`html[lang="fr"] .pill`), since the words are longer.

## Words

- Plain English first, the dataset acronym in brackets: "Marine mammal habitats (IMMA)".
- Say what a number counts and what it misses, next to the number.
- Sentence case for labels and buttons; no internal jargon (`composite_score`,
  `not_available_yet`) on human pages.
- Honest wording for absence: "None recorded", never "none".

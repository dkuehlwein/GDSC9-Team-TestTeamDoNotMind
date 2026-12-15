# Showcase video: script and storyboard (draft 1, 2026-12-15)

> **As built (2026-12-15):** the film in `film/` follows this script with Fiji as the
> example place, the app's real globe instead of an "unrolling" map, and no full app
> screenshots. The final narration is in `voiceover.md`.

**[Ours]** 2026-12-15: eight steps, Understand → Educate. At most **2:00**.
It must feel like one animation, not a slide deck.

## Idea

**One ocean, one camera, one orange gap.** The camera starts in space and never cuts. It
moves down into one country, follows a gap through all eight steps, and pulls back out at
the end. The orange gap colour (the map's gap fill) is the thread the eye follows.

- **Step rail:** a small rail of eight dots sits bottom left the whole time. The current
  step's word and question slide in beside it and leave when the next step starts. This
  shows the structure without title slides.
- **Carry-over:** each step ends by turning one object into the next step's subject. The
  rows below say which object.
- **Real UI:** the app frames are captures of the deployed v2 app (Playwright, 2x scale,
  fixed URLs). The camera moves, cursor and highlights are added in code. The live map is
  never run inside the render.
- **Example place:** Seychelles. It has a Field Brief and Research questions, so steps 5–6
  show real content. `{SYC …}` numbers are read from the data release at capture time,
  never typed.

## Format

| | |
|---|---|
| Length | 1:55–2:00 |
| Frame | 16:9, 1920×1080, 30 fps |
| Voice | One calm narrator, about 150 words per minute, 207 words (about 85 s of speech, the rest is breathing room) |
| Captions | Always on, from the voice-over transcript, in a safe area above the step rail |
| Music | One quiet, hopeful track, cut to end on the end card; cuts land on beats |
| Look | Tokens from [visual-identity.md](../../wiki/visual-identity.md): sea-blue accent, navy, the map's dataset colours, system fonts, light theme |
| Data | Release `2026-12-15.2` (or the final release), stamped on screen in step 6 and on the end card |

## Script

Time · step · what we hear (VO) · what we see · on-screen text (never the same words as the VO).

### 0:00–0:08 · Opening

- **VO:** "The world has agreed on a goal: protect thirty percent of the ocean by 2030."
- **See:** Dark space. A slowly turning globe drawn in code, ocean in our sea blues. A thin
  ring around it fills to 30% and holds.
- **Text:** `30% by 2030` · small: `a global benchmark`
- **Carry-over:** the ring flattens into a horizontal progress bar as the globe unrolls into
  the flat map.

### 0:08–0:22 · 1 UNDERSTAND · Where are the gaps?

- **VO:** "Today, about ten percent is protected on paper. Only three point six percent is
  confirmed as strongly protected. So where are the gaps?"
- **See:** The globe unrolls into the real `/map` capture. The bar counts up to 10.0%, then a
  darker inner segment marks 3.6%. MPAs fade in green, OECMs in muted teal; then the orange
  gaps light up across the ocean.
- **Text:** `10.0% protected on paper` · `3.6% confirmed strong` · `share of the whole ocean`
- **Carry-over:** one orange gap in the western Indian Ocean pulses; the camera dives toward
  it.

### 0:22–0:36 · 2 EXPLORE · What is happening there?

- **VO:** "Zoom in anywhere. See the wildlife, the fishing and shipping around it, and how
  the waters are governed, all in one place."
- **See:** A continuous zoom onto Seychelles. The cursor clicks; the details panel unfolds
  from the right. Three pillar chips drop in one by one: Wildlife value, Human use,
  Governance. Layers switch on in step with them: wildlife areas, fishing activity,
  seamounts.
- **Text:** `Wildlife value` · `Human use` · `Governance` · `{SYC pct protected}` key figure
- **Carry-over:** the wildlife-site outlines on the map lift off as small cards.

### 0:36–0:50 · 3 PRIORITISE · Where should we focus?

- **VO:** "Rank the sites that are not yet protected. Change what matters most, and the list
  reorders. Some sites stay near the top whatever you choose."
- **See:** The lifted cards fly into the `/plan` screening ranking and become its rows. The
  preset switch moves from Balanced to Wildlife First to Urgent Threats; rows slide past
  each other with ↑ ↓ arrows. A `High under every strategy` badge stamps onto the rows that
  stay.
- **Text:** `Screening rank` · small, fixed: `A first screen, not a verdict`
- **Carry-over:** the top three rows get `+ Shortlist` and shrink into chips.

### 0:50–1:02 · 4 PLAN · What would protection achieve?

- **VO:** "Shortlist the strongest candidates, and see how far they would move the country
  toward thirty percent."
- **See:** The chips fly down into the progress bar from the opening, now for Seychelles. With
  each chip the bar ticks up and a small `+{x} pp` label pops. A dashed line marks 30%.
- **Text:** `{SYC now}% → {SYC with shortlist}%` · small: `extra protection on paper`
- **Carry-over:** one chip is pulled up out of the bar and opens like a door.

### 1:02–1:14 · 5 INVESTIGATE · What does the local evidence say?

- **VO:** "Global maps can't see a local fishing dispute or a draft management plan. So ask a
  local question, or point your own AI agent at our open data."
- **See:** The map behind dims. Through the door: the `/research` page and the Seychelles Field
  Brief. An `Ask a question` card fills in with the site name. A small agent icon connects
  to the data by a drawn line labelled `MCP`, and lines of a finding type out.
- **Text:** `What global maps can't see` · `Your AI agent → open data`
- **Carry-over:** the typed finding drops onto the page as a finding card.

### 1:14–1:26 · 6 VALIDATE · Can we defend our findings?

- **VO:** "Every finding gets independent checks. The number is recomputed, the quote is
  checked against its source, and a second team confirms. Every figure names its sources."
- **See:** Three check boxes on the finding card tick in turn: `Figure recomputed`,
  `Quote checked`, `Second team` (it waits, then ticks). The card's source line fans out into
  the source list: `21 sources · 25 datasets`, then a release stamp: `Data release
  2026-12-15.2`.
- **Text:** `Research lead → corroborated` · `21 sources · 25 datasets`
- **Carry-over:** the source list folds into the footer of a printed page.

### 1:26–1:38 · 7 COMMUNICATE · How do we convince decision-makers?

- **VO:** "Then turn it into a country briefing: the map, the key figures, the neighbours and
  a citation, ready for decision-makers."
- **See:** The three briefing pages (the printed country Summary) slide in and fan out like
  paper. The camera glides over page 1 (map and key figures) and page 2 (neighbours,
  screening checks). It stops on the citation line, which highlights.
- **Text:** `Country briefing · 3 pages` · `Cite as …`
- **Carry-over:** page 1's map turns over and becomes a case card.

### 1:38–1:50 · 8 EDUCATE · How do we bring others along?

- **VO:** "And bring others along. Students solve real ocean cases on the same map, in
  English or French."
- **See:** An Ocean Case Files card opens onto `/play`. A case plays on the map; the
  player's park covers a wildlife area and a `Case solved` mark lands. The language switch
  flips EN → FR and the labels turn over.
- **Text:** `Ocean Case Files` · `EN · FR`
- **Carry-over:** the camera pulls up and back out to space.

### 1:50–2:00 · Close

- **VO:** "One shared evidence base, for people and for AI. From the gap to the decision."
- **See:** Four small figures (a researcher, a policymaker, a student, an AI agent) settle
  above one bar: `Same evidence · one data release`. Behind them the globe turns again and
  its 30% ring returns. The step rail lights all eight dots, then fades.
- **Text:** `Ocean Protection Gaps` · end card URL · `Data release {id}`
- **Music:** ends on the end card.

## Numbers to fill at capture

| Placeholder | Source |
|---|---|
| 10.0%, 3.6% (whole ocean) | `GET /api/indicators?place_id=world`: `pct_protected` 0.0997, `pct_highly_protected` 0.0355 in release `2026-12-15.2` (read 2026-12-15) |
| `{SYC pct protected}`, `{SYC now}` | `GET /api/indicators?place_id=country:SYC`, `pct_protected` |
| `{SYC with shortlist}`, `{x} pp` | `/plan` shortlist gauge for the three shortlisted sites |
| 21 sources, 25 datasets | [solution-overview-pdf.md](../../wiki/solution-overview-pdf.md) (`release/v2/source_counts.json`) |

If the release changes before the render, every number is read again and the stamp changes
with it.

## Wording checks

- 30% is a global benchmark, not a national duty. No "times faster" multipliers.
- Both opening figures are shares of the whole ocean (one denominator).
- Rankings screen; they do not decide.
- Findings are research leads until a second team confirms them: "independent checks",
  never "verified".
- No claims about how AI handles data.
- Every AI-made image or shot is labelled. Code-drawn shapes need no label.

## Decisions

1. End card: the name only, no URL (2026-12-15).
2. Voice: a proper hosted voice for the final version, added last (2026-12-15).
   Order of work: video, then music, then voice.
3. Example place: **Fiji** ([Ours], 2026-12-15). Seychelles already has 32.6% of its waters
   designated, so the Plan step had nothing to show; Fiji has 0.9%, a real open question in
   Research and the first Ocean Case Files case.

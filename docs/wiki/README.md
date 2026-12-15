# Project wiki

Our team's notes on how the solution is built: product, architecture, API contracts, data
release and design decisions. Code documentation lives next to the code.

This is a cleaned copy of the wiki we kept during the challenge. Pages about our hosting setup,
the organizers' evaluation and internal reviews were left out, so a few older pages and ADRs
still link to pages that are not in this repo.

## Pages

| Page | What's in it |
|---|---|
| **[product-vision.md](product-vision.md)** | **Start here:** the big picture, 3-act story, route map (`/`, `/map`, `/plan`, `/research`, `/data`, `/play`, `/v1/`), and agreed UX design |
| **[architecture.md](architecture.md)** | Data-flow diagram (pipeline → release → API/MCP → panels, map), place ids and site keys, the scope rule, which endpoint feeds which panel |
| [visual-identity.md](visual-identity.md) | Colour tokens, buttons vs links, pills, cards, legend, diagrams, photos, dark mode, wording |
| [v2-app.md](v2-app.md) | v2 API contracts, MCP tools, map layers, research briefs, the `/play` game and the shortlist endpoint |
| [contracts.md](contracts.md) | v1 & v2 backend/data contracts and release formats |
| [chat-contract.md](chat-contract.md) | AI chat contract and guardrails |
| [evidence-record.md](evidence-record.md) | Shared evidence record at `/evidence`: findings per place from organisations' agents, number checks, offline quote verifier, API and MCP |
| [partner-themes.md](partner-themes.md) | Final requirements batch (2026-12-14): six partner themes split into checkable dimensions (`PT-…`) and what we built |
| [language-packs.md](language-packs.md) | The site in other languages: one JSON file per language (`frontend/src/locales/`), its format, how to add a language |
| [release-runbook.md](release-runbook.md) | Building a data release from the raw data: prerequisites, steps, smaller rebuilds, build times |
| [isra.md](isra.md) | ISRA data: what we kept, fixed defects, licence |
| [decisions/](decisions/README.md) | Decision records (ADRs): tiles, AI chat, overlap, CDN caching, GFW pressure, lint, unit tests, test tiers, v2 data, sea grid, evidence record, disputed waters |

## Tags

Entries carry a date, a source and a tag:

- **[Official]**: said by the challenge organizers.
- **[Reported]**: a participant's observation that the organizers have not confirmed.
- **[Ours]**: our own analysis or a decision we made.

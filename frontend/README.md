# Frontend

Vite + TypeScript + MapLibre. `npm run dev` (real backend) or `npm run dev:mock` (contract mock).
Browser tests live in `tests/frontend`; unit tests for pure helpers sit next to the code as
`src/*.test.ts` (`npm test`, under a second). Both run from `scripts/check.sh`.
`npm run lint` checks ESLint + Prettier and `npm run format` fixes both (run it before committing;
CSS and HTML are not reformatted, see `docs/wiki/decisions/0007-frontend-eslint-prettier.md`).

## Where the code is (`src/`)

`main.ts` only wires things up: it calls each module's `setup*()` in a fixed order and runs `boot()`.
Modules call each other's functions freely; none of them runs code at import time except
`state.ts`, which creates the map.

| File | What it does |
|---|---|
| `state.ts` | The shared `state` object, URL params, the `MapView` instance, dataset helpers |
| `url.ts` | `writeUrl`, the camera in the link (`?at=`), Copy link |
| `panels.ts` | Tabs (`?panel=`), collapsible filters/details panels, info buttons, map toggles and zoom/pan buttons |
| `search.ts` | Search box, grouped results, quick region chips |
| `selection.ts` | `selectPlaces`: fetch, highlight, fit, indicators, compare figures |
| `stats.ts` | Results panel: stats, caveats, scope line, compare table |
| `gaps.ts` | Results panel: gaps list, well-protected and types-overlap lines |
| `sites.ts` | Site card, map clicks, Sites in view |
| `layer-panel.ts` | Map layers (Place tab): layers grouped by category (the category filter), layer mode |
| `views.ts` | Analysis views (gaps, well protected, types overlap) and gap types |
| `legend.ts` | Base legend and the on-map legend |
| `sources.ts` | Data tab: data sources, help text, glossary |
| `upload.ts` | GeoJSON upload and the draw-an-area tool |
| `chat-actions.ts` | Chat hooks (`set_filters`, `move_map`), chat context, example questions |
| `headline.ts` | World headline |
| `mapview.ts` | Everything MapLibre: sources, layers, highlight, view styling |
| `layers.ts` | Dataset styles, colours, categories, view definitions |
| `api.ts`, `types.ts` | Backend client and response types |
| `chat.ts`, `draw.ts`, `resize.ts`, `dom.ts`, `format.ts`, `icons.ts`, `overlap-worker.ts` | Chat panel, draw tool, panel resize, DOM and formatting helpers, overlap fallback worker |

# Ocean Protection Gaps: GDSC 2026 "Decode the Deep"

[![Watch the 2-minute video](docs/submission/video-poster.jpg)](docs/submission/ocean_protection_gaps_team_TestTeamDoNotMind_video.mp4)

**▶ [Watch the 2-minute video](docs/submission/ocean_protection_gaps_team_TestTeamDoNotMind_video.mp4)** (MP4, 48 MB)

Our team's solution for the Global Data Science Challenge 2026 (GDSC 9), built for WWF
researchers and their AI agents: where is the ocean protected, where are the gaps, and which
places would close them fastest?

- **Map** (`/map`): every country, sea and high-seas area with its protected share, the gaps
  (important wildlife areas with no protection), fishing pressure, deep-sea features, shipping,
  species and governance context.
- **Plan** (`/plan`): rank unprotected sites, build a shortlist and see what it would add toward 30×30.
- **Research** (`/research`): field briefs and a shared evidence record where organisations'
  agents post findings that are checked against our numbers.
- **Play** (`/play`): *Ocean Case Files*, an investigation game for students on the same data.
- **Data & Methods** (`/data`, `/methods`): every source, licence, quality report and method.
- **API and MCP**: the same figures over REST (`/api`, `/api/v2`) and an MCP server at `/mcp`,
  so any AI assistant can use them. The in-app chat is an agent on Amazon Bedrock using those
  MCP tools.
- **Classic view** (`/v1/`): the first version of the tool.

The two-page overview and the 2-minute video we submitted are in
[`docs/submission/`](docs/submission/).

## Repository layout

| Path | What |
|---|---|
| `pipeline/` | Offline data build: one adapter per dataset, faces, sites, the 0.1° sea grid, map tiles |
| `release/`, `release/v2/` | The built data release the server reads (metadata only in this repo, see below) |
| `ocean_core/` | Query layer: every figure the API, MCP tools and chat show comes from here |
| `backend/` | FastAPI app: REST API, MCP server, chat, uploads, evidence record |
| `frontend/` | Vite + TypeScript + MapLibre UI, with a built-in mock API for development |
| `tests/` | `pipeline/`, `backend/` (pytest), `frontend/` (Playwright on the mock), `board/` |
| `docs/wiki/` | Product vision, architecture, API contracts, design decisions (start at [docs/wiki/README.md](docs/wiki/README.md)) |
| `scripts/check.sh` | Runs all tests |

## Quick start (mock data, no downloads)

The frontend ships with a mock API, so you can see the whole app without any data:

```sh
cd frontend
npm ci
npm run dev:mock        # http://localhost:5173
```

The mock covers a handful of places; figures in it are illustrative only.

## Data that is not in this repo

The built tables (`release/**/tables/*.parquet`) and the map tiles (`*.pmtiles`) are **not**
included. Several source datasets do not allow redistributing their data (WDPA, IMMA, KBA,
MPAtlas, ISRA), and our tables carry their site names, ids and attributes. The metadata that
describes each release is included: `release/datasets.json` and `release/v2/datasets.json`
(sources, versions, licences, citations), `release/manifest.json`, and the quality reports
in `release/quality/` and `release/v2/quality/`.

To run the app on real data you download the sources yourself and build the release. This
takes a few hours (mostly downloads) and a machine with ~16 GB RAM.

### 1. Tools

- Python 3.12 and [uv](https://docs.astral.sh/uv/) (the pipeline has its own environment: `uv sync --project pipeline`)
- Node 22
- tippecanoe and pmtiles for the map tiles: see [`pipeline/tiles/README.md`](pipeline/tiles/README.md)

### 2. Download the core datasets (by hand)

Put them under `../resources/Datasets/` next to the repo (or set `GDSC_RAW_DIR`). Each needs
an account or acceptance of the provider's terms, so there is no download script. The adapters
expect these paths (file names include the version we used; a newer version may need the
constant in the adapter updated):

| Dataset | Get it from | Put it at (under `GDSC_RAW_DIR`) | Adapter |
|---|---|---|---|
| EEZ × IHO intersect v5 (Flanders Marine Institute) | https://www.marineregions.org/downloads.php | `EEZ/Intersect_EEZ_IHO_v5_20241010.shp` | `pipeline/adapters/eez.py` |
| WDPA + WD-OECM (UNEP-WCMC & IUCN, Protected Planet) | https://www.protectedplanet.net/en/thematic-areas/wdpa | a `WDPA*.gdb` folder (found by pattern) | `wdpa.py` |
| MPAtlas (Marine Conservation Institute) | https://mpatlas.org (request the export) | `mpatlas_export_geo_w_tables_2026-09-14.gdb/mpatlas_published_summary_export_2026-09-14.gdb` | `mpatlas.py` |
| EBSAs (CBD) | https://www.cbd.int/ebsa/ | `EBSA_Workshop/*.zip` (one shapefile per regional workshop) | `ebsa.py` |
| IMMAs (IUCN Marine Mammal Protected Areas Task Force) | https://www.marinemammalhabitat.org/imma-eatlas/ | `IMMA layer for distribution - non-commercial/iucn-imma.gpkg` | `imma.py` |
| KBAs (World Database of Key Biodiversity Areas) | https://www.keybiodiversityareas.org/ | `KBA_Data/KBA_Data/KBAsGlobal_2026_March_01_{POL,PNT}.shp` | `kba.py` |
| ISRAs (IUCN SSC Shark Specialist Group) | https://sharkrayareas.org/e-atlas/ (data request; the licence does not allow public web maps) | `isra_all/isra_all.shp` + `isra_all.csv` | `isra.py` |
| Global Fishing Watch AIS fishing effort v3 | https://globalfishingwatch.org/data-download/datasets/public-fishing-effort (Zenodo 10.5281/zenodo.14982712) | the 13 `fleet-monthly-csvs-10-v3-<year>.zip` in `../resources/global-fishing-watch/fishing-effort-v3/` (or set `GDSC_GFW_DIR`) | `gfw.py` |

Natural Earth land polygons download themselves on the first tile build. The UN M49 region
table is included (`pipeline/data/m49.csv`).

GFW is optional: without its zips the build skips it and fishing pressure shows "not available
yet". The other seven are required by `pipeline/build_release.sh` as it stands; we never built
without ISRA. The ISRA licence does not allow showing ISRA shapes on public maps; the challenge
organizers allowed it for the competition only, so do not publish a map built with them.

### 3. Download the v2 datasets (scripted)

The 13 extra datasets (ISA contracts, seamounts, vents, ecoregions, coral reefs, ports,
shipping density, governance indicators, IUU index, dark fishing, Ocean Health Index, World
Bank indicators, OBIS species grids; ~3.2 GB) download with one script:

```sh
pipeline/download_v2_data.sh            # into ../resources/ (or $GDSC_V2_RAW_DIR)
pipeline/download_v2_data.sh --verify   # check what is there
```

### 4. Build the release

```sh
RELEASE_ID=2026-12-15.1 pipeline/build_release.sh                       # v1 tables + 12 tile layers (~25 min)
SHIPPING=1 SPECIES=1 RELEASE_ID=2026-12-15.1 pipeline/build_release_v2.sh # v2 tables + 8 tile layers (~30 min)
python scripts/record_brief_numbers.py local && python scripts/record_brief_numbers.py --cases local
```

Commit (or at least keep) `release/` after the v1 build: the v2 build checks that it did not
change any v1 file. Details, smaller rebuilds and measured build times:
[docs/wiki/release-runbook.md](docs/wiki/release-runbook.md). What each table contains:
[docs/wiki/contracts.md](docs/wiki/contracts.md) and [docs/wiki/v2-app.md](docs/wiki/v2-app.md).

### 5. Run it

```sh
cd frontend && npm ci && npm run build && cd ..
uv run --no-project --python 3.12 --with-requirements backend/requirements.txt \
  uvicorn backend.api.main:app --port 8080      # RELEASE_DIR defaults to ./release
```

Open http://localhost:8080. With tiles in `release/tiles/` and `release/v2/tiles/` the server
serves them itself. Or build the image with the `Dockerfile` (it bakes `release/` in; tiles
stay outside the image, see [ADR 0001](docs/wiki/decisions/0001-tiles-on-s3.md)).

The chat needs AWS credentials with access to a Claude model on Amazon Bedrock; without them
the chat says it is unavailable and everything else works.

## Tests

```sh
scripts/check.sh --fast    # lint, unit tests, pytest, Playwright smoke tests on the mock
scripts/check.sh           # everything (Playwright runs against the mock API)
```

Backend tests that need the real release skip when `release/tables/` is empty. The
pipeline tests that plant defects with the challenge's starter `DefectSeeder` need that file in
`tests/organizer/defect_seeder.py`; it is the organizers' code and is not included here.

## Licence

The code is MIT licensed (see `LICENSE`). The data is not: see below.

## Data licences and citation

Each dataset keeps its own licence and citation; they are listed in `release/datasets.json`,
`release/v2/datasets.json` and on the app's `/data` page. Several are non-commercial only
(GFW, WDPA, IMMA, KBA, MPAtlas, ISRA, OBIS species, vents, UNEP-WCMC layers).

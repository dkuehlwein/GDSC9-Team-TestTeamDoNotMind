#!/usr/bin/env bash
# Build the v2 additions into solution/release/v2/ (resources/V2_ADDITIONAL_DATASETS.md).
# Runs offline on the laptop AFTER pipeline/download_v2_data.sh and pipeline/build_release.sh
# (it needs the raw v2 datasets, the v1 curated units, faces-work/faces_geom.parquet and the
# layer files). Never touches a v1 release file.
#   download_v2_data.sh -> adapters -> faces --add-layer -> deep-sea tables -> bioregions -> coral -> context -> grid -> progress -> site pieces -> tiles
# Steps that need the 9.8 GB shipping raster run only with SHIPPING=1; recorded species with SPECIES=1. TILES=0 skips the map tiles
# (release/v2/tiles/*.pmtiles + "tiles" in release/v2/manifest.json; needs tippecanoe + pmtiles).
set -euo pipefail
cd "$(dirname "$0")/.."
RELEASE_ID="${RELEASE_ID:-$(date +%Y-%m-%d).1}"
WORKERS="${WORKERS:-$(( $(sysctl -n hw.ncpu 2>/dev/null || nproc) - 2 ))}"
BUILD="${GDSC_BUILD_DIR:-.build-cache/gdsc-build}"
RAW_V2="${GDSC_V2_RAW_DIR:-../resources}"

run() { echo "== $*"; uv run --project pipeline python -m "$@"; }

[[ -f "$RAW_V2/seamounts-gsfm/Seamounts.zip" ]] || { echo "v2 raw datasets missing in $RAW_V2: run pipeline/download_v2_data.sh first" >&2; exit 1; }
[[ -f "$BUILD/faces-work/faces_geom.parquet" ]] || { echo "no $BUILD/faces-work/faces_geom.parquet: run pipeline/build_release.sh first" >&2; exit 1; }

run pipeline.v2 adapters all
[[ "${SHIPPING:-0}" == 1 ]] && run pipeline.v2 adapters shipping
# ADR 0013: v2 layers split the v1 faces one at a time; --rebuild after the v1 faces change.
run pipeline.build.faces --add-layer all --rebuild --workers "$WORKERS" --release-id "$RELEASE_ID"
run pipeline.v2.build.deepsea --workers "$WORKERS"
run pipeline.v2.build.bioregions --workers "$WORKERS"
run pipeline.v2.build.coral --workers "$WORKERS"
run pipeline.v2.build.context
# ADR 0014: shared 0.1 degree sea grid (port distance always, shipping if its cells exist).
run pipeline.v2.build.grid --workers "$WORKERS"
# Partner theme 2: protection by year per unit (reads grid_cells + curated WDPA/MPAtlas geometries).
run pipeline.v2.build.progress --workers "$WORKERS"
# Shortlist what-if: important sites cut by unit, protection and each other (exact, no double counting).
run pipeline.v2.build.site_pieces --workers "$WORKERS"
# Recorded species (OBIS speciesgrids, 1.5 GB in $RAW_V2/obis-speciesgrids) only with SPECIES=1.
# The grid step above also wrote $BUILD/v2/grid/species_site_cells.parquet (MPAs, OECMs, seamounts,
# vents), so those sites get counts of their own (docs/wiki/architecture.md).
[[ "${SPECIES:-0}" == 1 ]] && run pipeline.v2 adapters species
# v2 map tiles (pipeline/tiles/build_tiles_v2.py); the shipping layer skips itself without grid cells.
if [[ "${TILES:-1}" != 0 ]]; then
  echo "== v2 tiles"
  GDSC_BUILD_DIR="$BUILD" pipeline/tiles/build_tiles.sh --v2
fi
uv run --project pipeline pytest tests/pipeline -q -k v2
git status --short release/ | grep -v ' release/v2/' && { echo "v1 release files changed: v2 must not touch them" >&2; exit 1; } || true
du -sh release/v2

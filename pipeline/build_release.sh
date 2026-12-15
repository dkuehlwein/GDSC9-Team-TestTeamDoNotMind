#!/usr/bin/env bash
# Build a full release into release/ from the raw datasets.
# Runs offline (never in the server). Order matters:
# adapters -> places -> faces -> sites -> pressure -> tiles -> manifest.
set -euo pipefail
cd "$(dirname "$0")/.."
RELEASE_ID="${RELEASE_ID:-$(date +%Y-%m-%d).1}"
WORKERS="${WORKERS:-$(( $(sysctl -n hw.ncpu 2>/dev/null || nproc) - 2 ))}"

run() { echo "== $*"; uv run --project pipeline python -m "$@"; }

run pipeline.adapters all
run pipeline.build.places
run pipeline.build.faces --workers "$WORKERS" --release-id "$RELEASE_ID"
run pipeline.build.sites --workers "$WORKERS"
# ADR 0006: fishing pressure needs the GFW cells (pipeline.adapters gfw); without them the
# release keeps pressure "not available yet".
if [[ -f "${GDSC_BUILD_DIR:-.build-cache/gdsc-build}/gfw/cells_monthly.parquet" ]]; then
  run pipeline.build.pressure --workers "$WORKERS"
else
  echo "== pressure skipped: no GFW cells (run: python -m pipeline.adapters gfw)"
fi
# TILE_LAYERS=imma rebuilds only that layer (~15 s) instead of all (~11 min).
echo "== tiles"; ./pipeline/tiles/build_tiles.sh ${TILE_LAYERS:+--layers "$TILE_LAYERS"}
# ADR 0004: the overlap layer must ship, or the UI falls back to slow in-browser maths.
[[ -f release/tiles/overlap.pmtiles ]] || { echo "release/tiles/overlap.pmtiles missing (ADR 0004): run pipeline/tiles/build_tiles.sh --layers overlap" >&2; exit 1; }
run pipeline.build.manifest --release-id "$RELEASE_ID"
uv run --project pipeline pytest tests/pipeline -q
du -sh release

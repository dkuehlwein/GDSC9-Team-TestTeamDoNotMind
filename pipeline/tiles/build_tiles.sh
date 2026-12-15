#!/usr/bin/env bash
# Build release/tiles/*.pmtiles. All arguments go to build_tiles.py (--help for options).
#   ./build_tiles.sh                                   # all layers, real curated inputs
#   ./build_tiles.sh --layers land,eez,units           # basemap layers only
#   ./build_tiles.sh --input-dir "$TMPDIR/gdsc-build/sample-curated"
#   ./build_tiles.sh --v2 [--layers seamounts,ports]   # v2 tiles -> release/v2/tiles (build_tiles_v2.py)
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# Tools live in solution/.build-cache/tools (gitignored, survives sessions); scratch is a fallback.
export PATH="$HERE/../../.build-cache/tools/bin:$PATH"
SCRIPT="$HERE/build_tiles.py"
if [[ "${1:-}" == "--v2" ]]; then SCRIPT="$HERE/build_tiles_v2.py"; shift; fi
exec uv run --isolated --python 3.12 --no-project --with-requirements "$HERE/requirements.txt" \
  python "$SCRIPT" "$@"

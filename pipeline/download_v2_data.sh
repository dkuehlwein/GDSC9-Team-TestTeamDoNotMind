#!/usr/bin/env bash
# Download the raw v2 datasets into $GDSC_V2_RAW_DIR (default: ../resources/).
# Runs offline before pipeline/build_release_v2.sh or pipeline/tiles/build_tiles.sh --v2.
#
# Examples:
#   pipeline/download_v2_data.sh                    # all 13 v2 datasets (~3.2 GB incl. 2.1 GB OBIS species)
#   pipeline/download_v2_data.sh tiles              # 7 spatial datasets needed for v2 tiles (~1.0 GiB)
#   pipeline/download_v2_data.sh tiles --no-shipping  # 6 tile datasets without the 480 MB shipping zip
#   pipeline/download_v2_data.sh species            # OBIS speciesgrids only (2.1 GB)
#   pipeline/download_v2_data.sh --verify           # check already-downloaded files
#   pipeline/download_v2_data.sh --list             # show local status and sizes
set -euo pipefail
cd "$(dirname "$0")/.."
exec uv run --project pipeline python -m pipeline.v2.download "$@"

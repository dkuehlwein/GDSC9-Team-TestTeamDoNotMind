"""Per-zoom visibility check: how many distinct feature_ids appear at each zoom.

Decodes <file>.pmtiles with tippecanoe-decode for zooms 0..N and compares with the
number of input features. A protected-area layer must show (nearly) every feature
at every zoom: missing ones were dropped, not coalesced.

  python check_tiles.py release/tiles/wdpa-mpa.pmtiles --max-zoom 4 [--key feature_id]
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
from collections import defaultdict
from pathlib import Path


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("pmtiles", type=Path)
    ap.add_argument("--max-zoom", type=int, default=4)
    ap.add_argument("--key", default="feature_id")
    a = ap.parse_args()
    tools = Path(__file__).resolve().parents[2] / ".build-cache" / "tools" / "bin" / "tippecanoe-decode"
    dec = str(tools) if tools.exists() else shutil.which("tippecanoe-decode")
    seen: dict[int, set] = defaultdict(set)
    for z in range(a.max_zoom + 1):
        out = subprocess.run([dec, "-Z", str(z), "-z", str(z), str(a.pmtiles)],
                             check=True, capture_output=True, text=True).stdout
        doc = json.loads(out)
        for tile in doc.get("features", []):
            for layer in tile.get("features", []):
                for f in layer.get("features", []):
                    v = f.get("properties", {}).get(a.key)
                    if v is not None:
                        seen[z].add(v)
    for z in sorted(seen):
        print(f"z{z}: {len(seen[z])} distinct {a.key}")
    allz = set().union(*seen.values()) if seen else set()
    print(f"union z0-z{a.max_zoom}: {len(allz)}")


if __name__ == "__main__":
    main()

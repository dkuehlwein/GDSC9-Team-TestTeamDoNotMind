"""Write release/manifest.json, the last step of a release build.

Lists every dataset in datasets.json and the files present, so the server and
clients can see what this release contains.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

# CloudFront distribution <distribution-id> over s3://gdsc-ocean-tiles-<account-id>
# (docs/wiki/decisions/0001-tiles-on-s3.md).
TILES_CDN = "https://di2ufrgjpvm1c.cloudfront.net"


def build(release: Path, release_id: str) -> None:
    ds_file = release / "datasets.json"
    datasets = json.loads(ds_file.read_text()) if ds_file.exists() else []
    if isinstance(datasets, dict):
        datasets = datasets.get("datasets", [])
    files = sorted(str(p.relative_to(release)) for p in release.rglob("*") if p.is_file() and p.name != "manifest.json")
    manifest = {
        "release": release_id,
        "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "datasets": [d.get("dataset_id") for d in datasets],
        "layers": "layers.json",
        # PMTiles are not in the image; scripts/publish_tiles.sh uploads them to this prefix.
        "tiles_base_url": f"{TILES_CDN}/releases/{release_id}/tiles/",
        "files": files,
    }
    (release / "manifest.json").write_text(json.dumps(manifest, indent=2))
    print(f"manifest {release_id}: {len(manifest['datasets'])} datasets, {len(files)} files")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--release", type=Path, default=Path(__file__).resolve().parents[2] / "release")
    ap.add_argument("--release-id", default="2026-11-14.1")
    a = ap.parse_args()
    build(a.release, a.release_id)


if __name__ == "__main__":
    main()

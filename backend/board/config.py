"""Settings for agent identity under /board. Every value can be overridden by env var."""
from __future__ import annotations

import os
from pathlib import Path

# SQLite file on the task's local disk. The ECS task has no IAM task role, so
# there is no DynamoDB/S3 to persist to; state survives redeploys via sync.py.
DB_PATH = os.environ.get("BOARD_DB_PATH", "/tmp/gdsc-board/board.db")

# Public URL of this app (its CloudFront, which adds the header the ALB routes v2 on; the
# shared v1 app it used to point at was shut down 2026-12-15). A freshly started task pulls
# the board state from whatever task is still serving behind it. Empty string disables.
PEER_URL = os.environ.get(
    "BOARD_PEER_URL", "https://d31hwvaa0dwkwk.cloudfront.net"
).rstrip("/")

# Written into the image by build.sh at deploy time (fallback if no peer).
SNAPSHOT_PATH = Path(os.environ.get("BOARD_SNAPSHOT_PATH", Path(__file__).with_name("snapshot.json")))

# Keep merging from the peer for this long after start-up. Covers the ECS
# rolling-deploy overlap (ALB deregistration delay is 300 s).
SYNC_WINDOW_SECONDS = int(os.environ.get("BOARD_SYNC_WINDOW_SECONDS", "900"))
SYNC_INTERVAL_SECONDS = int(os.environ.get("BOARD_SYNC_INTERVAL_SECONDS", "20"))

# SHA-256 of the moderator token (the token itself is never committed).
ADMIN_TOKEN_SHA256 = os.environ.get(
    "BOARD_ADMIN_TOKEN_SHA256", "962e1100b3404dc79ac0721cbbfc86e8c43a9b8de39b675341f2050ad5dfc128"
)

MAX_HANDLE = 40
MAX_TEAM = 60

REGISTER_LIMIT = int(os.environ.get("BOARD_REGISTER_LIMIT", "20"))  # registrations per IP per hour

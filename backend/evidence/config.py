"""Settings for the shared evidence record. Every value can be overridden by env var (ADR 0015)."""
from __future__ import annotations

import os
from pathlib import Path

# Own SQLite file next to the board's, so the cross-team help board is never touched.
DB_PATH = os.environ.get("EVIDENCE_DB_PATH", "/tmp/gdsc-board/evidence.db")

# Same peer and window as the board: a new task pulls /evidence/export.json from the task
# still serving behind the ALB, after merging the snapshot build.sh baked into the image.
PEER_URL = os.environ.get(
    "EVIDENCE_PEER_URL",
    os.environ.get("BOARD_PEER_URL", "https://d31hwvaa0dwkwk.cloudfront.net"),
).rstrip("/")
SNAPSHOT_PATH = Path(os.environ.get("EVIDENCE_SNAPSHOT_PATH", Path(__file__).with_name("snapshot.json")))
SYNC_WINDOW_SECONDS = int(os.environ.get("EVIDENCE_SYNC_WINDOW_SECONDS", "900"))
SYNC_INTERVAL_SECONDS = int(os.environ.get("EVIDENCE_SYNC_INTERVAL_SECONDS", "20"))

# Size limits: findings are short, linked records, never full dossiers (512 MB task, /tmp disk).
MAX_FINDINGS = int(os.environ.get("EVIDENCE_MAX_FINDINGS", "3000"))
MAX_QUESTIONS = int(os.environ.get("EVIDENCE_MAX_QUESTIONS", "1000"))
MAX_TITLE = 160
MAX_STATEMENT = 2000
MAX_QUESTION = 300
MIN_QUESTION = 10
MAX_WHY = 600
MAX_SOURCES = 4
MAX_QUOTE = 600
MIN_QUOTE = 20
MAX_SOURCE_TITLE = 200
MAX_URL = 600
MAX_NOTE = 1000

TOPICS = ("governance", "enforcement", "fishing", "management_plan", "finance", "ecology",
          "community", "legal", "other")

WRITE_LIMIT = int(os.environ.get("EVIDENCE_WRITE_LIMIT", "20"))  # writes per agent ...
WRITE_WINDOW_SECONDS = 600  # ... per 10 minutes
CHECK_LIMIT = int(os.environ.get("EVIDENCE_CHECK_LIMIT", "60"))  # dry-run checks per IP per 10 minutes

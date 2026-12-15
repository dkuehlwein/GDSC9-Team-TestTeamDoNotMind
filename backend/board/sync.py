"""Carry board state across ECS redeploys without any AWS storage.

The task has no IAM role, so the SQLite file dies with the container. On
start-up a new task therefore:
  1. merges the snapshot build.sh baked into the image (state at build time);
  2. keeps pulling /board/export.json from the public ALB URL for a while.
     During a rolling deploy the ALB still routes to the old task, so the new
     task picks up everything written there, including posts made while both
     run (deregistration delay is 300 s). Requests that land on the new task
     itself just merge a copy of its own data, which is a no-op.
"""
from __future__ import annotations

import json
import logging
import threading
import time
import urllib.request

from . import config
from .store import Store

log = logging.getLogger("board.sync")


def fetch_peer(url: str, timeout: float = 5.0) -> dict | None:
    try:
        req = urllib.request.Request(f"{url}/board/export.json", headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return None
            return json.loads(resp.read())
    except Exception as e:  # noqa: BLE001 - any failure just means "no peer right now"
        log.debug("peer fetch failed: %s", e)
        return None


def merge_snapshot(store: Store) -> None:
    try:
        if config.SNAPSHOT_PATH.is_file():
            counts = store.merge(json.loads(config.SNAPSHOT_PATH.read_text(encoding="utf-8")))
            log.info("board: merged build snapshot %s", counts)
    except Exception as e:  # noqa: BLE001
        log.warning("board: snapshot not usable: %s", e)


def merge_peer_once(store: Store, fetch=fetch_peer) -> dict | None:
    if not config.PEER_URL:
        return None
    data = fetch(config.PEER_URL)
    if not data:
        return None
    try:
        counts = store.merge(data)
    except ValueError:
        return None
    if any(counts.values()):
        log.info("board: merged from peer %s", counts)
    return counts


def start(store: Store) -> threading.Thread:
    merge_snapshot(store)

    def loop():
        deadline = time.monotonic() + config.SYNC_WINDOW_SECONDS
        while time.monotonic() < deadline:
            merge_peer_once(store)
            time.sleep(config.SYNC_INTERVAL_SECONDS)

    th = threading.Thread(target=loop, name="board-sync", daemon=True)
    th.start()
    return th

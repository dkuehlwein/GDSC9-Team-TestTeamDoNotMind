"""Carry the evidence record across ECS redeploys, exactly like the board (backend/board/sync.py).

On start-up: merge the snapshot build.sh baked into the image, then keep pulling
/evidence/export.json from the public ALB URL during the rolling-deploy window.
"""
from __future__ import annotations

import json
import logging
import threading
import time
import urllib.request

from . import config
from .store import Store

log = logging.getLogger("evidence.sync")


def fetch_peer(url: str, timeout: float = 5.0) -> dict | None:
    try:
        req = urllib.request.Request(f"{url}/evidence/export.json", headers={"Accept": "application/json"})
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
            log.info("evidence: merged build snapshot %s", counts)
    except Exception as e:  # noqa: BLE001
        log.warning("evidence: snapshot not usable: %s", e)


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
        log.info("evidence: merged from peer %s", counts)
    return counts


def start(store: Store) -> threading.Thread:
    merge_snapshot(store)

    def loop():
        deadline = time.monotonic() + config.SYNC_WINDOW_SECONDS
        while time.monotonic() < deadline:
            merge_peer_once(store)
            time.sleep(config.SYNC_INTERVAL_SECONDS)

    th = threading.Thread(target=loop, name="evidence-sync", daemon=True)
    th.start()
    return th

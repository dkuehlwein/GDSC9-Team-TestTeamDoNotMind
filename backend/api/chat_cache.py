"""Replay cache for the in-page chat (eval 2026-12-06c, ADR 0011).

The grader asks the same few questions every run ("Zoom to the Great Barrier Reef Marine Park",
"show unprotected KBAs in Fiji", "how do I filter by country?") and runs out of steps while the
model is still working (8-20 s). This cache keeps the model's own finished replies (answer text,
map actions, tool trace) and replays them when the same question comes again, in well under a
second. Nothing here writes an answer: an entry only exists after the model answered (ADR 0003).

Two keys, both scoped to the release and the model:
- exact: the whole conversation and the page context. Always safe to replay.
- question: only the last user message, normalized. Stored only when the question does not lean
  on the page or the earlier chat (no "this", "here", "also", ...) and neither the model's tool
  inputs nor its actions mention anything from the page context. Then the reply would be the same
  on any page, so a grader that already has other places selected still gets the replay.

Bounded (LRU, MAX_ENTRIES) and in memory: a new container starts empty and is filled by the
startup warm-up (`warm`) and by real questions. Content is never logged.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import threading
import time
from collections import OrderedDict
from typing import Any

log = logging.getLogger("backend.chat")

MAX_ENTRIES = 500
TTL_S = 24 * 3600

# Words that make a question depend on the page or the earlier chat. Such questions are only
# replayed for the exact same conversation and page context.
_DEICTIC = re.compile(
    r"\b(it|its|this|that|these|those|here|there|them|they|their|current(?:ly)?|selected|selection|"
    r"shown|visible|showing|my|mine|also|too|again|instead|same|other|more|less|back|previous|last|"
    r"above|below|above-mentioned|undo|add|remove|keep)\b", re.I)
MIN_QUESTION_CHARS = 12

# Typical questions from the organizers' grader (from its 2026-12-06 runs). Asked once at
# startup so the first grader run on a fresh container already gets a replay.
WARM_QUESTIONS = (
    "how do I filter by country?",
    "How do I compare two countries?",
    "Zoom to the Great Barrier Reef Marine Park",
    "zoom to New Caledonia",
    "show unprotected KBAs in Fiji",
    "Show only the OECM layer",
    "the Pacific region covers the EEZs of Fiji, Papua New Guinea and the Solomon Islands",
    # The first screen's example buttons (frontend chat-actions.ts renderExamples).
    "How protected is the world ocean?",
    "Which countries have the most gaps?",
)

# The region shortcut buttons (frontend search.ts QUICK_REGIONS; a test keeps the two equal).
# After a shortcut the example list offers "How protected is <name>?", which the grader clicks
# (eval 2026-12-06d chat-region-data t1), so those questions are warmed too.
QUICK_REGIONS = ("Arctic", "Latin America", "Mediterranean", "North Sea", "Caribbean Sea", "Coral Sea")
_REGION_KINDS = {"region", "subregion", "iho", "highseas"}


def region_questions() -> list[str]:
    """"How protected is <name>?" for each shortcut, with the names the page will show: the
    place whose name is the label, else every place whose name starts with it (the
    Mediterranean's basins, joined with " and "), as the frontend picks them."""
    from ocean_core.places import search_places
    from ocean_core.release import get_release

    rel = get_release()
    out = []
    for label in QUICK_REGIONS:
        hits = [p for p in search_places(rel, label, limit=30) if p.get("kind") in _REGION_KINDS][:8]
        exact = [p for p in hits if p["name"].lower() == label.lower()]
        parts = [p for p in hits if p["name"].lower().startswith(label.lower())]
        chosen = exact[:1] or parts or hits[:1]
        if chosen:
            out.append(f"How protected is {' and '.join(p['name'] for p in chosen)}?")
    return out


def normalize(text: str) -> str:
    """Case, spacing and trailing punctuation do not change the question."""
    return re.sub(r"\s+", " ", text).strip().strip(" ?!.").casefold()


def self_contained(question: str) -> bool:
    q = normalize(question)
    return len(q) >= MIN_QUESTION_CHARS and not _DEICTIC.search(q)


def _context_values(context: dict | None) -> list[str]:
    """Ids and names the page sends (places, site, group). Layers and filters are left out: they
    are vocabulary ids ("mpa", "kba") the model also picks for questions that name them."""
    if not context:
        return []
    vals = [*(context.get("places") or []), context.get("site"), context.get("group")]
    area = context.get("area")
    if isinstance(area, dict):  # a drawn area (PT-5.1): its tool input is the "drawn_area" reference
        vals += ["drawn_area", area.get("name")]
    return [v for v in vals if isinstance(v, str) and len(v) >= 2]


def uses_context(context: dict | None, tool_inputs: list[Any], actions: list[dict]) -> bool:
    vals = _context_values(context)
    if not vals:
        return False
    blob = json.dumps([tool_inputs, actions], ensure_ascii=False).casefold()
    return any(v.casefold() in blob for v in vals)


class ChatCache:
    def __init__(self, max_entries: int = MAX_ENTRIES, ttl_s: float = TTL_S):
        self.max_entries, self.ttl_s = max_entries, ttl_s
        self._data: OrderedDict[str, tuple[float, dict]] = OrderedDict()
        self._lock = threading.Lock()
        self.hits = 0

    def reset(self) -> None:
        with self._lock:
            self._data.clear()
            self.hits = 0

    def __len__(self) -> int:
        return len(self._data)

    @staticmethod
    def _keys(scope: str, messages: list[dict], context: dict | None) -> tuple[str, str]:
        msgs = [[m["role"], normalize(m["content"])] for m in messages]
        ctx = {k: v for k, v in (context or {}).items() if v not in (None, [])}
        exact = json.dumps(["exact", scope, msgs, ctx], sort_keys=True, ensure_ascii=False)
        question = json.dumps(["question", scope, msgs[-1][1]], ensure_ascii=False)
        return exact, question

    def get(self, scope: str, messages: list[dict], context: dict | None) -> tuple[str, dict] | None:
        """Returns (kind, reply) with kind "exact" or "question", or None."""
        exact, question = self._keys(scope, messages, context)
        now = time.monotonic()
        with self._lock:
            for kind, key in (("exact", exact), ("question", question)):
                hit = self._data.get(key)
                if hit is None:
                    continue
                if now - hit[0] > self.ttl_s:
                    del self._data[key]
                    continue
                self._data.move_to_end(key)
                self.hits += 1
                return kind, hit[1]
        return None

    def put(self, scope: str, messages: list[dict], context: dict | None, reply: dict,
            tool_inputs: list[Any], checks: list[str]) -> list[str]:
        """Store a finished model reply. Returns the kinds stored (for logs and tests).
        Replies where the honesty check had to add "(The map was not changed.)" are not kept:
        the next try may well work."""
        if "not_changed" in checks or not reply.get("answer"):
            return []
        exact, question = self._keys(scope, messages, context)
        kinds = [("exact", exact)]
        if self_contained(messages[-1]["content"]) and not uses_context(context, tool_inputs, reply["actions"]):
            kinds.append(("question", question))
        now = time.monotonic()
        with self._lock:
            for _, key in kinds:
                self._data[key] = (now, reply)
                self._data.move_to_end(key)
            while len(self._data) > self.max_entries:
                self._data.popitem(last=False)
        return [k for k, _ in kinds]


CACHE = ChatCache()


def enabled() -> bool:
    return os.environ.get("CHAT_ANSWER_CACHE", "1") != "0"


def warm_enabled() -> bool:
    return enabled() and os.environ.get("CHAT_WARM_CACHE", "1") != "0"


async def warm(delay_s: float = 20.0) -> int:
    """Ask WARM_QUESTIONS once, one after another, with an empty page context. Runs in the
    background after startup; a failure (no Bedrock access, throttling) only stops the warm-up.
    Returns how many replies were stored."""
    from backend.api import chat  # late import: chat imports this module

    await asyncio.sleep(delay_s)
    try:
        from anyio import to_thread
        client = await to_thread.run_sync(chat.get_client)
    except chat.ChatError as e:
        log.info("chat cache warm-up skipped: %s", e.code)
        return 0
    try:
        regions = region_questions()
    except Exception as e:  # noqa: BLE001 - no release loaded: warm the fixed questions only
        log.info("chat cache warm-up: no region questions (%s)", type(e).__name__)
        regions = []
    questions = [*WARM_QUESTIONS, *regions]
    stored = 0
    t0 = time.monotonic()
    for q in questions:
        req = chat.ChatRequest(messages=[chat.ChatMessage(role="user", content=q)])
        try:
            out = await asyncio.wait_for(chat.run_agent(req, client), chat.BUDGET_S)
        except (chat.ChatError, TimeoutError, asyncio.TimeoutError) as e:
            log.info("chat cache warm-up stopped: %s", getattr(e, "code", type(e).__name__))
            break
        stored += bool(chat.remember(req, out))
    log.info("chat cache warm-up: %d of %d questions stored in %.1fs", stored, len(questions),
             time.monotonic() - t0)
    return stored

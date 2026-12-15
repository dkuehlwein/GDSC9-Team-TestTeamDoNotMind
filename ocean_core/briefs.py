"""Research briefs: short, human-reviewed case studies for shortlisted places (v2, "Act 3").

A brief is a static JSON file in `ocean_core/research_briefs/` written offline by an agent that
called our own MCP tools (`/mcp`) and read primary sources. Two kinds of claims, two checks:

- numbers: each one records the MCP tool, its arguments, a path into the tool's answer and the
  value the agent read. `verify_numbers()` re-runs the same ocean_core function and compares,
  so a brief can never quote a figure the release does not give (tests run it on every change).
- findings: each policy, finance or enforcement claim carries a verbatim quote and the source it
  came from. Quotes are checked offline against the live page by
  `scripts/check_brief_sources.py` (network; never inside the app server).

The server only serves the files; it never fetches a URL and never writes.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from .errors import NotFound
from .release import Release

BRIEFS_DIR = Path(__file__).resolve().parent / "research_briefs"
REVIEW_STATUSES = ("human_review_required", "reviewed")
NUMBER_TOOLS = ("get_indicators", "get_site", "get_gaps", "get_place_context")
_ID = re.compile(r"^[a-z0-9][a-z0-9-]{1,60}$")


@lru_cache(maxsize=1)
def _load_all() -> dict[str, dict]:
    out: dict[str, dict] = {}
    for p in sorted(BRIEFS_DIR.glob("*.json")):
        b = json.loads(p.read_text(encoding="utf-8"))
        out[b["id"]] = b
    return out


def reset_briefs() -> None:
    _load_all.cache_clear()


def _summary_row(b: dict, current_release: str | None) -> dict:
    return {
        "id": b["id"], "title": b["title"], "question": b["question"], "case_type": b["case_type"],
        "place_ids": b["place"]["place_ids"], "site_ids": b["place"].get("site_ids", []),
        "map": b["place"].get("map", {}), "summary": b["summary"], "researched_on": b["researched_on"],
        "checked_release": b["checked_release"], "review": b["review"],
        "stale": bool(current_release) and current_release != b["checked_release"],
        "number_count": len(b["numbers"]), "source_count": len(b["sources"]),
    }


def list_briefs(current_release: str | None = None) -> dict:
    briefs = [_summary_row(b, current_release) for b in _load_all().values()]
    return {"release": current_release, "briefs": briefs, "total": len(briefs)}


def get_brief(brief_id: str, current_release: str | None = None) -> dict:
    b = _load_all().get(brief_id)
    if b is None:
        raise NotFound(f"No research brief {brief_id!r}",
                       hint="GET /api/v2/briefs lists them: " + ", ".join(sorted(_load_all())))
    out = dict(b)
    out["release"] = current_release
    out["stale"] = bool(current_release) and current_release != b["checked_release"]
    return out


# -- number checks ------------------------------------------------------------------------------
def run_tool(rel: Release, tool: str, args: dict) -> dict:
    """The ocean_core function behind an MCP tool, called with the tool's own argument names."""
    if tool == "get_indicators":
        from .indicators import compute_indicators
        return compute_indicators(rel, args["place_ids"], args.get("layers"), args.get("include_territories", True))
    if tool == "get_site":
        from .gaps import get_site
        return get_site(rel, args["dataset"], args["site_id"])
    if tool == "get_gaps":
        from .gaps import get_gaps
        return get_gaps(rel, args["place_ids"], args.get("dataset"), args.get("include_territories", True),
                        args.get("only_gaps", False), args.get("limit", 50), args.get("offset", 0),
                        args.get("max_share"), args.get("level"), args.get("well_min_share"))
    if tool == "get_place_context":
        from .v2 import V2Release, place_context
        # The v2 tables that belong to this release (release/v2), not the server's, so a check
        # against a given release reads that release's context tables too.
        v2 = V2Release(Path(rel.root) / "v2") if getattr(rel, "root", None) else None
        return place_context(args["place_id"], args.get("include_territories", True), rel=rel, v2=v2)
    raise ValueError(f"tool {tool!r} is not checkable; use one of {NUMBER_TOOLS}")


_SEG = re.compile(r"([^.\[\]]+)|\[([^=\]]+)=([^\]]+)\]")


def extract(doc: Any, path: str) -> Any:
    """`indicators[indicator=pct_protected].value`, `cards.governance.metrics[metric_id=wgi.rl].value`,
    `level_counts.well_protected`: dotted keys plus [key=value] list selectors."""
    cur = doc
    for key, sel_k, sel_v in _SEG.findall(path):
        if key:
            cur = cur[int(key)] if isinstance(cur, list) else cur[key]
        else:
            hits = [x for x in cur if str(x.get(sel_k)) == sel_v]
            if len(hits) != 1:
                raise KeyError(f"{path}: [{sel_k}={sel_v}] matched {len(hits)} items")
            cur = hits[0]
    return cur


def _close(expected, actual, tol: float) -> bool:
    if isinstance(expected, (int, float)) and isinstance(actual, (int, float)) \
            and not isinstance(expected, bool) and not isinstance(actual, bool):
        return abs(float(expected) - float(actual)) <= tol
    return expected == actual


def verify_numbers(brief: dict, rel: Release) -> list[dict]:
    """Re-run every number of a brief; one row per number with ok/expected/actual."""
    cache: dict[str, dict] = {}
    rows = []
    for n in brief["numbers"]:
        key = n["tool"] + json.dumps(n["args"], sort_keys=True)
        try:
            if key not in cache:
                cache[key] = run_tool(rel, n["tool"], n["args"])
            actual = extract(cache[key], n["path"])
            ok = _close(n["value"], actual, n.get("tolerance", 0))
        except Exception as e:  # noqa: BLE001 - reported as a failed check, never raised
            actual, ok = f"error: {e}", False
        rows.append({"id": n["id"], "ok": ok, "expected": n["value"], "actual": actual})
    return rows


# -- shape checks (used by tests and by scripts/check_brief_sources.py) --------------------------
def shape_errors(b: dict) -> list[str]:
    errs = []
    for k in ("id", "title", "question", "case_type", "place", "summary", "researched_on", "checked_release",
              "review", "numbers", "findings", "sources", "open_questions", "method"):
        if k not in b:
            errs.append(f"missing {k}")
    if errs:
        return errs
    if not _ID.match(b["id"]):
        errs.append(f"bad id {b['id']!r}")
    if b["review"].get("status") not in REVIEW_STATUSES:
        errs.append(f"review.status must be one of {REVIEW_STATUSES}")
    if b["review"]["status"] == "reviewed" and not (b["review"].get("reviewed_by") and b["review"].get("reviewed_on")):
        errs.append("a reviewed brief names reviewed_by and reviewed_on")
    sources = {s["id"]: s for s in b["sources"]}
    for s in b["sources"]:
        if not str(s.get("url", "")).startswith("https://"):
            errs.append(f"source {s['id']}: url must be https")
        for k in ("title", "publisher", "date", "accessed"):
            if not s.get(k):
                errs.append(f"source {s['id']}: missing {k}")
    used = set()
    for f in b["findings"]:
        if not f.get("evidence"):
            errs.append(f"finding {f.get('id')}: no evidence")
        for ev in f.get("evidence", []):
            if ev.get("source") not in sources:
                errs.append(f"finding {f.get('id')}: unknown source {ev.get('source')!r}")
            if not ev.get("quote") or len(ev["quote"]) > 300:
                errs.append(f"finding {f.get('id')}: quote missing or over 300 characters")
            used.add(ev.get("source"))
    for sid in sources:
        if sid not in used:
            errs.append(f"source {sid} is not cited by any finding")
    ids = [n["id"] for n in b["numbers"]]
    if len(ids) != len(set(ids)):
        errs.append("duplicate number ids")
    for n in b["numbers"]:
        if n.get("tool") not in NUMBER_TOOLS:
            errs.append(f"number {n.get('id')}: tool must be one of {NUMBER_TOOLS}")
        for k in ("label", "args", "path", "value", "unit"):
            if k not in n:
                errs.append(f"number {n.get('id')}: missing {k}")
    for ref in re.findall(r"\{num:([a-z0-9_]+)\}", json.dumps(b["findings"]) + b["summary"]):
        if ref not in ids:
            errs.append(f"text cites unknown number {ref!r}")
    return errs

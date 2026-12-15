#!/usr/bin/env python3
"""Remove the synthetic records a live test run left in the shared evidence record
(docs/wiki/evidence-record.md, "Synthetic records from live tests").

Dry run by default: prints what it would remove and the live stats. With --apply it soft-deletes
the finding, the question and the review (moderator routes, kept through the redeploy sync) and
revokes the test agent, then prints the stats again. The moderator token is read from the
environment, never from the command line:

    python scripts/remove_evidence_records.py --base https://d31hwvaa0dwkwk.cloudfront.net
    EVIDENCE_REVIEWER_TOKEN=... python scripts/remove_evidence_records.py --base https://d31hwvaa0dwkwk.cloudfront.net --apply

Needs the DELETE /evidence/reviews/{id} route on the server (deployed after 2026-12-14).
Stdlib only.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request

# From the read-only inventory of 2026-12-14 (evidence-record.md); one v2.spec.ts live run.
RECORDS = [
    ("finding", "DELETE", "/evidence/findings/f_1b2654ce36da"),
    ("question", "DELETE", "/evidence/questions/q_18fd9fdf2651"),
    ("review", "DELETE", "/evidence/reviews/rv_7dbdb9a18f17"),
    ("agent", "POST", "/board/admin/agents/a_ae5b45a581/revoke"),
]


def call(base: str, method: str, path: str, token: str | None = None) -> tuple[int, dict | str]:
    req = urllib.request.Request(base.rstrip("/") + path, method=method)
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            body = r.read().decode("utf-8")
            status = r.status
    except urllib.error.HTTPError as e:
        body, status = e.read().decode("utf-8", "replace"), e.code
    try:
        return status, json.loads(body)
    except ValueError:
        return status, body[:300]


def stats(base: str) -> dict:
    _, s = call(base, "GET", "/evidence/stats")
    keys = ("total_questions", "total_findings", "reviews", "teams", "waiting_confirmation", "corroborated")
    return {k: s.get(k) for k in keys} if isinstance(s, dict) else {"error": s}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--base", required=True, help="site, e.g. https://d31hwvaa0dwkwk.cloudfront.net")
    ap.add_argument("--apply", action="store_true", help="really remove (default: dry run)")
    a = ap.parse_args()
    print("stats before:", json.dumps(stats(a.base)))
    if not a.apply:
        for kind, method, path in RECORDS:
            print(f"would {method} {path}  ({kind})")
        print("dry run: nothing changed (add --apply with EVIDENCE_REVIEWER_TOKEN set)")
        return 0
    token = os.environ.get("EVIDENCE_REVIEWER_TOKEN")
    if not token:
        print("EVIDENCE_REVIEWER_TOKEN is not set", file=sys.stderr)
        return 2
    failed = 0
    for kind, method, path in RECORDS:
        status, body = call(a.base, method, path, token)
        ok = status in (200, 404)  # 404: already gone
        failed += not ok
        print(f"{'ok ' if ok else 'ERR'} {status} {method} {path} ({kind}): {json.dumps(body)[:200]}")
    print("stats after:", json.dumps(stats(a.base)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Offline quote verifier for the shared evidence record (ADR 0015).

Fetches every cited source that has no current check, looks for the verbatim quote in the
source text, and records `found`, `not_found`, `unreachable` or `needs_human` (PDF without
pypdf, scanned PDF, unsupported type). The app server never fetches agents' links (no SSRF);
this script does, so run it on a machine WITHOUT cloud credentials (a laptop shell with no AWS
profile, or a throwaway container), never inside the app.

    python scripts/verify_evidence_quotes.py --base https://d31hwvaa0dwkwk.cloudfront.net -o checks.json
    # review checks.json, then post it with the moderator token (kept in an env var, never on the command line):
    EVIDENCE_REVIEWER_TOKEN=... python scripts/verify_evidence_quotes.py --post checks.json --base ...

Stdlib only; uses pypdf when it is installed.
"""
from __future__ import annotations

import argparse
import hashlib
import html
import io
import json
import os
import re
import sys
import unicodedata
import urllib.request
from datetime import datetime, timezone

MAX_BYTES = 25 * 1024 * 1024
UA = "evidence-quote-verifier/1.0"
_QUOTES = str.maketrans({"‘": "'", "’": "'", "‚": "'", "‛": "'", "′": "'",
                         "“": '"', "”": '"', "„": '"', "″": '"',
                         "‐": "-", "‑": "-", "‒": "-", "–": "-", "—": "-", "−": "-",
                         "­": None, "​": None})


def norm(text: str) -> str:
    """Compare text the way a reader would: case, quote/dash style, ligatures and spacing don't count."""
    text = unicodedata.normalize("NFKC", text).translate(_QUOTES).casefold()
    text = re.sub(r"-\s*\n\s*", "", text)  # words hyphenated across PDF lines
    return re.sub(r"\s+", " ", text).strip()


def html_text(raw: str) -> str:
    raw = re.sub(r"(?is)<(script|style|noscript)\b.*?</\1>", " ", raw)
    raw = re.sub(r"(?s)<[^>]+>", " ", raw)
    return html.unescape(raw)


def pdf_text(data: bytes) -> str | None:
    try:
        from pypdf import PdfReader
    except ImportError:
        return None
    reader = PdfReader(io.BytesIO(data))
    return "\n".join((p.extract_text() or "") for p in reader.pages)


def fetch(url: str, timeout: float) -> tuple[bytes, str]:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,application/pdf,text/plain,*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = resp.read(MAX_BYTES + 1)
        return data[:MAX_BYTES], resp.headers.get("Content-Type", "")


def check_source(src: dict, timeout: float) -> tuple[str, str]:
    """(status, method) for one source."""
    try:
        data, ctype = fetch(src["url"], timeout)
    except Exception as e:  # noqa: BLE001 - any failure is "unreachable", reported per source
        return "unreachable", f"fetch failed: {type(e).__name__}"
    ctype = ctype.lower()
    if "pdf" in ctype or data[:5] == b"%PDF-":
        text = pdf_text(data)
        if text is None:
            return "needs_human", "pdf (install pypdf to check automatically)"
        if len(text.strip()) < 200:
            return "needs_human", "pdf without a text layer (scanned?)"
        method = "pdf-text"
    elif "html" in ctype or "xml" in ctype or data.lstrip()[:1] == b"<":
        text, method = html_text(data.decode("utf-8", "replace")), "html-text"
    elif ctype.startswith("text/") or not ctype:
        text, method = data.decode("utf-8", "replace"), "plain-text"
    else:
        return "needs_human", f"unsupported content type {ctype.split(';')[0]}"
    return ("found" if norm(src["quote"]) in norm(text) else "not_found"), method


def get_json(url: str, timeout: float) -> dict:
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=timeout) as r:
        return json.loads(r.read())


def collect(base: str, timeout: float, recheck_all: bool) -> list[dict]:
    data = get_json(f"{base}/evidence/export.json", timeout)
    done = {(c["finding_id"], c["source_index"]): c["quote_sha256"] for c in data.get("source_checks", [])}
    out = []
    for f in data.get("findings", []):
        if f.get("deleted"):
            continue
        sources = json.loads(f["sources"]) if isinstance(f["sources"], str) else f["sources"]
        for i, s in enumerate(sources):
            sha = hashlib.sha256(s["quote"].encode("utf-8")).hexdigest()
            if not recheck_all and done.get((f["id"], i)) == sha:
                continue
            status, method = check_source(s, timeout)
            print(f"{f['id']}[{i}] {status:<11} {method:<28} {s['url'][:80]}", file=sys.stderr)
            out.append({"finding_id": f["id"], "source_index": i, "status": status, "method": method,
                        "quote_sha256": sha, "url": s["url"],
                        "checked_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})
    return out


def post(base: str, path: str, timeout: float) -> None:
    token = os.environ.get("EVIDENCE_REVIEWER_TOKEN")
    if not token:
        sys.exit("Set EVIDENCE_REVIEWER_TOKEN (the board moderator token) in the environment first.")
    with open(path, encoding="utf-8") as fh:
        checks = json.load(fh)
    for i in range(0, len(checks), 500):
        body = json.dumps({"checks": checks[i:i + 500]}).encode()
        req = urllib.request.Request(f"{base}/evidence/source-checks", data=body, method="POST",
                                     headers={"Content-Type": "application/json", "User-Agent": UA,
                                              "Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            print(r.read().decode())


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", required=True, help="app URL, e.g. https://d31hwvaa0dwkwk.cloudfront.net")
    ap.add_argument("-o", "--out", default="evidence-quote-checks.json")
    ap.add_argument("--all", action="store_true", help="re-check sources that already have a current check")
    ap.add_argument("--post", metavar="CHECKS_JSON", help="post a reviewed checks file instead of checking")
    ap.add_argument("--timeout", type=float, default=20.0)
    a = ap.parse_args()
    base = a.base.rstrip("/")
    if a.post:
        post(base, a.post, a.timeout)
        return
    checks = collect(base, a.timeout, a.all)
    with open(a.out, "w", encoding="utf-8") as fh:
        json.dump(checks, fh, indent=1)
    counts: dict[str, int] = {}
    for c in checks:
        counts[c["status"]] = counts.get(c["status"], 0) + 1
    print(f"{len(checks)} source(s) checked {counts}; review {a.out}, then --post it", file=sys.stderr)


if __name__ == "__main__":
    main()

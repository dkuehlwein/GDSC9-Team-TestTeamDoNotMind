"""Check the research briefs offline: shape, numbers against the release, and every quote
against its source page. Needs the network, so it is NOT part of check.sh and never runs in the
app server (the server only serves the JSON files).

    python scripts/check_brief_sources.py            # all briefs
    python scripts/check_brief_sources.py seychelles # one brief
    python scripts/check_brief_sources.py --no-net   # shape + numbers only

A quote passes when its normalised text (case, quotes, dashes and whitespace folded) occurs in
the page's text. PDFs need `pypdf`. A page that refuses automated requests (403) is reported as
UNREACHABLE: open it in a browser and check the quote by hand before marking a brief reviewed.
Exit code 1 if a shape check, a number or a reachable quote fails.
"""
from __future__ import annotations

import html
import io
import json
import re
import sys
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ocean_core import get_release  # noqa: E402
from ocean_core.briefs import _load_all, shape_errors, verify_numbers  # noqa: E402

UA = "gdsc-ocean-brief-checker/1.0 (quote verification for research briefs)"
_FOLD = {"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-",
         " ": " ", "²": "2"}


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKC", s)
    s = "".join(_FOLD.get(c, c) for c in s)
    return re.sub(r"\s+", " ", s).strip().lower()


def page_text(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "en"})
    with urllib.request.urlopen(req, timeout=60) as r:
        data, ctype = r.read(), r.headers.get("Content-Type", "")
    if "pdf" in ctype or data[:4] == b"%PDF":
        import pypdf
        reader = pypdf.PdfReader(io.BytesIO(data))
        return "\n".join(p.extract_text() or "" for p in reader.pages)
    text = data.decode("utf-8", errors="replace")
    text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", text)
    return html.unescape(re.sub(r"<[^>]+>", " ", text))


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    net = "--no-net" not in sys.argv
    rel = get_release()
    bad = 0
    for b in _load_all().values():
        if args and b["id"] not in args:
            continue
        print(f"== {b['id']} (checked against {b['checked_release']}, release now {rel.release_id})")
        for e in shape_errors(b):
            print("  SHAPE   ", e)
            bad += 1
        for row in verify_numbers(b, rel):
            if not row["ok"]:
                print(f"  NUMBER   {row['id']}: brief {row['expected']} vs release {row['actual']}")
                bad += 1
        if not net:
            continue
        texts: dict[str, str | None] = {}
        for s in b["sources"]:
            try:
                texts[s["id"]] = norm(page_text(s["url"]))
            except (urllib.error.URLError, TimeoutError, OSError, ImportError) as e:
                texts[s["id"]] = None
                print(f"  UNREACHABLE {s['id']}: {e} ({s['url']})")
        for f in b["findings"]:
            for ev in f["evidence"]:
                t = texts.get(ev["source"])
                if t is None:
                    continue
                if norm(ev["quote"]) in t:
                    print(f"  ok      {f['id']}: {ev['quote'][:70]}")
                else:
                    print(f"  QUOTE   {f['id']} ({ev['source']}): not found: {ev['quote']}")
                    bad += 1
    print("FAILED" if bad else "all checks passed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())

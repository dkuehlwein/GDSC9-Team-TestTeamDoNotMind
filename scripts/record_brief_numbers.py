"""Fill in the numbers of the research briefs by calling a running MCP server (the agent step).

    python scripts/record_brief_numbers.py http://127.0.0.1:8000/mcp/ [brief_id ...]
    python scripts/record_brief_numbers.py --cases local [case_id ...]

`--cases` does the same for the /play game's cases (ocean_core/play_cases/, same number format).
The URL `local` calls the ocean_core functions directly on the committed release (no server).

For every entry in `numbers` it calls the tool with its args over MCP (JSON-RPC tools/call),
reads `path` from the answer and writes `value` back (shares rounded to 6 decimals, other
floats to 6 significant digits), plus `checked_release`. The tests then re-run the same ocean_core functions
(ocean_core.briefs.verify_numbers), so a figure in a brief always matches the release.
Run it after a new release, then re-read each brief's text: the prose must still be true.
"""
from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ocean_core.briefs import BRIEFS_DIR, extract, run_tool  # noqa: E402
from ocean_core.cases import CASES_DIR  # noqa: E402


def call_local(tool: str, args: dict) -> dict:
    from ocean_core.release import Release, release_dir
    return run_tool(Release(release_dir()), tool, args)


def call(url: str, tool: str, args: dict) -> dict:
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                       "params": {"name": tool, "arguments": args}}).encode()
    req = urllib.request.Request(url, body, {"Content-Type": "application/json",
                                             "Accept": "application/json, text/event-stream"})
    res = json.loads(urllib.request.urlopen(req, timeout=300).read())["result"]
    if res.get("isError"):
        raise SystemExit(f"{tool} {args}: {res['content'][0]['text']}")
    return res.get("structuredContent") or json.loads(res["content"][0]["text"])


def _round(v, unit: str):
    if isinstance(v, float):
        return round(v, 6) if unit == "share" else float(f"{v:.6g}")
    return v


def _tolerance(v, unit: str) -> float:
    if unit == "share":
        return 1e-6
    return max(abs(v) * 1e-5, 1e-9) if isinstance(v, float) else 0


def main() -> None:
    argv = sys.argv[1:]
    folder = BRIEFS_DIR
    if argv and argv[0] == "--cases":
        folder, argv = CASES_DIR, argv[1:]
    url, only = argv[0], set(argv[1:])
    for p in sorted(folder.glob("*.json")):
        b = json.loads(p.read_text(encoding="utf-8"))
        if only and b["id"] not in only:
            continue
        cache: dict[str, dict] = {}
        releases = set()
        for n in b["numbers"]:
            key = n["tool"] + json.dumps(n["args"], sort_keys=True)
            if key not in cache:
                cache[key] = call_local(n["tool"], n["args"]) if url == "local" else call(url, n["tool"], n["args"])
            ans = cache[key]
            releases.add(ans.get("release"))
            n["value"] = _round(extract(ans, n["path"]), n["unit"])
            n["tolerance"] = _tolerance(n["value"], n["unit"])
            print(f"{b['id']:16} {n['id']:28} {n['value']}")
        releases.discard(None)
        if len(releases) != 1:
            raise SystemExit(f"{b['id']}: answers came from releases {releases}")
        b["checked_release"] = releases.pop()
        p.write_text(json.dumps(b, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()

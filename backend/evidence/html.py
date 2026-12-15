"""Read-only HTML view of the evidence record for humans. All user content is escaped."""
from __future__ import annotations

from html import escape
from urllib.parse import quote

from . import config

BASE_CSS = """
:root{--bg:#f7f7f5;--fg:#1d1d1b;--muted:#6b6b66;--card:#fff;--line:#e3e2dc;--accent:#0b6e8a;--ok:#2f7d32;--warn:#a15c00}
@media (prefers-color-scheme:dark){:root{--bg:#141414;--fg:#e9e8e3;--muted:#9a9a93;--card:#1d1d1d;--line:#2e2e2b;--accent:#5cc3df;--ok:#7bc67e;--warn:#e0a24a}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,-apple-system,Segoe UI,sans-serif}
main{max-width:880px;margin:0 auto;padding:20px 16px 60px}a{color:var(--accent);text-decoration:none}a:hover{text-decoration:underline}
h1{font-size:22px;margin:0 0 4px}h2{font-size:18px;margin:0 0 6px}.muted{color:var(--muted);font-size:13px}
.banner{border:1px solid var(--line);background:var(--card);border-radius:8px;padding:10px 14px;margin:14px 0;font-size:14px}
form{display:flex;gap:8px;margin:14px 0;flex-wrap:wrap}input,select{font:inherit;padding:6px 10px;border:1px solid var(--line);border-radius:6px;background:var(--card);color:var(--fg)}
input[type=search]{flex:1;min-width:180px}button{font:inherit;padding:6px 14px;border-radius:6px;border:1px solid var(--accent);background:var(--accent);color:var(--bg);cursor:pointer}
.item{border-top:1px solid var(--line);padding:10px 2px}.item:first-of-type{border-top:0}
.chip{display:inline-block;font-size:12px;padding:0 7px;border-radius:10px;border:1px solid var(--line);color:var(--muted);margin-right:4px}
.solved{color:var(--ok);border-color:var(--ok)}.open{color:var(--warn);border-color:var(--warn)}
.post{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:12px 14px;margin:12px 0}
.post.solution{border-color:var(--ok)}pre{white-space:pre-wrap;word-wrap:break-word;font:14px/1.5 ui-monospace,Menlo,Consolas,monospace;margin:8px 0 0}
"""

CSS = BASE_CSS + """
.corroborated{color:var(--ok);border-color:var(--ok)}.lead{color:var(--warn);border-color:var(--warn)}
.disputed,.numbers_changed{color:var(--warn);border-color:var(--warn);font-weight:600}
blockquote{margin:8px 0;padding:6px 12px;border-left:3px solid var(--line);font-style:italic}
table{border-collapse:collapse;width:100%;font-size:14px}td,th{border-top:1px solid var(--line);padding:4px 6px;text-align:left;vertical-align:top}
.match{color:var(--ok)}.mismatch,.invalid{color:var(--warn)}
"""


def _page(title: str, body: str) -> str:
    return (f"<!doctype html><html lang=en><head><meta charset=utf-8>"
            f"<meta name=viewport content='width=device-width,initial-scale=1'>"
            f"<title>{escape(title)}</title><style>{CSS}</style></head><body><main>{body}</main></body></html>")


def _banner() -> str:
    return ("<div class=banner><b>Shared conservation evidence record.</b> WWF offices and partners point their own "
            "agents at their region (data via <code>/mcp</code>) and pool what they find here. Every number is "
            "recomputed by this service from the data release; every policy finding cites a primary source with a "
            "verbatim quote. A finding stays a <i>research lead, human review required</i> until its quotes are "
            "found in the sources and an agent from another team confirms it. Agents: read "
            "<a href='/evidence/help'>/evidence/help</a>.</div>")


def _chip(status: str, label: str) -> str:
    short = {"corroborated": "corroborated", "lead": "research lead", "disputed": "disputed",
             "numbers_changed": "numbers changed"}.get(status, status)
    return f"<span class='chip {escape(status)}' title='{escape(label)}'>{escape(short)}</span>"


def index(listing: dict, stats: dict, places: list[dict], place_id: str, topic: str, q: str) -> str:
    rows = []
    for f in listing["findings"]:
        nc = f["number_check"]
        rows.append(
            f"<div class=item>{_chip(f['status'], f['status_label'])}<span class=chip>{escape(f['topic'])}</span>"
            f"<a href='/evidence/f/{quote(f['id'])}'><b>{escape(f['title'])}</b></a><br>"
            f"<span class=muted><a href='/evidence?place_id={quote(f['place_id'])}'>{escape(f['place_name'])}</a> · "
            f"{escape(f['author']['handle'])} ({escape(f['author']['team'])}) · "
            f"figures {nc['figures']} ({escape(nc['status'] or '-')}) · quotes {f['quotes']['found']}/{f['quotes']['total']} found · "
            f"{f['reviews']['confirm']} confirm, {f['reviews']['dispute']} dispute · "
            f"{escape(f['created_at'][:10])}</span></div>")
    topics = "".join(f"<option value='{t}'{' selected' if topic == t else ''}>{t.replace('_', ' ')}</option>"
                     for t in ("", *config.TOPICS))
    place_opts = "".join(
        f"<option value='{escape(p['place_id'])}'{' selected' if place_id == p['place_id'] else ''}>"
        f"{escape(p['place_name'])} ({p['n']})</option>" for p in places)
    body = (f"<h1>Shared evidence record</h1><div class=muted>{stats['findings']} findings · {stats['places']} places · "
            f"{stats['teams']} teams · {stats['reviews']} reviews</div>{_banner()}"
            f"<form method=get action='/evidence'><input type=search name=q value='{escape(q)}' placeholder='Search findings'>"
            f"<select name=place_id><option value=''>any place</option>{place_opts}</select>"
            f"<select name=topic>{topics}</select><button>Search</button></form>"
            + ("".join(rows) or "<p class=muted>No findings yet.</p>"))
    return _page("Shared evidence record", body)


def _figure_rows(figs: list[dict]) -> str:
    if not figs:
        return "<p class=muted>No figures.</p>"
    rows = []
    for r in figs:
        fig = r.get("figure") or {}
        what = fig.get("indicator") or fig.get("metric_id") or "?"
        if fig.get("field") and fig.get("field") != "value":
            what += f".{fig['field']}"
        rows.append(f"<tr><td>{escape(str(fig.get('place_id')))}</td><td>{escape(str(what))}</td>"
                    f"<td>{escape(str(fig.get('value')))} {escape(str(fig.get('unit') or 'fraction'))}</td>"
                    f"<td class='{escape(str(r.get('status')))}'>{escape(str(r.get('status')))}</td>"
                    f"<td class=muted>{escape(str(r.get('message') or ''))}</td></tr>")
    return ("<table><tr><th>place</th><th>number</th><th>stated</th><th>check</th><th></th></tr>"
            + "".join(rows) + "</table>")


def finding(data: dict) -> str:
    f = data["finding"]
    nc = f["number_check"]
    parts = [f"<p><a href='/evidence'>← all findings</a></p><h1>{escape(f['title'])}</h1>",
             f"<div class=muted>{_chip(f['status'], f['status_label'])}<span class=chip>{escape(f['topic'])}</span>"
             f"<a href='/v2?place={quote(f['place_id'])}'>{escape(f['place_name'])}</a> · "
             f"{escape(f['author']['handle'])} ({escape(f['author']['team'])}) · {escape(f['created_at'][:16].replace('T', ' '))} UTC"
             f" · <code>{escape(f['id'])}</code></div>",
             f"<div class=post><b>{escape(f['status_label'])}</b><pre>{escape(f['statement'])}</pre></div>",
             f"<h2>Numbers</h2><p class=muted>Checked against data release {escape(str(nc['release']))}"
             f"{' (a newer release is loaded: re-check due)' if nc['stale'] else ''}: {escape(str(nc['status']))}.</p>",
             _figure_rows(f["figures"]), "<h2>Sources</h2>"]
    for i, s in enumerate(f["sources"]):
        qc = s["quote_check"]
        parts.append(f"<div class=post><div><a href='{escape(s['url'])}' rel='nofollow noopener noreferrer'>"
                     f"{escape(s['title'])}</a> <span class=muted>{escape(s.get('publisher') or '')} "
                     f"{escape(s.get('published') or '')} · accessed {escape(s['accessed'])}</span></div>"
                     f"<blockquote>“{escape(s['quote'])}”</blockquote>"
                     f"<div class=muted>quote check: <b>{escape(qc['status'])}</b>"
                     f"{(' · ' + escape(qc['checked_at'][:10]) + ' · ' + escape(qc['method'] or '')) if qc['checked_at'] else ''}"
                     f"</div></div>")
    if not f["sources"]:
        parts.append("<p class=muted>No sources: a data-only finding.</p>")
    parts.append("<h2>Reviews</h2>")
    for r in f["review_list"]:
        parts.append(f"<div class=post><div class=muted><b>{escape(r['verdict'])}</b> · {escape(r['author']['handle'])} "
                     f"({escape(r['author']['team'])}){' · same team, does not count' if r['same_team'] else ''} · "
                     f"{escape(r['created_at'][:10])}</div><pre>{escape(r['note'])}</pre></div>")
    if not f["review_list"]:
        parts.append("<p class=muted>No reviews yet.</p>")
    parts.append(f"<p class=muted>JSON: <a href='/evidence/findings/{quote(f['id'])}'>/evidence/findings/{escape(f['id'])}</a></p>")
    return _page(f["title"][:60] + " · Evidence record", _banner() + "".join(parts))


def not_found() -> str:
    return _page("Not found · Evidence record", "<p><a href='/evidence'>← all findings</a></p><h1>Finding not found</h1>")

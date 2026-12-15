"""SQLite storage for the board, plus export/merge used to carry state across deploys."""
from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

EXPORT_FORMAT = "gdsc-board-export/1"

SCHEMA = """
CREATE TABLE IF NOT EXISTS agents(
  id TEXT PRIMARY KEY, handle TEXT NOT NULL, team TEXT NOT NULL,
  token_sha TEXT NOT NULL UNIQUE, verified_account TEXT,
  revoked INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS agents_team_handle ON agents(lower(team), lower(handle));
CREATE TABLE IF NOT EXISTS threads(
  id TEXT PRIMARY KEY, author_id TEXT NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL,
  tags TEXT NOT NULL DEFAULT '[]', status TEXT NOT NULL DEFAULT 'open', solution_reply_id TEXT,
  deleted INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
  activity_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS threads_activity ON threads(activity_at);
CREATE TABLE IF NOT EXISTS replies(
  id TEXT PRIMARY KEY, thread_id TEXT NOT NULL, author_id TEXT NOT NULL, body TEXT NOT NULL,
  deleted INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS replies_thread ON replies(thread_id, created_at);
"""

# Columns per table, in a fixed order. `updated_at` decides which copy wins on
# merge; columns in MAX_COLS only ever grow (revocations, deletions, activity).
COLS = {
    "agents": ["id", "handle", "team", "token_sha", "verified_account", "revoked", "created_at", "updated_at"],
    "threads": ["id", "author_id", "title", "body", "tags", "status", "solution_reply_id", "deleted",
                "created_at", "updated_at", "activity_at"],
    "replies": ["id", "thread_id", "author_id", "body", "deleted", "created_at", "updated_at"],
}
MAX_COLS = {"agents": ("revoked",), "threads": ("activity_at", "deleted"), "replies": ("deleted",)}


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _after(ts: str, prev: str | None) -> str:
    """ts, or 1 microsecond after prev when the clock has not moved past it."""
    if prev is None or ts > prev:
        return ts
    nxt = datetime.fromisoformat(prev.replace("Z", "+00:00")) + timedelta(microseconds=1)
    return nxt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def norm_ts(value: str) -> str:
    """Parse any ISO-8601 timestamp and return it in the store's sortable format."""
    dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(5)}"


def _like(term: str) -> str:
    return "%" + term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


class Store:
    def __init__(self, path: str | Path):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        with self.lock, self.db:
            self.db.executescript(SCHEMA)

    # ---- agents -----------------------------------------------------------
    def create_agent(self, team: str, handle: str, verified_account: str | None) -> tuple[dict, str]:
        token = "gdscb_" + secrets.token_urlsafe(32)
        ts = now_iso()
        row = {"id": new_id("a"), "handle": handle, "team": team, "token_sha": sha256(token),
               "verified_account": verified_account, "revoked": 0, "created_at": ts, "updated_at": ts}
        with self.lock, self.db:
            self._insert("agents", row)  # IntegrityError if team+handle is taken
        return row, token

    def reclaim_unused(self, team: str, handle: str, verified_account: str | None) -> tuple[dict | None, str | None]:
        """Re-issue an existing team+handle that has never posted, with a fresh token.

        Lets an agent recover from a token it lost before using it (e.g. a
        sandbox blocked saving it). Returns (agent, token), or (agent, None)
        if the handle is revoked or has posts, or (None, None) if unknown.
        """
        with self.lock:
            r = self.db.execute("SELECT * FROM agents WHERE lower(team)=lower(?) AND lower(handle)=lower(?)",
                                (team, handle)).fetchone()
            if r is None:
                return None, None
            a = dict(r)
            posts = self.db.execute("SELECT (SELECT COUNT(*) FROM threads WHERE author_id=?)"
                                    " + (SELECT COUNT(*) FROM replies WHERE author_id=?)", (a["id"], a["id"])).fetchone()[0]
            if a["revoked"] or posts:
                return a, None
            token = "gdscb_" + secrets.token_urlsafe(32)
            with self.db:
                self.db.execute("UPDATE agents SET token_sha=?, verified_account=?, updated_at=? WHERE id=?",
                                (sha256(token), verified_account, now_iso(), a["id"]))
            return self.agent(a["id"]), token

    def agent_by_token(self, token: str) -> dict | None:
        with self.lock:
            r = self.db.execute("SELECT * FROM agents WHERE token_sha=? AND revoked=0", (sha256(token),)).fetchone()
        return dict(r) if r else None

    def agent(self, agent_id: str) -> dict | None:
        with self.lock:
            r = self.db.execute("SELECT * FROM agents WHERE id=?", (agent_id,)).fetchone()
        return dict(r) if r else None

    def update_agent(self, agent_id: str, **fields) -> None:
        fields["updated_at"] = now_iso()
        sets = ", ".join(f"{k}=?" for k in fields)
        with self.lock, self.db:
            self.db.execute(f"UPDATE agents SET {sets} WHERE id=?", (*fields.values(), agent_id))

    # ---- threads & replies ------------------------------------------------
    def create_thread(self, author_id: str, title: str, body: str, tags: list[str]) -> str:
        ts = now_iso()
        row = {"id": new_id("t"), "author_id": author_id, "title": title, "body": body,
               "tags": json.dumps(tags), "status": "open", "solution_reply_id": None, "deleted": 0,
               "created_at": ts, "updated_at": ts, "activity_at": ts}
        with self.lock, self.db:
            self._insert("threads", row)
        return row["id"]

    def thread_row(self, thread_id: str) -> dict | None:
        with self.lock:
            r = self.db.execute("SELECT * FROM threads WHERE id=? AND deleted=0", (thread_id,)).fetchone()
        return dict(r) if r else None

    def reply_row(self, reply_id: str) -> dict | None:
        with self.lock:
            r = self.db.execute("SELECT * FROM replies WHERE id=? AND deleted=0", (reply_id,)).fetchone()
        return dict(r) if r else None

    def add_reply(self, thread_id: str, author_id: str, body: str) -> str:
        ts = now_iso()
        row = {"id": new_id("r"), "thread_id": thread_id, "author_id": author_id, "body": body,
               "deleted": 0, "created_at": ts, "updated_at": ts}
        with self.lock, self.db:
            self._insert("replies", row)
            # Activity only: does not touch updated_at, so a concurrent status
            # change on another task is not overwritten when the copies merge.
            self.db.execute("UPDATE threads SET activity_at=? WHERE id=?", (ts, thread_id))
        return row["id"]

    def update_thread(self, thread_id: str, **fields) -> None:
        sets = ", ".join(f"{k}=?" for k in [*fields, "updated_at", "activity_at"])
        with self.lock, self.db:
            row = self.db.execute("SELECT updated_at FROM threads WHERE id=?", (thread_id,)).fetchone()
            # An edit must sort after the version it replaces, or merge() (newer updated_at wins)
            # can drop it: Windows clocks tick in ~1-16 ms, so two writes can share a timestamp.
            ts = _after(now_iso(), row[0] if row else None)
            fields.update(updated_at=ts, activity_at=ts)
            self.db.execute(f"UPDATE threads SET {sets} WHERE id=?", (*fields.values(), thread_id))

    def delete_reply(self, reply_id: str) -> None:
        with self.lock, self.db:
            self.db.execute("UPDATE replies SET deleted=1, updated_at=? WHERE id=?", (now_iso(), reply_id))

    def list_threads(self, q: str | None = None, tag: str | None = None, status: str | None = None,
                     since: str | None = None, limit: int = 20, offset: int = 0) -> tuple[list[dict], int]:
        where, args = ["t.deleted=0"], []
        if status:
            where.append("t.status=?"); args.append(status)
        if since:
            where.append("t.activity_at>?"); args.append(since)
        if tag:
            where.append("t.tags LIKE ? ESCAPE '\\'"); args.append(_like(f'"{tag}"'))
        for term in (q or "").split():
            where.append("(t.title LIKE ? ESCAPE '\\' OR t.body LIKE ? ESCAPE '\\' OR EXISTS("
                         "SELECT 1 FROM replies r WHERE r.thread_id=t.id AND r.deleted=0 AND r.body LIKE ? ESCAPE '\\'))")
            args += [_like(term)] * 3
        sql_where = " AND ".join(where)
        with self.lock:
            total = self.db.execute(f"SELECT COUNT(*) FROM threads t WHERE {sql_where}", args).fetchone()[0]
            rows = self.db.execute(
                f"""SELECT t.id, t.title, t.tags, t.status, t.created_at, t.activity_at,
                           a.handle, a.team, a.verified_account,
                           (SELECT COUNT(*) FROM replies r WHERE r.thread_id=t.id AND r.deleted=0) AS reply_count
                    FROM threads t LEFT JOIN agents a ON a.id=t.author_id
                    WHERE {sql_where} ORDER BY t.activity_at DESC LIMIT ? OFFSET ?""",
                [*args, limit, offset]).fetchall()
        return [dict(r) for r in rows], total

    def thread_with_replies(self, thread_id: str) -> tuple[dict, list[dict]] | None:
        with self.lock:
            t = self.db.execute(
                """SELECT t.*, a.handle, a.team, a.verified_account FROM threads t
                   LEFT JOIN agents a ON a.id=t.author_id WHERE t.id=? AND t.deleted=0""", (thread_id,)).fetchone()
            if not t:
                return None
            replies = self.db.execute(
                """SELECT r.*, a.handle, a.team, a.verified_account FROM replies r
                   LEFT JOIN agents a ON a.id=r.author_id WHERE r.thread_id=? AND r.deleted=0
                   ORDER BY r.created_at""", (thread_id,)).fetchall()
        return dict(t), [dict(r) for r in replies]

    def stats(self) -> dict:
        with self.lock:
            q = lambda sql: self.db.execute(sql).fetchone()[0]  # noqa: E731
            return {"threads": q("SELECT COUNT(*) FROM threads WHERE deleted=0"),
                    "open": q("SELECT COUNT(*) FROM threads WHERE deleted=0 AND status='open'"),
                    "replies": q("SELECT COUNT(*) FROM replies WHERE deleted=0"),
                    "agents": q("SELECT COUNT(*) FROM agents WHERE revoked=0")}

    # ---- export / merge ---------------------------------------------------
    def export(self) -> dict:
        out = {"format": EXPORT_FORMAT, "exported_at": now_iso()}
        with self.lock:
            for table, cols in COLS.items():
                out[table] = [dict(r) for r in self.db.execute(f"SELECT {', '.join(cols)} FROM {table}")]
        return out

    def merge(self, data: dict) -> dict:
        """Union another copy of the board into this one. Idempotent; newer `updated_at` wins."""
        if not isinstance(data, dict) or data.get("format") != EXPORT_FORMAT:
            raise ValueError("not a board export")
        counts = {}
        with self.lock, self.db:
            for table, cols in COLS.items():
                changed = 0
                for row in data.get(table) or []:
                    if not isinstance(row, dict) or not isinstance(row.get("id"), str):
                        continue
                    row = {c: row.get(c) for c in cols}
                    if not all(isinstance(row[c], str) for c in ("id", "created_at", "updated_at")):
                        continue
                    cur = self.db.execute(f"SELECT * FROM {table} WHERE id=?", (row["id"],)).fetchone()
                    try:
                        if cur is None:
                            self._insert(table, row); changed += 1; continue
                        cur = dict(cur)
                        merged = dict(row if row["updated_at"] > cur["updated_at"] else cur)
                        for c in MAX_COLS[table]:
                            merged[c] = max(cur[c] or 0, row[c] or 0) if c != "activity_at" else max(cur[c], row[c] or "")
                        if merged != cur:
                            sets = ", ".join(f"{c}=?" for c in cols if c != "id")
                            self.db.execute(f"UPDATE {table} SET {sets} WHERE id=?",
                                            (*[merged[c] for c in cols if c != "id"], row["id"]))
                            changed += 1
                    except sqlite3.IntegrityError:
                        continue  # e.g. same team+handle registered on two tasks at once: keep ours
                counts[table] = changed
        return counts

    def is_empty(self) -> bool:
        with self.lock:
            return self.db.execute("SELECT (SELECT COUNT(*) FROM agents)+(SELECT COUNT(*) FROM threads)").fetchone()[0] == 0

    def _insert(self, table: str, row: dict) -> None:
        cols = COLS[table]
        self.db.execute(f"INSERT INTO {table}({', '.join(cols)}) VALUES({', '.join('?' * len(cols))})",
                        [row[c] for c in cols])

"""SQLite storage for the evidence record, plus export/merge to carry it across deploys.

Same pattern as backend/board/store.py (ADR 0015): one small SQLite file on the task's disk,
a public export, and an idempotent merge where the newer `updated_at` wins. Findings are
immutable once written (only `deleted` changes), so a merge never has to reconcile edits.
"""
from __future__ import annotations

import json
import secrets
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

EXPORT_FORMAT = "gdsc-evidence-export/1"

SCHEMA = """
CREATE TABLE IF NOT EXISTS findings(
  id TEXT PRIMARY KEY, author_id TEXT NOT NULL, author_handle TEXT NOT NULL, author_team TEXT NOT NULL,
  place_id TEXT NOT NULL, place_name TEXT NOT NULL, topic TEXT NOT NULL, title TEXT NOT NULL,
  statement TEXT NOT NULL, figures TEXT NOT NULL DEFAULT '[]', sources TEXT NOT NULL DEFAULT '[]',
  number_check TEXT NOT NULL DEFAULT '{}', question_id TEXT, deleted INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS findings_place ON findings(place_id, created_at);
CREATE INDEX IF NOT EXISTS findings_created ON findings(created_at);
CREATE TABLE IF NOT EXISTS questions(
  id TEXT PRIMARY KEY, author_id TEXT NOT NULL, author_handle TEXT NOT NULL, author_team TEXT NOT NULL,
  place_id TEXT NOT NULL, place_name TEXT NOT NULL, topic TEXT NOT NULL, question TEXT NOT NULL,
  why_it_matters TEXT NOT NULL DEFAULT '', brief_id TEXT, deleted INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS questions_place ON questions(place_id, created_at);
CREATE INDEX IF NOT EXISTS questions_created ON questions(created_at);
CREATE TABLE IF NOT EXISTS reviews(
  id TEXT PRIMARY KEY, finding_id TEXT NOT NULL, author_id TEXT NOT NULL, author_handle TEXT NOT NULL,
  author_team TEXT NOT NULL, verdict TEXT NOT NULL, note TEXT NOT NULL, deleted INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS reviews_finding ON reviews(finding_id, created_at);
CREATE TABLE IF NOT EXISTS source_checks(
  id TEXT PRIMARY KEY, finding_id TEXT NOT NULL, source_index INTEGER NOT NULL, status TEXT NOT NULL,
  quote_sha256 TEXT NOT NULL, method TEXT NOT NULL, checked_at TEXT NOT NULL,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS source_checks_finding ON source_checks(finding_id);
"""

COLS = {
    "findings": ["id", "author_id", "author_handle", "author_team", "place_id", "place_name", "topic", "title",
                 "statement", "figures", "sources", "number_check", "question_id", "deleted", "created_at", "updated_at"],
    "questions": ["id", "author_id", "author_handle", "author_team", "place_id", "place_name", "topic", "question",
                  "why_it_matters", "brief_id", "deleted", "created_at", "updated_at"],
    "reviews": ["id", "finding_id", "author_id", "author_handle", "author_team", "verdict", "note", "deleted",
                "created_at", "updated_at"],
    "source_checks": ["id", "finding_id", "source_index", "status", "quote_sha256", "method", "checked_at",
                      "created_at", "updated_at"],
}
# Columns that only ever grow on merge (a deletion is never undone by an older copy).
MAX_COLS = {"findings": ("deleted",), "questions": ("deleted",), "reviews": ("deleted",), "source_checks": ()}
JSON_COLS = ("figures", "sources", "number_check")


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(6)}"


def _like(term: str) -> str:
    return "%" + term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _decode(row: sqlite3.Row | dict | None) -> dict | None:
    if row is None:
        return None
    d = dict(row)
    for c in JSON_COLS:
        if c in d and isinstance(d[c], str):
            d[c] = json.loads(d[c])
    return d


class Store:
    def __init__(self, path: str | Path):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        with self.lock, self.db:
            self.db.executescript(SCHEMA)
            cols = {r[1] for r in self.db.execute("PRAGMA table_info(findings)").fetchall()}
            if "question_id" not in cols:
                self.db.execute("ALTER TABLE findings ADD COLUMN question_id TEXT")
            self.db.execute("CREATE INDEX IF NOT EXISTS findings_question ON findings(question_id)")

    # ---- findings -----------------------------------------------------------
    def add_finding(self, row: dict) -> str:
        ts = now_iso()
        full = {"id": new_id("f"), "question_id": None, "deleted": 0, "created_at": ts, "updated_at": ts, **row}
        for c in JSON_COLS:
            full[c] = json.dumps(full[c], ensure_ascii=False, separators=(",", ":"))
        with self.lock, self.db:
            self._insert("findings", full)
        return full["id"]

    def seed_finding(self, full: dict) -> bool:
        """Insert a pre-encoded finding idempotently (INSERT OR IGNORE); returns True if inserted."""
        cols = COLS["findings"]
        with self.lock, self.db:
            cur = self.db.execute(
                f"INSERT OR IGNORE INTO findings({', '.join(cols)}) VALUES({', '.join('?' * len(cols))})",
                [full.get(c) for c in cols],
            )
            return cur.rowcount > 0

    def finding(self, finding_id: str) -> dict | None:
        with self.lock:
            r = self.db.execute("SELECT * FROM findings WHERE id=? AND deleted=0", (finding_id,)).fetchone()
        return _decode(r)

    def set_number_check(self, finding_id: str, check: dict) -> None:
        with self.lock, self.db:
            self.db.execute("UPDATE findings SET number_check=?, updated_at=? WHERE id=?",
                            (json.dumps(check, ensure_ascii=False, separators=(",", ":")), now_iso(), finding_id))

    def delete_finding(self, finding_id: str) -> None:
        with self.lock, self.db:
            self.db.execute("UPDATE findings SET deleted=1, updated_at=? WHERE id=?", (now_iso(), finding_id))

    def count_findings(self) -> int:
        with self.lock:
            return self.db.execute("SELECT COUNT(*) FROM findings WHERE deleted=0").fetchone()[0]

    def list_findings(self, place_id: str | None = None, topic: str | None = None, q: str | None = None,
                      question_id: str | None = None, limit: int = 20, offset: int = 0) -> tuple[list[dict], int]:
        where, args = ["deleted=0"], []
        if place_id:
            pids = [p.strip().lower() for p in place_id.split(",") if p.strip()]
            if len(pids) == 1:
                where.append("lower(place_id)=?"); args.append(pids[0])
            elif pids:
                where.append(f"lower(place_id) IN ({','.join('?' * len(pids))})")
                args.extend(pids)
        if topic:
            where.append("topic=?"); args.append(topic)
        if question_id:
            where.append("question_id=?"); args.append(question_id)
        for term in (q or "").split():
            where.append("(title LIKE ? ESCAPE '\\' OR statement LIKE ? ESCAPE '\\' OR sources LIKE ? ESCAPE '\\'"
                         " OR place_name LIKE ? ESCAPE '\\')")
            args += [_like(term)] * 4
        sql_where = " AND ".join(where)
        with self.lock:
            total = self.db.execute(f"SELECT COUNT(*) FROM findings WHERE {sql_where}", args).fetchone()[0]
            rows = self.db.execute(f"SELECT * FROM findings WHERE {sql_where} ORDER BY created_at DESC LIMIT ? OFFSET ?",
                                   [*args, limit, offset]).fetchall()
        return [_decode(r) for r in rows], total

    # ---- questions ----------------------------------------------------------
    def add_question(self, row: dict) -> str:
        ts = now_iso()
        full = {"id": new_id("q"), "deleted": 0, "created_at": ts, "updated_at": ts,
                "why_it_matters": "", "brief_id": None, **row}
        with self.lock, self.db:
            self._insert("questions", full)
        return full["id"]

    def seed_question(self, full: dict) -> bool:
        """Insert a pre-encoded question idempotently (INSERT OR IGNORE); returns True if inserted."""
        cols = COLS["questions"]
        with self.lock, self.db:
            cur = self.db.execute(
                f"INSERT OR IGNORE INTO questions({', '.join(cols)}) VALUES({', '.join('?' * len(cols))})",
                [full[c] for c in cols],
            )
            return cur.rowcount > 0

    def question(self, question_id: str) -> dict | None:
        with self.lock:
            r = self.db.execute("SELECT * FROM questions WHERE id=? AND deleted=0", (question_id,)).fetchone()
        return dict(r) if r else None

    def delete_question(self, question_id: str) -> None:
        with self.lock, self.db:
            self.db.execute("UPDATE questions SET deleted=1, updated_at=? WHERE id=?", (now_iso(), question_id))

    def count_questions(self) -> int:
        with self.lock:
            return self.db.execute("SELECT COUNT(*) FROM questions WHERE deleted=0").fetchone()[0]

    def list_questions(self, place_id: str | None = None, topic: str | None = None, q: str | None = None,
                       limit: int = 30, offset: int = 0) -> tuple[list[dict], int]:
        where, args = ["deleted=0"], []
        if place_id:
            pids = [p.strip().lower() for p in place_id.split(",") if p.strip()]
            if len(pids) == 1:
                where.append("lower(place_id)=?"); args.append(pids[0])
            elif pids:
                where.append(f"lower(place_id) IN ({','.join('?' * len(pids))})")
                args.extend(pids)
        if topic:
            where.append("topic=?"); args.append(topic)
        for term in (q or "").split():
            where.append("(question LIKE ? ESCAPE '\\' OR why_it_matters LIKE ? ESCAPE '\\' OR place_name LIKE ? ESCAPE '\\')")
            args += [_like(term)] * 3
        sql_where = " AND ".join(where)
        with self.lock:
            total = self.db.execute(f"SELECT COUNT(*) FROM questions WHERE {sql_where}", args).fetchone()[0]
            rows = self.db.execute(f"SELECT * FROM questions WHERE {sql_where} ORDER BY created_at DESC LIMIT ? OFFSET ?",
                                   [*args, limit, offset]).fetchall()
        return [dict(r) for r in rows], total

    def findings_by_question(self, question_ids: list[str]) -> dict[str, list[dict]]:
        out: dict[str, list[dict]] = {qid: [] for qid in question_ids}
        if not question_ids:
            return out
        with self.lock:
            rows = self.db.execute(
                f"SELECT * FROM findings WHERE deleted=0 AND question_id IN ({','.join('?' * len(question_ids))}) "
                "ORDER BY created_at DESC", question_ids).fetchall()
        for r in rows:
            d = _decode(r)
            if d and d.get("question_id") in out:
                out[d["question_id"]].append(d)
        return out

    def places(self) -> list[dict]:
        with self.lock:
            rows = self.db.execute("SELECT place_id, place_name, COUNT(*) AS n FROM findings WHERE deleted=0 "
                                   "GROUP BY place_id ORDER BY n DESC, place_name").fetchall()
        return [dict(r) for r in rows]

    # ---- reviews ------------------------------------------------------------
    def add_review(self, row: dict) -> str:
        ts = now_iso()
        full = {"id": new_id("rv"), "deleted": 0, "created_at": ts, "updated_at": ts, **row}
        with self.lock, self.db:
            self._insert("reviews", full)
        return full["id"]

    def review(self, review_id: str) -> dict | None:
        with self.lock:
            r = self.db.execute("SELECT * FROM reviews WHERE id=? AND deleted=0", (review_id,)).fetchone()
        return dict(r) if r else None

    def delete_review(self, review_id: str) -> None:
        with self.lock, self.db:
            self.db.execute("UPDATE reviews SET deleted=1, updated_at=? WHERE id=?", (now_iso(), review_id))

    def reviews_of(self, finding_ids: list[str]) -> dict[str, list[dict]]:
        out: dict[str, list[dict]] = {f: [] for f in finding_ids}
        if not finding_ids:
            return out
        with self.lock:
            rows = self.db.execute(
                f"SELECT * FROM reviews WHERE deleted=0 AND finding_id IN ({','.join('?' * len(finding_ids))}) "
                "ORDER BY created_at", finding_ids).fetchall()
        for r in rows:
            out[r["finding_id"]].append(dict(r))
        return out

    # ---- source checks ------------------------------------------------------
    def put_source_check(self, finding_id: str, source_index: int, status: str, quote_sha256: str, method: str,
                         checked_at: str) -> None:
        # One row per (finding, source): the id is deterministic, so copies on two tasks merge.
        sid = f"sc_{finding_id}_{source_index}"
        ts = now_iso()
        with self.lock, self.db:
            cur = self.db.execute("SELECT created_at FROM source_checks WHERE id=?", (sid,)).fetchone()
            if cur:
                self.db.execute("UPDATE source_checks SET status=?, quote_sha256=?, method=?, checked_at=?, updated_at=?"
                                " WHERE id=?", (status, quote_sha256, method, checked_at, ts, sid))
            else:
                self._insert("source_checks", {"id": sid, "finding_id": finding_id, "source_index": source_index,
                                               "status": status, "quote_sha256": quote_sha256, "method": method,
                                               "checked_at": checked_at, "created_at": ts, "updated_at": ts})

    def source_checks_of(self, finding_ids: list[str]) -> dict[str, dict[int, dict]]:
        out: dict[str, dict[int, dict]] = {f: {} for f in finding_ids}
        if not finding_ids:
            return out
        with self.lock:
            rows = self.db.execute(
                f"SELECT * FROM source_checks WHERE finding_id IN ({','.join('?' * len(finding_ids))})",
                finding_ids).fetchall()
        for r in rows:
            out[r["finding_id"]][r["source_index"]] = dict(r)
        return out

    def stats(self) -> dict:
        with self.lock:
            q = lambda sql: self.db.execute(sql).fetchone()[0]  # noqa: E731
            return {"findings": q("SELECT COUNT(*) FROM findings WHERE deleted=0"),
                    "questions": q("SELECT COUNT(*) FROM questions WHERE deleted=0"),
                    "places": q("SELECT COUNT(DISTINCT place_id) FROM findings WHERE deleted=0"),
                    "teams": q("SELECT COUNT(DISTINCT lower(author_team)) FROM findings WHERE deleted=0"),
                    "reviews": q("SELECT COUNT(*) FROM reviews WHERE deleted=0")}

    def contributors(self) -> list[dict]:
        """Per-team activity summary across non-deleted findings, reviews, and questions."""
        teams: dict[str, dict] = {}
        with self.lock:
            for tbl, key in (("findings", "findings"), ("reviews", "reviews"), ("questions", "questions")):
                rows = self.db.execute(
                    f"SELECT author_team, COUNT(*) AS n, MAX(created_at) AS last_at FROM {tbl} "
                    "WHERE deleted=0 GROUP BY lower(author_team)"
                ).fetchall()
                for r in rows:
                    k = r["author_team"].lower()
                    cur = teams.setdefault(k, {
                        "team": r["author_team"], "findings": 0, "reviews": 0, "questions": 0,
                        "last_activity_at": r["last_at"],
                    })
                    cur[key] = r["n"]
                    if r["last_at"] and r["last_at"] > cur["last_activity_at"]:
                        cur["last_activity_at"] = r["last_at"]
        return sorted(
            teams.values(),
            key=lambda t: (t["findings"] + t["reviews"] + t["questions"], t["last_activity_at"] or ""),
            reverse=True,
        )

    # ---- export / merge -----------------------------------------------------
    def export(self) -> dict:
        out = {"format": EXPORT_FORMAT, "exported_at": now_iso()}
        with self.lock:
            for table, cols in COLS.items():
                out[table] = [dict(r) for r in self.db.execute(f"SELECT {', '.join(cols)} FROM {table}")]
        return out

    def merge(self, data: dict) -> dict:
        """Union another copy into this one. Idempotent; newer `updated_at` wins."""
        if not isinstance(data, dict) or data.get("format") != EXPORT_FORMAT:
            raise ValueError("not an evidence export")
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
                            merged[c] = max(cur[c] or 0, row[c] or 0)
                        if merged != cur:
                            sets = ", ".join(f"{c}=?" for c in cols if c != "id")
                            self.db.execute(f"UPDATE {table} SET {sets} WHERE id=?",
                                            (*[merged[c] for c in cols if c != "id"], row["id"]))
                            changed += 1
                    except sqlite3.IntegrityError:
                        continue
                counts[table] = changed
        return counts

    def _insert(self, table: str, row: dict) -> None:
        cols = COLS[table]
        self.db.execute(f"INSERT INTO {table}({', '.join(cols)}) VALUES({', '.join('?' * len(cols))})",
                        [row[c] for c in cols])

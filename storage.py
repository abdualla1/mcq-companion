"""SQLite history of answered questions."""
from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from models import Option, Question, Submission
from session import SessionStats
from solver import Solution, answer_keys

_SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id             INTEGER PRIMARY KEY,
    started_at     TEXT NOT NULL,
    question_limit INTEGER NOT NULL,
    ended_at       TEXT,
    end_reason     TEXT
);
CREATE TABLE IF NOT EXISTS questions (
    fingerprint TEXT PRIMARY KEY,
    text        TEXT NOT NULL,
    options     TEXT NOT NULL,
    multiple    INTEGER NOT NULL,
    first_seen  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS attempts (
    id            INTEGER PRIMARY KEY,
    submission_id TEXT NOT NULL UNIQUE,
    fingerprint   TEXT NOT NULL REFERENCES questions(fingerprint),
    question      TEXT NOT NULL,
    options       TEXT NOT NULL,
    chosen        TEXT NOT NULL,
    answered_at   TEXT NOT NULL,
    feedback      TEXT NOT NULL DEFAULT '',
    status        TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','solved','failed')),
    ai_answer     TEXT,
    explanation   TEXT,
    confidence    REAL,
    error         TEXT,
    session_id    INTEGER REFERENCES sessions(id)
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Storage:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.executescript(_SCHEMA)
        columns = {row["name"] for row in self._db.execute("PRAGMA table_info(attempts)")}
        if "session_id" not in columns:  # database made before study sessions existed
            with self._db:
                self._db.execute("ALTER TABLE attempts ADD COLUMN session_id INTEGER REFERENCES sessions(id)")

    def close(self) -> None:
        self._db.close()

    def start_session(self, limit: int) -> int:
        with self._db:
            # Only one run can use the browser profile, so an open session is a crashed one.
            self._db.execute(
                "UPDATE sessions SET ended_at=?, end_reason='interrupted' WHERE ended_at IS NULL", (_now(),))
            cursor = self._db.execute(
                "INSERT INTO sessions (started_at, question_limit) VALUES (?, ?)", (_now(), limit))
        return int(cursor.lastrowid or 0)

    def end_session(self, session_id: int, reason: str) -> None:
        with self._db:
            self._db.execute("UPDATE sessions SET ended_at=?, end_reason=? WHERE id=? AND ended_at IS NULL",
                             (_now(), reason, session_id))

    def session_stats(self, session_id: int) -> SessionStats:
        session = self._db.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
        rows = self._db.execute(
            "SELECT fingerprint, chosen, status, ai_answer FROM attempts WHERE session_id=?", (session_id,)).fetchall()
        solved = [r for r in rows if r["status"] == "solved"]
        return SessionStats(
            limit=session["question_limit"],
            unique=len({r["fingerprint"] for r in rows}),
            attempts=len(rows),
            agreed=sum(answer_keys(r["ai_answer"]) == answer_keys(r["chosen"]) for r in solved),
            solved=len(solved),
            pending=sum(r["status"] == "pending" for r in rows),
            failed=sum(r["status"] == "failed" for r in rows),
            started_at=session["started_at"], ended_at=session["ended_at"], end_reason=session["end_reason"])

    def record(self, submission: Submission, session_id: int | None = None) -> tuple[int, bool] | None:
        """Save an answer. Returns (attempt id, seen before), or None if already saved."""
        q = submission.question
        now = _now()
        options = json.dumps([asdict(o) for o in q.options], ensure_ascii=False)
        with self._db:
            if self._db.execute("SELECT 1 FROM attempts WHERE submission_id = ?", (submission.id,)).fetchone():
                return None
            added = self._db.execute(
                "INSERT OR IGNORE INTO questions VALUES (?, ?, ?, ?, ?)",
                (q.fingerprint, q.text, options, q.multiple, now)).rowcount
            # Options are kept per attempt too, because the portal may shuffle the letters.
            cursor = self._db.execute(
                "INSERT INTO attempts (submission_id, fingerprint, question, options, chosen, answered_at, session_id)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (submission.id, q.fingerprint, q.text, options, ",".join(submission.chosen), now, session_id))
        return int(cursor.lastrowid or 0), not added

    def save_solution(self, attempt_id: int, solution: Solution) -> None:
        with self._db:
            self._db.execute(
                "UPDATE attempts SET status='solved', ai_answer=?, explanation=?, confidence=?, error=NULL"
                " WHERE id=?", (solution.answer, solution.explanation, solution.confidence, attempt_id))

    def save_failure(self, attempt_id: int, error: str) -> None:
        with self._db:
            self._db.execute("UPDATE attempts SET status='failed', error=? WHERE id=?", (error, attempt_id))

    def save_feedback(self, attempt_id: int, feedback: str) -> None:
        with self._db:
            self._db.execute("UPDATE attempts SET feedback=? WHERE id=?", (feedback, attempt_id))

    def history(self, limit: int = 20) -> list[sqlite3.Row]:
        return self._db.execute("SELECT * FROM attempts ORDER BY id DESC LIMIT ?", (limit,)).fetchall()

    def unsolved(self) -> list[tuple[int, Submission]]:
        rows = self._db.execute(
            "SELECT a.*, q.multiple FROM attempts a JOIN questions q USING (fingerprint)"
            " WHERE a.status != 'solved' ORDER BY a.id").fetchall()
        return [
            (row["id"], Submission(
                row["submission_id"],
                Question(row["question"], tuple(Option(**o) for o in json.loads(row["options"])), bool(row["multiple"])),
                tuple(row["chosen"].split(","))))
            for row in rows
        ]

"""SQLite history of answered questions."""
from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from models import Option, Question, Submission
from solver import Solution

_SCHEMA = """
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
    error         TEXT
);
"""


class Storage:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.executescript(_SCHEMA)

    def close(self) -> None:
        self._db.close()

    def record(self, submission: Submission) -> tuple[int, bool] | None:
        """Save an answer. Returns (attempt id, seen before), or None if already saved."""
        q = submission.question
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        options = json.dumps([asdict(o) for o in q.options], ensure_ascii=False)
        with self._db:
            if self._db.execute("SELECT 1 FROM attempts WHERE submission_id = ?", (submission.id,)).fetchone():
                return None
            added = self._db.execute(
                "INSERT OR IGNORE INTO questions VALUES (?, ?, ?, ?, ?)",
                (q.fingerprint, q.text, options, q.multiple, now)).rowcount
            # Options are kept per attempt too, because the portal may shuffle the letters.
            cursor = self._db.execute(
                "INSERT INTO attempts (submission_id, fingerprint, question, options, chosen, answered_at)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (submission.id, q.fingerprint, q.text, options, ",".join(submission.chosen), now))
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

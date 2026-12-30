"""Saves everything in one SQLite file. Only this computer's user can read it."""

from __future__ import annotations

import logging
import os
import sqlite3
import threading
from collections.abc import Iterable
from contextlib import closing
from datetime import date
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel

from .models import Attempt, Job, Mark, Practice, Question, Research, Resume, ResumeMatch, Task, now

log = logging.getLogger(__name__)
T = TypeVar("T", bound=BaseModel)
BACKUPS = 7  # days
TABLES = """
CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, created_at TEXT NOT NULL, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS questions (
    id TEXT PRIMARY KEY, job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    position INTEGER NOT NULL, mark TEXT NOT NULL DEFAULT '', data TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS questions_job ON questions(job_id, position);
CREATE TABLE IF NOT EXISTS attempts (
    id TEXT PRIMARY KEY, question_id TEXT NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS drafts (
    question_id TEXT PRIMARY KEY REFERENCES questions(id) ON DELETE CASCADE, answer TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS extras (
    job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE, kind TEXT NOT NULL, data TEXT NOT NULL,
    PRIMARY KEY (job_id, kind));
CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY, job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    kind TEXT NOT NULL, state TEXT NOT NULL, started_at TEXT NOT NULL, data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS resume (id INTEGER PRIMARY KEY CHECK (id = 1), data TEXT NOT NULL);
"""


class Store:
    def __init__(self, path: Path | str) -> None:
        if str(path) != ":memory:":
            os.close(os.open(path, os.O_CREAT | os.O_RDWR, 0o600))
            os.chmod(path, 0o600)
        self._backups = None if str(path) == ":memory:" else Path(path).parent / "backups"
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._lock = threading.RLock()
        self._backed_up = ""
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.execute("PRAGMA secure_delete = ON")
        self._back_up()  # before this version changes anything
        self._db.executescript(TABLES)

    def close(self) -> None:
        self._db.close()

    def _back_up(self) -> None:
        """Copy the file once a day, before the first change of that day, and keep the last copies."""
        today = f"jobs-{date.today().isoformat()}.db"
        if not self._backups or self._backed_up == today:
            return
        self._backed_up = today
        new, part = self._backups / today, self._backups / "part"
        try:
            if new.exists() or not self._db.execute("SELECT 1 FROM sqlite_master").fetchone():
                return
            self._backups.mkdir(mode=0o700, exist_ok=True)
            part.unlink(missing_ok=True)
            os.close(os.open(part, os.O_CREAT | os.O_WRONLY, 0o600))
            with closing(sqlite3.connect(part)) as copy:
                self._db.backup(copy)
            part.replace(new)
            for old in self._copies()[:-BACKUPS]:
                old.unlink()
        except (OSError, sqlite3.Error) as exc:  # the app is still usable
            log.warning("no backup was made: %s", exc)

    def _copies(self) -> list[Path]:
        return sorted(self._backups.glob("jobs-????-??-??.db")) if self._backups else []

    def last_backup(self) -> str | None:
        """The day of the newest copy."""
        copies = self._copies()
        return copies[-1].stem.removeprefix("jobs-") if copies else None

    def _all(self, sql: str, *values: Any) -> list[tuple]:
        with self._lock:
            return self._db.execute(sql, values).fetchall()

    def _write(self, statements: Iterable[tuple[str, tuple]]) -> int:
        """Run all statements or none. Returns the number of rows the last one changed."""
        with self._lock:
            self._back_up()
            self._db.execute("BEGIN IMMEDIATE")
            try:
                count = 0
                for sql, values in statements:
                    count = self._db.execute(sql, values).rowcount
                self._db.execute("COMMIT")
                return count
            except BaseException:
                self._db.execute("ROLLBACK")
                raise

    # Jobs

    def jobs(self) -> list[Job]:
        return [Job.model_validate_json(d) for (d,) in self._all("SELECT data FROM jobs ORDER BY created_at DESC, rowid DESC")]

    def job(self, job_id: str) -> Job | None:
        rows = self._all("SELECT data FROM jobs WHERE id = ?", job_id)
        return Job.model_validate_json(rows[0][0]) if rows else None

    def save_job(self, job: Job) -> None:
        self._write([("INSERT INTO jobs (id, created_at, data) VALUES (?, ?, ?) "
                      "ON CONFLICT(id) DO UPDATE SET data = excluded.data",
                      (job.id, job.created_at, job.model_dump_json()))])

    def delete_job(self, job_id: str) -> bool:
        return self._write([("DELETE FROM jobs WHERE id = ?", (job_id,))]) > 0

    # Questions. The mark has its own column, so saving it can't overwrite other changes.

    def questions(self, job_id: str) -> list[Question]:
        rows = self._all("SELECT data, mark FROM questions WHERE job_id = ? ORDER BY position", job_id)
        return [Question.model_validate_json(d).model_copy(update={"mark": m}) for d, m in rows]

    def question(self, question_id: str) -> tuple[str, Question] | None:
        """The job id and the question."""
        rows = self._all("SELECT job_id, data, mark FROM questions WHERE id = ?", question_id)
        if not rows:
            return None
        job_id, data, mark = rows[0]
        return job_id, Question.model_validate_json(data).model_copy(update={"mark": mark})

    def add_questions(self, job_id: str, questions: list[Question], replace: bool = False) -> None:
        """`replace` deletes the others, except the ones that the user was really asked."""
        start = self._all("SELECT COALESCE(MAX(position) + 1, 0) FROM questions WHERE job_id = ?", job_id)[0][0]
        statements: list[tuple[str, tuple]] = [
            ("DELETE FROM questions WHERE job_id = ? AND COALESCE(json_extract(data, '$.asked'), '') = ''", (job_id,))] if replace else []
        statements += [("INSERT INTO questions (id, job_id, position, mark, data) VALUES (?, ?, ?, ?, ?)",
                        (q.id, job_id, start + n, q.mark, q.model_dump_json(exclude={"mark"})))
                       for n, q in enumerate(questions)]
        self._write(statements)

    def answer_question(self, question: Question) -> None:
        """Replace the text of a question. Its mark and practice answers stay."""
        self._write([("UPDATE questions SET data = ? WHERE id = ?", (question.model_dump_json(exclude={"mark"}), question.id))])

    def delete_question(self, question_id: str) -> bool:
        return self._write([("DELETE FROM questions WHERE id = ?", (question_id,))]) > 0

    def set_mark(self, question_id: str, mark: Mark) -> bool:
        return self._write([("UPDATE questions SET mark = ? WHERE id = ?", (mark, question_id))]) > 0

    # Practice

    def add_attempt(self, attempt: Attempt) -> None:
        """Also sets the mark and deletes the draft, which is now the answer."""
        self._write([
            ("DELETE FROM drafts WHERE question_id = ?", (attempt.question_id,)),
            ("INSERT INTO attempts (id, question_id, created_at, data) VALUES (?, ?, ?, ?)",
             (attempt.id, attempt.question_id, attempt.created_at, attempt.model_dump_json())),
            ("UPDATE questions SET mark = ? WHERE id = ?", (attempt.mark, attempt.question_id)),
        ])

    def attempts(self, job_id: str) -> list[Attempt]:
        """Oldest first."""
        rows = self._all("SELECT a.data FROM attempts a JOIN questions q ON q.id = a.question_id "
                         "WHERE q.job_id = ? ORDER BY a.created_at, a.rowid", job_id)
        return [Attempt.model_validate_json(d) for (d,) in rows]

    def drafts(self, job_id: str) -> dict[str, str]:
        """Answers that were begun and not submitted, by question id."""
        return dict(self._all("SELECT d.question_id, d.answer FROM drafts d JOIN questions q ON q.id = d.question_id WHERE q.job_id = ?", job_id))

    def save_draft(self, question_id: str, answer: str) -> None:
        """An empty one is deleted."""
        statements: list[tuple[str, tuple]] = [("DELETE FROM drafts WHERE question_id = ?", (question_id,))]
        if answer.strip():
            statements.append(("INSERT INTO drafts (question_id, answer) VALUES (?, ?)", (question_id, answer)))
        self._write(statements)

    # Research, resume match and practice session, one of each per job

    def _extra(self, job_id: str, kind: str, shape: type[T]) -> T | None:
        rows = self._all("SELECT data FROM extras WHERE job_id = ? AND kind = ?", job_id, kind)
        return shape.model_validate_json(rows[0][0]) if rows else None

    def research(self, job_id: str) -> Research | None:
        return self._extra(job_id, "research", Research)

    def match(self, job_id: str) -> ResumeMatch | None:
        return self._extra(job_id, "match", ResumeMatch)

    def practice(self, job_id: str) -> Practice | None:
        return self._extra(job_id, "practice", Practice)

    def save_extra(self, job_id: str, value: Research | ResumeMatch | Practice) -> None:
        kind = {Research: "research", ResumeMatch: "match", Practice: "practice"}[type(value)]
        self._write([("INSERT INTO extras (job_id, kind, data) VALUES (?, ?, ?) "
                      "ON CONFLICT(job_id, kind) DO UPDATE SET data = excluded.data",
                      (job_id, kind, value.model_dump_json()))])

    def clear_matches(self, job_id: str | None = None) -> None:
        """Matches are out of date when the resume (all jobs) or the requirements (one job) change."""
        self._write([("DELETE FROM extras WHERE kind = 'match' AND (? IS NULL OR job_id = ?)", (job_id, job_id))])

    # Resume

    def resume(self) -> Resume | None:
        rows = self._all("SELECT data FROM resume")
        return Resume.model_validate_json(rows[0][0]) if rows else None

    def save_resume(self, resume: Resume | None) -> None:
        """None deletes it. Either way the old matches go."""
        statements: list[tuple[str, tuple]] = [("DELETE FROM resume", ()), ("DELETE FROM extras WHERE kind = 'match'", ())]
        if resume:
            statements.append(("INSERT INTO resume (id, data) VALUES (1, ?)", (resume.model_dump_json(),)))
        self._write(statements)

    # Background tasks

    def save_task(self, task: Task) -> None:
        """Only the latest task of each kind is kept."""
        self._write([("DELETE FROM tasks WHERE job_id = ? AND kind = ? AND id <> ?", (task.job_id, task.kind, task.id)),
                     ("INSERT INTO tasks (id, job_id, kind, state, started_at, data) VALUES (?, ?, ?, ?, ?, ?) "
                      "ON CONFLICT(id) DO UPDATE SET state = excluded.state, data = excluded.data",
                      (task.id, task.job_id, task.kind, task.state, task.started_at, task.model_dump_json()))])

    def tasks(self, job_id: str) -> list[Task]:
        """The latest task of each kind."""
        rows = self._all("SELECT data FROM tasks WHERE job_id = ? ORDER BY started_at, rowid", job_id)
        return [Task.model_validate_json(d) for (d,) in rows]

    def stop_running_tasks(self) -> None:
        """After a restart nothing is running any more."""
        for (data,) in self._all("SELECT data FROM tasks WHERE state = 'running'"):
            task = Task.model_validate_json(data)
            self.save_task(task.model_copy(update={
                "state": "failed", "message": "The app was closed before this was finished. Start it again.", "ended_at": now()}))

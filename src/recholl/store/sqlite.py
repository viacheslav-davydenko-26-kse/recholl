"""The SQLite store: one file under DATA_DIR, plain `sqlite3`, numbered SQL migrations.

Migrations are `migrations/NNN_*.sql`, applied in order above `PRAGMA user_version`, each
in one transaction. Never edit a released migration; add the next number instead.
"""

import json
import os
import re
import sqlite3
import threading
import time
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime
from decimal import Decimal
from importlib import resources
from pathlib import Path

from recholl.ai.usage import Notice, UsageRow
from recholl.store.protocol import (
    AnswerRow,
    CardRow,
    DailySessionRow,
    NoteCheckRow,
    NoteIssueRow,
    NoteRow,
    QuestionRow,
    QuizRow,
    ReviewState,
    Tables,
    WebTokenRow,
)

DB_FILE = "recholl.sqlite3"
_MIGRATION = re.compile(r"^(\d{3})_\w+\.sql$")


def data_dir() -> Path:
    """`DATA_DIR` from env (default `./data`): the database, the notes checkout, exports.
    Absolute, so error messages say which database (and budget) is meant."""
    return Path(os.environ.get("DATA_DIR") or "data").absolute()


def _statements(sql: str) -> Iterator[str]:
    """Split a migration into statements (`executescript` would commit on its own)."""
    current = ""
    for line in sql.splitlines(keepends=True):
        current += line
        if sqlite3.complete_statement(current):
            yield current
            current = ""
    if current.strip() and not all(
        ln.strip().startswith("--") or not ln.strip() for ln in current.splitlines()
    ):
        raise RuntimeError(f"incomplete SQL statement in a migration: {current.strip()[:60]}")


def migrations() -> list[tuple[int, str]]:
    found = []
    for item in resources.files("recholl.store.migrations").iterdir():
        if m := _MIGRATION.match(item.name):
            found.append((int(m.group(1)), item.read_text(encoding="utf-8")))
    found.sort()
    if [n for n, _ in found] != list(range(1, len(found) + 1)):
        raise RuntimeError("migrations must be numbered 001, 002, … with no gaps")
    return found


class SqliteStore:
    """Implements `store.protocol.Store` and the M3 `ai.usage.UsageStore`.

    One connection shared by threads (the AI guard runs in worker threads) behind a lock.
    Outside `transaction()` each write commits on its own.
    """

    def __init__(self, path: Path | str, up_to: int | None = None) -> None:
        """`up_to`: stop at this database version (an old archive is imported through it)."""
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        self._lock = threading.RLock()
        self._depth = 0
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.execute("PRAGMA busy_timeout = 5000")
        if str(path) != ":memory:":
            self._set_wal()
        self.migrate(up_to)

    def _set_wal(self) -> None:
        """Switching to WAL needs a moment alone with the file, and SQLite doesn't wait for
        it (busy_timeout doesn't apply). Two processes opening a new database together (the
        server and `recholl sync`) would get "database is locked": retry for up to 5 s."""
        deadline = time.monotonic() + 5
        while True:
            try:
                self._db.execute("PRAGMA journal_mode = WAL")
                return
            except sqlite3.OperationalError as exc:
                if "locked" not in str(exc) or time.monotonic() > deadline:
                    raise
                time.sleep(0.05)

    @classmethod
    def open_default(cls) -> "SqliteStore":
        return cls(data_dir() / DB_FILE)

    def close(self) -> None:
        with self._lock:
            self._db.close()

    @property
    def version(self) -> int:
        with self._lock:
            return self._db.execute("PRAGMA user_version").fetchone()[0]

    def migrate(self, up_to: int | None = None) -> None:
        """Apply each migration above `user_version` in one write transaction. The version
        is re-read after the write lock is taken, so two processes starting together
        don't apply the same migration twice."""
        with self._lock:
            for number, sql in migrations()[:up_to]:
                self._db.execute("BEGIN IMMEDIATE")
                try:
                    if self._db.execute("PRAGMA user_version").fetchone()[0] < number:
                        for statement in _statements(sql):
                            self._db.execute(statement)
                        self._db.execute(f"PRAGMA user_version = {number}")
                except BaseException:
                    self._rollback()
                    raise
                self._db.execute("COMMIT")

    def _rollback(self) -> None:
        if self._db.in_transaction:  # SQLite may already have rolled back (I/O error)
            self._db.execute("ROLLBACK")

    @contextmanager
    def transaction(self) -> Iterator[None]:
        with self._lock:
            if self._depth:  # nested: part of the outer transaction
                self._depth += 1
                try:
                    yield
                finally:
                    self._depth -= 1
                return
            self._db.execute("BEGIN IMMEDIATE")
            self._depth = 1
            try:
                yield
                self._db.execute("COMMIT")
            except BaseException:
                self._rollback()  # also after a failed COMMIT, so no transaction stays open
                raise
            finally:
                self._depth = 0

    def _outside_transaction(self) -> None:
        """AI spending must commit on its own: inside a transaction a rollback would erase
        a call that was paid for. Raise before the call (the guard reads `spent` first).
        Under the lock, so another thread's transaction is waited for, not mistaken for ours:
        raising then would lose the record of a paid call."""
        with self._lock:
            if self._depth:
                raise RuntimeError("AI usage can't be read or written inside a store transaction")

    def _run(self, sql: str, args: tuple = ()) -> sqlite3.Cursor:
        with self._lock:
            return self._db.execute(sql, args)

    def _rows(self, sql: str, args: tuple = ()) -> list[tuple]:
        with self._lock:  # fetched under the lock: the connection is shared by threads
            return self._db.execute(sql, args).fetchall()

    # --- whole tables, for export and import (Store) ---

    def _columns(self, table: str) -> list[str]:
        return [r[1] for r in self._rows(f"PRAGMA table_info({table})")]

    def has_table(self, name: str) -> bool:
        return bool(self._columns(name))

    def dump(self, names: Iterable[str]) -> Tables:
        out = {}
        for name in names:
            columns = self._columns(name)
            rows = self._rows(f"SELECT {', '.join(columns)} FROM {name} ORDER BY rowid")
            out[name] = [dict(zip(columns, row, strict=True)) for row in rows]
        return out

    def load(self, tables: Tables) -> None:
        with self.transaction():
            for name in reversed(tables):
                self._run(f"DELETE FROM {name}")
            for name, rows in tables.items():
                columns = self._columns(name)
                marks = ", ".join("?" * len(columns))
                sql = f"INSERT INTO {name} ({', '.join(columns)}) VALUES ({marks})"
                for row in rows:
                    if row.keys() != set(columns):
                        raise ValueError(f"a row of {name} has other columns than expected")
                    self._run(sql, tuple(row[c] for c in columns))

    # --- notes, cards, progress (Store) ---

    def notes(self) -> list[NoteRow]:
        return [NoteRow(*r) for r in self._rows(f"SELECT {_NOTE} FROM note ORDER BY id")]

    def note_by_path(self, path: str) -> NoteRow | None:
        rows = self._rows(
            f"SELECT {_NOTE} FROM note WHERE path = ? ORDER BY status = 'deleted', id DESC",
            (path,),
        )
        return NoteRow(*rows[0]) if rows else None

    def save_note(self, note: NoteRow) -> NoteRow:
        values = (note.path, note.status, note.git_blob_hash, note.content_hash)
        values += (note.last_commit, note.title, note.course)
        with self._lock:
            if note.id is None:
                cur = self._run(
                    "INSERT INTO note (path, status, git_blob_hash, content_hash, last_commit,"
                    " title, course) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    values,
                )
                return NoteRow(cur.lastrowid, *values)
            self._run(
                "UPDATE note SET path = ?, status = ?, git_blob_hash = ?, content_hash = ?,"
                " last_commit = ?, title = ?, course = ? WHERE id = ?",
                (*values, note.id),
            )
            return note

    def cards(self, note_id: int) -> list[CardRow]:
        rows = self._rows(
            f"SELECT {_CARD} FROM card WHERE note_id = ? ORDER BY position, id", (note_id,)
        )
        return [_card(r) for r in rows]

    def save_card(self, card: CardRow) -> None:
        self._run(
            f"INSERT INTO card ({_CARD}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (id)"
            " DO UPDATE SET (note_id, heading, text, content_hash, words, sections, position,"
            " status) = (excluded.note_id, excluded.heading, excluded.text,"
            " excluded.content_hash, excluded.words, excluded.sections, excluded.position,"
            " excluded.status)",
            (
                card.id,
                card.note_id,
                json.dumps(list(card.heading), ensure_ascii=False),
                card.text,
                card.content_hash,
                card.words,
                json.dumps(list(card.sections)),
                card.position,
                card.status,
            ),
        )

    def questions(self, note_id: int) -> list[QuestionRow]:
        rows = self._rows(
            f"SELECT {_QUESTION} FROM question WHERE note_id = ? ORDER BY rowid", (note_id,)
        )
        return [_question(r) for r in rows]

    def question(self, question_id: str) -> QuestionRow | None:
        rows = self._rows(f"SELECT {_QUESTION} FROM question WHERE id = ?", (question_id,))
        return _question(rows[0]) if rows else None

    def save_question(self, question: QuestionRow) -> None:
        q = question
        values = (q.id, q.note_id, json.dumps(list(q.card_ids)), q.type, q.prompt, q.options)
        values += (q.correct, q.explanation, q.rubric, q.language, q.generated_by)
        values += (q.source_commit, q.card_hashes, q.status, q.origin)
        updates = ", ".join(f"{c} = excluded.{c}" for c in _QUESTION.split(", ")[1:])
        self._run(
            f"INSERT INTO question ({_QUESTION}) VALUES ({', '.join('?' * len(values))})"
            f" ON CONFLICT (id) DO UPDATE SET {updates}",
            values,
        )

    def review_state(self, card_id: str) -> ReviewState | None:
        rows = self._rows(f"SELECT {_REVIEW} FROM review_state WHERE card_id = ?", (card_id,))
        return ReviewState(*rows[0]) if rows else None

    def save_review_state(self, state: ReviewState) -> None:
        self._run(
            f"INSERT INTO review_state ({_REVIEW}) VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT"
            " (card_id) DO UPDATE SET (due, stability, difficulty, reps, lapses, last_review)"
            " = (excluded.due, excluded.stability, excluded.difficulty, excluded.reps,"
            " excluded.lapses, excluded.last_review)",
            (
                state.card_id,
                state.due,
                state.stability,
                state.difficulty,
                state.reps,
                state.lapses,
                state.last_review,
            ),
        )

    def note_issues(self) -> list[NoteIssueRow]:
        rows = self._rows(f"SELECT {_ISSUE} FROM note_issue ORDER BY id")
        return [NoteIssueRow(*r[:-1], reopened=bool(r[-1])) for r in rows]

    def save_note_issue(self, issue: NoteIssueRow) -> NoteIssueRow:
        values = (issue.note_path, issue.line, issue.quote, issue.kind, issue.suggestion)
        values += (issue.status, issue.found_at_commit, issue.line_text)
        values += (issue.last_seen_commit, issue.notified_at, issue.reopened)
        with self._lock:
            if issue.id is None:
                cur = self._run(
                    f"INSERT INTO note_issue ({_ISSUE.removeprefix('id, ')})"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    values,
                )
                return NoteIssueRow(cur.lastrowid, *values)
            self._run(
                "UPDATE note_issue SET note_path = ?, line = ?, quote = ?, kind = ?,"
                " suggestion = ?, status = ?, found_at_commit = ?, line_text = ?,"
                " last_seen_commit = ?, notified_at = ?, reopened = ? WHERE id = ?",
                (*values, issue.id),
            )
            return issue

    def mark_issues_notified(self, ids: list[int], at: str) -> None:
        """Only this column: the owner may be deciding on the same issues right now."""
        with self.transaction():
            for issue_id in ids:
                self._run("UPDATE note_issue SET notified_at = ? WHERE id = ?", (at, issue_id))

    def delete_note_issues(self, note_path: str) -> None:
        self._run("DELETE FROM note_issue WHERE note_path = ?", (note_path,))

    def note_checks(self) -> list[NoteCheckRow]:
        rows = self._rows(
            "SELECT note_path, content_hash, checked_commit FROM note_check ORDER BY note_path"
        )
        return [NoteCheckRow(*r) for r in rows]

    def save_note_check(self, check: NoteCheckRow) -> None:
        self._run(
            "INSERT OR REPLACE INTO note_check (note_path, content_hash, checked_commit)"
            " VALUES (?, ?, ?)",
            (check.note_path, check.content_hash, check.checked_commit),
        )

    def delete_note_check(self, note_path: str) -> None:
        self._run("DELETE FROM note_check WHERE note_path = ?", (note_path,))

    def setting(self, key: str) -> str | None:
        rows = self._rows("SELECT value FROM settings WHERE key = ?", (key,))
        return rows[0][0] if rows else None

    def set_setting(self, key: str, value: str) -> None:
        self._run(
            "INSERT INTO settings (key, value) VALUES (?, ?)"
            " ON CONFLICT (key) DO UPDATE SET value = excluded.value",
            (key, value),
        )

    def sync_value(self, key: str) -> str | None:
        rows = self._rows("SELECT value FROM sync_state WHERE key = ?", (key,))
        return rows[0][0] if rows else None

    def set_sync_value(self, key: str, value: str) -> None:
        self._run(
            "INSERT INTO sync_state (key, value) VALUES (?, ?)"
            " ON CONFLICT (key) DO UPDATE SET value = excluded.value",
            (key, value),
        )

    # --- the day, the quiz, web tokens (Store) ---

    def daily_session(self, date: str) -> DailySessionRow | None:
        rows = self._rows(
            "SELECT date, shown_card_ids, read_at, quiz_id, sent_at FROM daily_session"
            " WHERE date = ?",
            (date,),
        )
        if not rows:
            return None
        day, card_ids, read_at, quiz_id, sent_at = rows[0]
        return DailySessionRow(day, tuple(json.loads(card_ids)), read_at, quiz_id, sent_at)

    def save_daily_session(self, session: DailySessionRow) -> None:
        s = session
        self._run(
            "INSERT INTO daily_session (date, shown_card_ids, read_at, quiz_id, sent_at)"
            " VALUES (?, ?, ?, ?, ?) ON CONFLICT (date) DO UPDATE SET (shown_card_ids, read_at,"
            " quiz_id, sent_at) = (excluded.shown_card_ids, excluded.read_at, excluded.quiz_id,"
            " excluded.sent_at)",
            (s.date, json.dumps(list(s.shown_card_ids)), s.read_at, s.quiz_id, s.sent_at),
        )

    def quiz(self, quiz_id: int) -> QuizRow | None:
        rows = self._rows(
            "SELECT id, date, question_ids, status FROM quiz WHERE id = ?", (quiz_id,)
        )
        return _quiz(rows[0]) if rows else None

    def quizzes(self) -> list[QuizRow]:
        rows = self._rows("SELECT id, date, question_ids, status FROM quiz ORDER BY date, id")
        return [_quiz(r) for r in rows]

    def save_quiz(self, quiz: QuizRow) -> QuizRow:
        values = (quiz.date, json.dumps(list(quiz.question_ids)), quiz.status)
        with self._lock:
            if quiz.id is None:
                cur = self._run(
                    "INSERT INTO quiz (date, question_ids, status) VALUES (?, ?, ?)", values
                )
                return QuizRow(cur.lastrowid, quiz.date, quiz.question_ids, quiz.status)
            self._run(
                "UPDATE quiz SET date = ?, question_ids = ?, status = ? WHERE id = ?",
                (*values, quiz.id),
            )
            return quiz

    def answers(self, quiz_id: int | None = None) -> list[AnswerRow]:
        rows = self._rows(
            f"SELECT {_ANSWER} FROM answer WHERE ? IS NULL OR quiz_id = ? ORDER BY rowid",
            (quiz_id, quiz_id),
        )
        return [AnswerRow(*r) for r in rows]

    def save_answer(self, answer: AnswerRow) -> bool:
        a = answer
        values = (a.quiz_id, a.question_id, a.given, a.score, a.answered_at, a.feedback)
        cur = self._run(
            f"INSERT INTO answer ({_ANSWER}) VALUES (?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT (quiz_id, question_id) DO NOTHING",
            (*values, a.graded_by),
        )
        return cur.rowcount == 1

    def set_grade(
        self, quiz_id: int, question_id: str, score: float, feedback: str, graded_by: str
    ) -> bool:
        cur = self._run(
            "UPDATE answer SET score = ?, feedback = ?, graded_by = ?"
            " WHERE quiz_id = ? AND question_id = ? AND score IS NULL",
            (score, feedback, graded_by, quiz_id, question_id),
        )
        return cur.rowcount == 1

    def web_token(self, token_hash: str) -> WebTokenRow | None:
        rows = self._rows(
            "SELECT token_hash, created_at, expires_at, revoked FROM web_token"
            " WHERE token_hash = ?",
            (token_hash,),
        )
        if not rows:
            return None
        digest, created, expires, revoked = rows[0]
        return WebTokenRow(digest, created, expires, bool(revoked))

    def save_web_token(self, token: WebTokenRow) -> None:
        self._run(
            "INSERT INTO web_token (token_hash, created_at, expires_at, revoked)"
            " VALUES (?, ?, ?, ?) ON CONFLICT (token_hash) DO UPDATE SET (expires_at, revoked)"
            " = (excluded.expires_at, excluded.revoked)",
            (token.token_hash, token.created_at, token.expires_at, int(token.revoked)),
        )

    def revoke_web_tokens(self) -> int:
        return self._run("UPDATE web_token SET revoked = 1 WHERE revoked = 0").rowcount

    # --- AI usage (UsageStore) ---

    def add(self, row: UsageRow) -> None:
        self._outside_transaction()
        self._run(
            "INSERT INTO ai_usage (date, purpose, model, tokens_in, tokens_out, cost)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (
                row.date.isoformat(),
                row.purpose,
                row.model,
                row.tokens_in,
                row.tokens_out,
                str(row.cost),
            ),
        )

    def spent(self, month: str) -> Decimal:
        self._outside_transaction()
        # Summed as Decimal in Python: SQLite's SUM would go through float.
        start = date.fromisoformat(f"{month}-01")
        end = date(start.year + start.month // 12, start.month % 12 + 1, 1)
        rows = self._rows(
            "SELECT cost FROM ai_usage WHERE date >= ? AND date < ?",
            (start.isoformat(), end.isoformat()),
        )
        return sum((Decimal(c) for (c,) in rows), Decimal(0))

    def usage_rows(self) -> list[UsageRow]:
        rows = self._rows(
            "SELECT date, purpose, model, tokens_in, tokens_out, cost FROM ai_usage ORDER BY id"
        )
        return [
            UsageRow(date.fromisoformat(d), p, m, i, o, Decimal(c)) for d, p, m, i, o, c in rows
        ]

    def notices(self) -> list[Notice]:
        rows = self._rows("SELECT kind, month, text FROM notice ORDER BY created_at, rowid")
        return [Notice(*r) for r in rows]

    def unsent_notices(self) -> list[Notice]:
        rows = self._rows(
            "SELECT kind, month, text FROM notice WHERE sent_at IS NULL ORDER BY created_at, rowid"
        )
        return [Notice(*r) for r in rows]

    def mark_notice_sent(self, notice: Notice, when: str) -> None:
        self._run(
            "UPDATE notice SET sent_at = ? WHERE kind = ? AND month = ?",
            (when, notice.kind, notice.month),
        )

    def add_notice(self, notice: Notice) -> bool:
        self._outside_transaction()
        now = datetime.now(UTC).isoformat(timespec="seconds")
        cur = self._run(
            "INSERT INTO notice (kind, month, text, created_at) VALUES (?, ?, ?, ?)"
            " ON CONFLICT (kind, month) DO NOTHING",
            (notice.kind, notice.month, notice.text, now),
        )  # ON CONFLICT DO NOTHING only skips the (kind, month) duplicate, not bad rows
        return cur.rowcount == 1


_NOTE = "id, path, status, git_blob_hash, content_hash, last_commit, title, course"
_CARD = "id, note_id, heading, text, content_hash, words, sections, position, status"
_QUESTION = (
    "id, note_id, card_ids, type, prompt, options, correct, explanation, rubric, language,"
    " generated_by, source_commit, card_hashes, status, origin"
)
_ISSUE = (
    "id, note_path, line, quote, kind, suggestion, status, found_at_commit, line_text,"
    " last_seen_commit, notified_at, reopened"
)
_ANSWER = "quiz_id, question_id, given, score, answered_at, feedback, graded_by"
_REVIEW = "card_id, due, stability, difficulty, reps, lapses, last_review"


def _question(row: tuple) -> QuestionRow:
    return QuestionRow(row[0], row[1], tuple(json.loads(row[2])), *row[3:])


def _quiz(row: tuple) -> QuizRow:
    quiz_id, day, question_ids, status = row
    return QuizRow(quiz_id, day, tuple(json.loads(question_ids)), status)


def _card(row: tuple) -> CardRow:
    cid, note_id, heading, text, content_hash, words, sections, position, status = row
    heading_t, sections_t = tuple(json.loads(heading)), tuple(json.loads(sections))
    return CardRow(cid, note_id, heading_t, text, content_hash, words, sections_t, position, status)

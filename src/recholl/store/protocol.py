"""What the rest of the app may ask of storage (design §3). `sqlite.SqliteStore` implements
it; sync (M4a-2) and the daily session (M4b) depend only on this."""

from collections.abc import Iterable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Literal, Protocol

from recholl.ai.usage import Notice

NoteStatus = Literal["active", "ignored", "deleted"]
CardStatus = Literal["active", "gone"]
QuestionStatus = Literal["active", "stale", "retired"]
Tables = dict[str, list[dict]]  # table → rows as {column: value}
QuestionOrigin = Literal["repo", "server"]  # imported from .recholl/, or written by the server


@dataclass(frozen=True)
class NoteRow:
    id: int | None  # None until stored; then the note's identity across renames
    path: str
    status: NoteStatus
    git_blob_hash: str | None = None
    content_hash: str | None = None
    last_commit: str | None = None
    title: str | None = None
    course: str | None = None


@dataclass(frozen=True)
class CardRow:
    id: str
    note_id: int
    heading: tuple[str, ...]
    text: str
    content_hash: str
    words: int
    sections: tuple[str, ...]
    position: int = 0  # order within the note
    status: CardStatus = "active"


@dataclass(frozen=True)
class QuestionRow:
    """A question as in a `.recholl/` file. Lists and maps are JSON text."""

    id: str
    note_id: int
    card_ids: tuple[str, ...]
    type: Literal["choice", "open"]
    prompt: str
    options: str | None  # JSON list (choice)
    correct: str
    explanation: str
    rubric: str | None  # JSON list (open)
    language: str
    generated_by: str
    source_commit: str
    card_hashes: str  # JSON map
    status: QuestionStatus
    origin: QuestionOrigin = "repo"


@dataclass(frozen=True)
class ReviewState:
    card_id: str
    due: str | None = None  # ISO 8601 UTC
    stability: float | None = None
    difficulty: float | None = None
    reps: int = 0
    lapses: int = 0
    last_review: str | None = None


@dataclass(frozen=True)
class NoteIssueRow:  # design §3 NoteIssue; rows are created by M7
    id: int | None
    note_path: str
    line: int | None
    quote: str
    kind: Literal["fact", "code", "typo", "broken_char"]
    suggestion: str | None
    status: Literal["open", "fixed", "dismissed"]
    found_at_commit: str | None = None
    line_text: str | None = None  # the whole line, with its indentation
    last_seen_commit: str | None = None  # None: a newer check no longer reports it
    notified_at: str | None = None  # None: the owner hasn't been told yet
    reopened: bool = False  # was fixed, but is still there


@dataclass(frozen=True)
class NoteCheckRow:
    """The version of a note that was last checked for errors."""

    note_path: str
    content_hash: str
    checked_commit: str


@dataclass(frozen=True)
class QuizRow:
    id: int | None  # None until stored
    date: str  # YYYY-MM-DD in the owner's time zone
    question_ids: tuple[str, ...]
    status: Literal["new", "in_progress", "submitted"] = "new"


@dataclass(frozen=True)
class DailySessionRow:
    date: str  # YYYY-MM-DD in the owner's time zone
    shown_card_ids: tuple[str, ...]
    read_at: str | None = None  # ISO 8601 UTC
    quiz_id: int | None = None
    sent_at: str | None = None  # ISO 8601 UTC: the reminder went out


@dataclass(frozen=True)
class AnswerRow:
    quiz_id: int
    question_id: str
    given: str
    score: float | None  # None = pending
    answered_at: str
    feedback: str | None = None
    graded_by: str | None = None


@dataclass(frozen=True)
class WebTokenRow:
    token_hash: str  # sha256 hex; the token itself is never stored
    created_at: str  # ISO 8601 UTC, as is expires_at
    expires_at: str
    revoked: bool = False


class Store(Protocol):
    def transaction(self) -> AbstractContextManager[None]:
        """All writes inside commit together or not at all. Never `await` or call the AI
        inside one: AI spending must commit on its own, so the usage methods refuse to run
        inside a transaction."""

    @property
    def version(self) -> int:
        """The database version: the number of the last migration."""

    def dump(self, names: Iterable[str]) -> Tables:
        """These tables' rows as stored, in the order they were added."""

    def load(self, tables: Tables) -> None:
        """Replace the rows of these tables, given parents first. All or nothing."""

    def notes(self) -> list[NoteRow]: ...

    def note_by_path(self, path: str) -> NoteRow | None:
        """The live (not deleted) note at `path`, else the most recent deleted one."""

    def save_note(self, note: NoteRow) -> NoteRow:
        """Insert (id None) or update by id; returns the row with its id."""

    def cards(self, note_id: int) -> list[CardRow]: ...

    def save_card(self, card: CardRow) -> None: ...

    def questions(self, note_id: int) -> list[QuestionRow]: ...

    def question(self, question_id: str) -> QuestionRow | None:
        """Any status: a retired question keeps its row, so an old answer can be shown."""

    def save_question(self, question: QuestionRow) -> None: ...

    def review_state(self, card_id: str) -> ReviewState | None: ...

    def save_review_state(self, state: ReviewState) -> None: ...

    def note_issues(self) -> list[NoteIssueRow]: ...

    def save_note_issue(self, issue: NoteIssueRow) -> NoteIssueRow: ...

    def mark_issues_notified(self, ids: list[int], at: str) -> None: ...

    def delete_note_issues(self, note_path: str) -> None: ...

    def note_checks(self) -> list[NoteCheckRow]: ...

    def save_note_check(self, check: NoteCheckRow) -> None: ...

    def delete_note_check(self, note_path: str) -> None: ...

    def setting(self, key: str) -> str | None:
        """An owner setting (§3 Settings) as stored, or None for the default."""

    def set_setting(self, key: str, value: str) -> None: ...

    def sync_value(self, key: str) -> str | None: ...

    def set_sync_value(self, key: str, value: str) -> None: ...

    def daily_session(self, date: str) -> DailySessionRow | None: ...

    def save_daily_session(self, session: DailySessionRow) -> None: ...

    def quiz(self, quiz_id: int) -> QuizRow | None: ...

    def save_quiz(self, quiz: QuizRow) -> QuizRow:
        """Insert (id None) or update by id; returns the row with its id."""

    def quizzes(self) -> list[QuizRow]:
        """Oldest first."""

    def answers(self, quiz_id: int | None = None) -> list[AnswerRow]:
        """All answers, or those of one quiz, in the order they were given."""

    def save_answer(self, answer: AnswerRow) -> bool:
        """Insert unless the quiz already has an answer to that question. True if stored."""

    def set_grade(
        self, quiz_id: int, question_id: str, score: float, feedback: str, graded_by: str
    ) -> bool:
        """Grade a pending answer. False (and no change) if it already has a score."""

    def notices(self) -> list[Notice]: ...

    def unsent_notices(self) -> list[Notice]:
        """Owner notices (e.g. budget reached) not yet delivered."""

    def mark_notice_sent(self, notice: Notice, when: str) -> None: ...

    def web_token(self, token_hash: str) -> WebTokenRow | None: ...

    def save_web_token(self, token: WebTokenRow) -> None: ...

    def revoke_web_tokens(self) -> int:
        """Revoke every token not revoked yet; returns how many."""
        ...

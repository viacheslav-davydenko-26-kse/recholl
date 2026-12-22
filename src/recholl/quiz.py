"""Taking the day's quiz: start, answer, submit. No Telegram and no HTTP here, so a quiz
started in the bot can be finished on the web (M6).

The place in the quiz is never stored: it is the first question without an answer, so a
restart loses nothing. A choice is scored when it is given, and its review is written in the
same transaction; an open answer is stored with no score until it is graded (owner, M5b)."""

import json
import logging
import random
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Literal

from recholl.ai.adapter import Adapter, AiError, BudgetExceeded
from recholl.grading import GradingInput, grade
from recholl.srs.day import selectable_cards
from recholl.srs.review import GOOD_AT, HARD_AT, record_answer
from recholl.store.protocol import AnswerRow, QuestionRow, QuizRow, Store

log = logging.getLogger(__name__)
# Quizzes being graded now, or claimed for a grading still to start: when it was claimed
# (monotonic). A claim older than STALE_AFTER is free again, so a grading that never ran
# (a lost background task) can't block the quiz until a restart.
_grading: dict[int, float] = {}
_failures: dict[int, str] = {}  # the last grading round's failure, per quiz (memory only)
_grading_lock = threading.Lock()
STALE_AFTER = 15 * 60.0  # seconds; a round of a few AI calls with retries takes far less
Mark = Literal["right", "partial", "wrong", "pending"]


@dataclass(frozen=True)
class Item:
    number: int  # place in the stored quiz; it never changes
    question: QuestionRow
    answer: AnswerRow | None

    @property
    def to_grade(self) -> bool:
        """An open answer without a score. An ignored note's question has no text left, so it
        can't be graded (and nothing of it is sent)."""
        pending = self.answer is not None and self.answer.score is None
        return pending and self.question.type == "open" and bool(self.question.prompt)


@dataclass(frozen=True)
class Quiz:
    row: QuizRow
    items: list[Item]  # answered, or (until submitted) still possible to ask

    @property
    def next(self) -> Item | None:
        return next((i for i in self.items if i.answer is None), None)

    @property
    def answered(self) -> int:
        return sum(i.answer is not None for i in self.items)


@dataclass(frozen=True)
class Started:
    status: Literal["open", "submitted", "expired", "empty", "unknown"]
    closed: tuple[int, ...] = ()  # older unfinished quizzes this start has submitted


@dataclass(frozen=True)
class Grading:
    graded: tuple[str, ...] = ()  # question IDs graded by this call
    failure: Literal["budget", "error", "busy"] | None = None


def shown_options(day: str, question: QuestionRow) -> list[str]:
    """The options in the order to show them: the same for a question all day, everywhere.
    As written, the right one tends to come first."""
    options = json.loads(question.options or "[]")
    random.Random(f"{day}#{question.id}").shuffle(options)
    return options


def load(store: Store, quiz_id: int) -> Quiz | None:
    """An unanswered question that was removed, ignored or made stale is left out. An answer
    already given stays, whatever happened to its question."""
    with store.transaction():
        row = store.quiz(quiz_id)
        if row is None:
            return None
        cards = {c.id for c in selectable_cards(store)}
        answers = {a.question_id: a for a in store.answers(quiz_id)}
        items = []
        for number, question_id in enumerate(row.question_ids):
            question, answer = store.question(question_id), answers.get(question_id)
            if question is None:
                continue
            askable = question.status == "active" and set(question.card_ids) <= cards
            if answer or (askable and row.status != "submitted"):
                items.append(Item(number, question, answer))
        return Quiz(row, items)


def to_ask(store: Store, quiz_id: int) -> int:
    """How many questions are left to answer; 0 if the quiz is over or can't be started."""
    quiz = load(store, quiz_id)
    if quiz is None or (quiz.row.status == "new" and store.quizzes()[-1].id != quiz_id):
        return 0
    return len(quiz.items) - quiz.answered


def start(store: Store, quiz_id: int) -> Started:
    """Start or continue. Only the newest quiz can be started, so missed days don't pile up;
    starting it submits any older unfinished one."""
    with store.transaction():
        quiz = load(store, quiz_id)
        if quiz is None:
            return Started("unknown")
        if quiz.row.status != "new":
            return Started("submitted" if quiz.row.status == "submitted" else "open")
        quizzes = store.quizzes()
        if quizzes[-1].id != quiz_id:
            return Started("expired")
        if quiz.next is None:
            return Started("empty")
        older = [q for q in quizzes if q.status == "in_progress"]
        for row in older:
            store.save_quiz(replace(row, status="submitted"))
        store.save_quiz(replace(quiz.row, status="in_progress"))
        return Started("open", tuple(q.id for q in older if q.id is not None))


def answer(
    store: Store, quiz_id: int, question_id: str, given: str, now: datetime
) -> Literal["saved", "already", "closed", "changed"]:
    """Store one answer, once. `given` is the option's text (choice) or the owner's text.
    `changed`: the question can't be asked any more, or no longer has that option."""
    if not given.strip():
        raise ValueError("an answer can't be empty")
    with store.transaction():
        quiz = load(store, quiz_id)
        if quiz is None:
            return "closed"
        item = next((i for i in quiz.items if i.question.id == question_id), None)
        if item is not None and item.answer is not None:
            return "already"
        if quiz.row.status != "in_progress":
            return "closed"
        if item is None:
            return "changed"
        question = item.question
        at = now.astimezone(UTC).isoformat(timespec="seconds")
        row = AnswerRow(quiz_id, question_id, given, None, at)
        if question.type == "choice":
            if given not in json.loads(question.options or "[]"):
                return "changed"
            row = replace(row, score=float(given == question.correct), graded_by="choice")
        if not store.save_answer(row):
            return "already"
        if row.score is not None:
            record_answer(store, list(question.card_ids), row.score, now)
        return "saved"


def submit(store: Store, quiz_id: int) -> Literal["submitted", "already", "unfinished", "unknown"]:
    """Close the quiz. Only the first call gets `submitted`."""
    with store.transaction():
        quiz = load(store, quiz_id)
        if quiz is None:
            return "unknown"
        if quiz.row.status == "submitted":
            return "already"
        if quiz.row.status == "new" or quiz.next is not None:
            return "unfinished"
        store.save_quiz(replace(quiz.row, status="submitted"))
        return "submitted"


def _held(quiz_id: int) -> bool:
    """Call with `_grading_lock` held."""
    since = _grading.get(quiz_id)
    return since is not None and time.monotonic() - since < STALE_AFTER


def reserve_grading(quiz_id: int) -> bool:
    """Claim the quiz's grading now, for a `grade_pending(..., reserved=True)` that runs
    later: `is_grading` is true from this moment. False if someone has it already."""
    with _grading_lock:
        if _held(quiz_id):
            return False
        _grading[quiz_id] = time.monotonic()
        return True


def last_failure(quiz_id: int) -> Literal["budget", "error"] | None:
    """Why the last grading round left answers ungraded, until the next round starts."""
    with _grading_lock:
        return _failures.get(quiz_id)  # type: ignore[return-value]


def grade_pending(
    store: Store,
    adapter: Adapter,
    quiz_id: int,
    clock: Callable[[], datetime],
    reserved: bool = False,
) -> Grading:
    """Grade a submitted quiz's open answers with the AI. Blocks: run it in a thread. One
    quiz is graded by one caller at a time, so a repeated tap makes no second paid call. What
    can't be graded keeps `score` null, for a later try. `reserved`: the caller already
    holds `reserve_grading`."""
    if not reserved and not reserve_grading(quiz_id):
        return Grading(failure="busy")
    with _grading_lock:
        _grading[quiz_id] = time.monotonic()  # the round starts now
        _failures.pop(quiz_id, None)
    done = Grading(failure="error")  # kept if the round raises
    try:
        done = _grade_pending(store, adapter, quiz_id, clock)
        return done
    finally:
        with _grading_lock:
            _grading.pop(quiz_id, None)
            if done.failure in ("budget", "error"):
                _failures[quiz_id] = done.failure


def is_grading(quiz_id: int) -> bool:
    """Whether `grade_pending` is running for this quiz now (the web page polls this)."""
    with _grading_lock:
        return _held(quiz_id)


def startable(store: Store, row: QuizRow) -> bool:
    """`start` would open it: in progress, or new and the newest quiz."""
    if row.status == "in_progress":
        return True
    return row.status == "new" and store.quizzes()[-1].id == row.id


def mark(score: float | None) -> Mark:
    if score is None:
        return "pending"
    return "right" if score >= GOOD_AT else "partial" if score >= HARD_AT else "wrong"


def choice_right(quiz: Quiz) -> tuple[int, int]:
    """(choice questions answered right, choice questions answered)."""
    choice = [i for i in quiz.items if i.answer is not None and i.question.type == "choice"]
    return sum(i.answer.score == 1 for i in choice), len(choice)


def _grade_pending(
    store: Store, adapter: Adapter, quiz_id: int, clock: Callable[[], datetime]
) -> Grading:
    quiz = load(store, quiz_id)
    if quiz is None or quiz.row.status != "submitted":
        return Grading()
    graded: list[str] = []
    failure: Literal["budget", "error"] | None = None
    for item in quiz.items:
        question = store.question(item.question.id)  # a sync may have wiped it meanwhile
        now = next((a for a in store.answers(quiz_id) if a.question_id == item.question.id), None)
        if question is None or not replace(item, question=question, answer=now).to_grade:
            continue  # or the owner's agent graded it: don't pay for it
        try:
            if _grade_one(store, adapter, quiz_id, question, item.answer.given, clock):
                graded.append(question.id)
        except BudgetExceeded:
            failure = "budget"
            break
        except AiError as exc:
            log.warning("an open answer could not be graded: %s", exc)
            failure = "error"
        except Exception:  # one odd answer must not hide or block the others' grades
            log.exception("an open answer could not be graded")
            failure = "error"
    return Grading(tuple(graded), failure)


def rubric_of(question: QuestionRow) -> list[dict]:
    return json.loads(question.rubric or "[]")


def waiting(store: Store) -> list[tuple[int, QuestionRow, AnswerRow]]:
    """Open answers of submitted quizzes without a score, oldest first, for the owner's agent.
    Those the AI is grading right now are left out."""
    out = []
    for a in store.answers():
        if a.score is not None or is_grading(a.quiz_id):
            continue
        row, question = store.quiz(a.quiz_id), store.question(a.question_id)
        if row and question and row.status == "submitted" and Item(0, question, a).to_grade:
            out.append((a.quiz_id, question, a))
    return out


def save_agent_grade(
    store: Store, quiz_id: int, question_id: str, score: float, feedback: str, by: str, at: datetime
) -> bool:
    """A grade from the owner's agent. False (and no change) if that answer isn't waiting."""
    with store.transaction():
        row, question = store.quiz(quiz_id), store.question(question_id)
        given = next((a for a in store.answers(quiz_id) if a.question_id == question_id), None)
        if row is None or question is None or row.status != "submitted":
            return False
        if not Item(0, question, given).to_grade:
            return False
        return _save_grade(store, quiz_id, question, score, feedback, by, at)


def _save_grade(
    store: Store, quiz_id: int, question: QuestionRow, score: float, feedback: str, by: str,
    at: datetime,
) -> bool:  # fmt: skip
    """The score and its review, together and once. Call it inside a transaction."""
    if not store.set_grade(quiz_id, question.id, score, feedback, by):
        return False
    record_answer(store, list(question.card_ids), score, at)
    return True


def _grade_one(
    store: Store,
    adapter: Adapter,
    quiz_id: int,
    question: QuestionRow,
    given: str,
    clock: Callable[[], datetime],
) -> bool:
    rubric = tuple((r["points"], r["criterion"]) for r in rubric_of(question))
    case = GradingInput(question.prompt, question.correct, rubric, question.language)
    done = grade(adapter, case, given)  # never inside a transaction
    with store.transaction():  # the score and its review, together and once
        now = store.question(question.id)
        # If its note was ignored during the call, the feedback about it isn't kept.
        feedback = done.feedback if now and now.prompt else ""
        by = adapter.model
        return _save_grade(store, quiz_id, question, done.score, feedback, by, clock())

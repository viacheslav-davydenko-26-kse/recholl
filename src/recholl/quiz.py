"""Taking the day's quiz: start, answer, submit. No Telegram and no HTTP here, so a quiz
started in the bot can be finished on the web (M6).

The place in the quiz is never stored: it is the first question without an answer, so a
restart loses nothing. A choice is scored when it is given, and its review is written in the
same transaction; an open answer is stored with no score until it is graded (owner, M5b)."""

import json
import logging
import random
import threading
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Literal

from recholl.ai.adapter import Adapter, AiError, BudgetExceeded
from recholl.grading import GradingInput, grade
from recholl.srs.day import selectable_cards
from recholl.srs.review import record_answer
from recholl.store.protocol import AnswerRow, QuestionRow, QuizRow, Store

log = logging.getLogger(__name__)
_grading: set[int] = set()  # quizzes being graded now
_grading_lock = threading.Lock()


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


def reserve_grading(quiz_id: int) -> bool:
    """Claim the quiz's grading now, for a `grade_pending(..., reserved=True)` that runs
    later: `is_grading` is true from this moment. False if someone has it already."""
    with _grading_lock:
        if quiz_id in _grading:
            return False
        _grading.add(quiz_id)
        return True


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
    try:
        return _grade_pending(store, adapter, quiz_id, clock)
    finally:
        with _grading_lock:
            _grading.discard(quiz_id)


def is_grading(quiz_id: int) -> bool:
    """Whether `grade_pending` is running for this quiz now (the web page polls this)."""
    with _grading_lock:
        return quiz_id in _grading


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
        if question is None or not replace(item, question=question).to_grade:
            continue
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


def _grade_one(
    store: Store,
    adapter: Adapter,
    quiz_id: int,
    question: QuestionRow,
    given: str,
    clock: Callable[[], datetime],
) -> bool:
    rubric = tuple((r["points"], r["criterion"]) for r in json.loads(question.rubric or "[]"))
    case = GradingInput(question.prompt, question.correct, rubric, question.language)
    done = grade(adapter, case, given)  # never inside a transaction
    with store.transaction():  # the score and its review, together and once
        now = store.question(question.id)
        # If its note was ignored during the call, the feedback about it isn't kept.
        feedback = done.feedback if now and now.prompt else ""
        if not store.set_grade(quiz_id, question.id, done.score, feedback, adapter.model):
            return False
        record_answer(store, list(question.card_ids), done.score, clock())
        return True

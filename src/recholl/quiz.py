"""Taking the day's quiz: start, answer, submit. No Telegram and no HTTP here, so a quiz
started in the bot can be finished on the web (M6).

The place in the quiz is never stored: it is the first question without an answer, so a
restart loses nothing. A choice is scored when it is given, and its review is written in the
same transaction; an open answer is stored with no score until it is graded (owner, M5b)."""

import json
import random
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Literal

from recholl.srs.day import selectable_cards
from recholl.srs.review import record_answer
from recholl.store.protocol import AnswerRow, QuestionRow, QuizRow, Store


@dataclass(frozen=True)
class Item:
    number: int  # place in the stored quiz; it never changes
    question: QuestionRow
    answer: AnswerRow | None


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

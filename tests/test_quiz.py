"""M5b: taking a quiz, without Telegram."""

import threading
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

import pytest
from test_srs import DAY1, MORNING, seed_store

from recholl import daily, quiz
from recholl.ai.usage import UsageRow
from recholl.store.protocol import AnswerRow
from recholl.store.sqlite import SqliteStore


@pytest.fixture
def store(tmp_path: Path) -> SqliteStore:
    return seed_store(tmp_path / "db.sqlite3")


def new_quiz(store: SqliteStore, day: date = DAY1) -> int:
    session = daily.get_or_create_session(store, day)
    daily.mark_session_read(store, day, MORNING)
    return session.row.quiz_id


def reply(store: SqliteStore, quiz_id: int, right: bool = True) -> str:
    """Answer the next question; returns its ID."""
    item = quiz.load(store, quiz_id).next
    given = "my text" if item.question.type == "open" else "a" if right else "b"
    assert quiz.answer(store, quiz_id, item.question.id, given, MORNING) == "saved"
    return item.question.id


def reps(store: SqliteStore) -> int:
    return sum(r[0] for r in store._rows("SELECT reps FROM review_state"))


def test_a_whole_quiz(store: SqliteStore) -> None:
    qid = new_quiz(store)
    assert quiz.start(store, qid) == quiz.Started("open")
    asked = [reply(store, qid, right=n % 2 == 0) for n in range(10)]
    assert tuple(asked) == store.quiz(qid).question_ids
    assert quiz.submit(store, qid) == "submitted"
    for item in quiz.load(store, qid).items:
        choice = item.question.type == "choice"
        expected = float(item.answer.given == "a") if choice else None
        assert item.answer.score == expected
        assert item.answer.graded_by == ("choice" if choice else None)


def test_repeats_change_nothing(store: SqliteStore) -> None:
    qid = new_quiz(store)
    quiz.start(store, qid)
    today = set(store.daily_session(DAY1.isoformat()).shown_card_ids)
    while (item := quiz.load(store, qid).next) is not None:
        before = reps(store)
        reply(store, qid)
        read = item.question.type == "choice" and set(item.question.card_ids) <= today
        assert reps(store) == before + read  # one review, only for a card that was read
        assert quiz.answer(store, qid, item.question.id, "b", MORNING) == "already"
        assert reps(store) == before + read
    rows = store.answers(qid)
    assert len(rows) == 10 and "b" not in {r.given for r in rows}
    assert [quiz.submit(store, qid) for _ in range(2)] == ["submitted", "already"]
    assert quiz.start(store, qid).status == "submitted"


def test_two_threads_give_one_answer(store: SqliteStore) -> None:
    qid = new_quiz(store)
    quiz.start(store, qid)
    question, got = quiz.load(store, qid).next.question, []
    gate = threading.Barrier(2)

    def tap() -> None:
        gate.wait()
        got.append(quiz.answer(store, qid, question.id, "a", MORNING))

    threads = [threading.Thread(target=tap) for _ in range(2)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    assert sorted(got) == ["already", "saved"] and len(store.answers(qid)) == 1


def test_a_restart_keeps_the_place(store: SqliteStore, tmp_path: Path) -> None:
    qid = new_quiz(store)
    quiz.start(store, qid)
    for _ in range(3):
        reply(store, qid)
    again = quiz.load(SqliteStore(tmp_path / "db.sqlite3"), qid)
    assert again.answered == 3 and again.next.number == 3


def test_answers_need_a_started_quiz_and_submit_a_finished_one(store: SqliteStore) -> None:
    qid = new_quiz(store)
    first = store.quiz(qid).question_ids[0]
    assert quiz.answer(store, qid, first, "a", MORNING) == "closed"
    assert quiz.submit(store, qid) == "unfinished"
    quiz.start(store, qid)
    reply(store, qid)
    assert quiz.submit(store, qid) == "unfinished"
    assert quiz.start(store, 99).status == quiz.submit(store, 99) == "unknown"
    with pytest.raises(ValueError):
        quiz.answer(store, qid, first, "  ", MORNING)


def test_a_question_that_goes_stale_is_skipped_but_its_answer_stays(store: SqliteStore) -> None:
    qid = new_quiz(store)
    quiz.start(store, qid)
    answered = reply(store, qid)
    unanswered = quiz.load(store, qid).next.question
    for question_id in (answered, unanswered.id):
        store.save_question(replace(store.question(question_id), status="stale"))
    now = quiz.load(store, qid)
    assert len(now.items) == 9 and now.answered == 1 and now.next.question.id != unanswered.id
    assert quiz.answer(store, qid, unanswered.id, "a", MORNING) == "changed"


def test_an_option_that_is_gone_is_not_stored(store: SqliteStore) -> None:
    qid = new_quiz(store)
    quiz.start(store, qid)
    while (item := quiz.load(store, qid).next).question.type != "choice":
        reply(store, qid)
    assert quiz.answer(store, qid, item.question.id, "zzz", MORNING) == "changed"
    assert quiz.load(store, qid).next == item


def test_an_unfinished_quiz_closes_when_a_newer_one_starts(store: SqliteStore) -> None:
    old = new_quiz(store)
    quiz.start(store, old)
    reply(store, old)
    new = new_quiz(store, DAY1 + timedelta(days=1))
    reply(store, old)  # still open: the newer one hasn't been started
    assert quiz.start(store, new) == quiz.Started("open", (old,))
    closed = quiz.load(store, old)
    assert closed.row.status == "submitted" and closed.next is None and len(closed.items) == 2


def test_a_missed_quiz_cannot_be_started_later(store: SqliteStore) -> None:
    old = new_quiz(store)
    new_quiz(store, DAY1 + timedelta(days=1))
    assert quiz.start(store, old).status == "expired"
    assert store.quiz(old).status == "new"


def test_a_quiz_with_nothing_left_to_ask_is_not_started(store: SqliteStore) -> None:
    qid = new_quiz(store)
    for question_id in store.quiz(qid).question_ids:
        store.save_question(replace(store.question(question_id), status="retired"))
    assert quiz.start(store, qid).status == "empty" and store.quiz(qid).status == "new"


def test_options_are_shuffled_the_same_way_everywhere(store: SqliteStore) -> None:
    day = DAY1.isoformat()
    questions = [q for n in store.notes() for q in store.questions(n.id) if q.type == "choice"]
    orders = [quiz.shown_options(day, q) for q in questions]
    assert all(sorted(o) == ["a", "b", "c"] for o in orders)
    days = [(DAY1 + timedelta(days=n)).isoformat() for n in range(20)]
    firsts = [quiz.shown_options(d, q)[0] for d in days for q in questions]
    assert 0.28 < firsts.count("a") / len(firsts) < 0.39  # the right one is first 1 time in 3
    assert orders == [quiz.shown_options(day, q) for q in questions]
    for out in daily.today_out(store, MORNING).quiz:
        if out.type == "choice":
            assert out.options == quiz.shown_options(day, store.question(out.id))


def test_a_grade_is_set_once(store: SqliteStore) -> None:
    qid = new_quiz(store)
    question_id = store.quiz(qid).question_ids[0]
    row = AnswerRow(qid, question_id, "text", None, MORNING.isoformat())
    assert store.save_answer(row) and not store.save_answer(replace(row, given="other"))
    assert store.set_grade(qid, question_id, 0.5, "half", "model")
    assert not store.set_grade(qid, question_id, 1.0, "full", "model")
    assert store.answers(qid) == [replace(row, score=0.5, feedback="half", graded_by="model")]
    assert store.answers(qid + 1) == [] and store.answers() == store.answers(qid)


def test_a_paid_call_is_recorded_while_another_thread_writes(store: SqliteStore) -> None:
    """A sync in its own transaction must not make the guard lose a cost."""
    inside, finish, errors = threading.Event(), threading.Event(), []

    def sync() -> None:
        with store.transaction():
            inside.set()
            finish.wait(5)

    def record() -> None:
        try:
            store.add(UsageRow(DAY1, "grade", "m", 1, 1, 1))
        except RuntimeError as exc:
            errors.append(exc)

    writer, payer = threading.Thread(target=sync), threading.Thread(target=record)
    writer.start()
    inside.wait(5)
    payer.start()
    payer.join(0.2)
    finish.set()
    writer.join()
    payer.join()
    assert errors == [] and len(store.usage_rows()) == 1
    with store.transaction(), pytest.raises(RuntimeError):  # in the same thread: still refused
        store.spent("2026-12")


def test_a_question_on_a_removed_card_is_not_asked(store: SqliteStore) -> None:
    qid = new_quiz(store)
    quiz.start(store, qid)
    question = quiz.load(store, qid).next.question
    card = next(c for c in store.cards(question.note_id) if c.id == question.card_ids[0])
    store.save_card(replace(card, status="gone"))
    assert question.card_ids[0] not in {
        c for i in quiz.load(store, qid).items for c in i.question.card_ids
    }

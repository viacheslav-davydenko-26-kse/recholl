"""M4b: FSRS reviews and the daily session, on a store seeded directly."""

import json
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import fsrs
import pytest

from recholl.cli import main
from recholl.srs.day import MAX_DAY_WORDS, build_day
from recholl.srs.review import mark_read, rating, record_answer
from recholl.store.protocol import (
    AnswerRow,
    CardRow,
    NoteIssueRow,
    NoteRow,
    QuestionRow,
    QuizRow,
)
from recholl.store.sqlite import SqliteStore

DAY1 = date(2026, 12, 7)
MORNING = datetime(2026, 12, 7, 7, 0, tzinfo=UTC)  # 09:00 in Kyiv


def cid(n: int) -> str:
    return f"c_{n:016x}"


def seed_store(
    path: Path, notes: int = 4, cards: int = 5, words: int = 100, per_card=("choice",) * 3
) -> SqliteStore:
    """`notes` notes × `cards` cards, each card with questions of the given types."""
    store = SqliteStore(path)
    n = 0
    for i in range(notes):
        note = store.save_note(NoteRow(None, f"n{i}.md", "active"))
        for j in range(cards):
            c = cid(n)
            store.save_card(CardRow(c, note.id, (f"H{j}",), f"text {n}", "h" * 64, words, (c,), j))
            for k, qtype in enumerate((*per_card, "open")):
                store.save_question(
                    QuestionRow(
                        f"q_{n:08x}{k:08x}", note.id, (c,), qtype, f"prompt {n}.{k}",
                        '["a", "b", "c"]' if qtype == "choice" else None, "a", "e",
                        None if qtype == "choice" else "[]", "uk", "t", "0" * 40,
                        json.dumps({c: "h" * 64}), "active",
                    )
                )  # fmt: skip
            n += 1
    return store


@pytest.fixture
def store(tmp_path: Path) -> SqliteStore:
    return seed_store(tmp_path / "db.sqlite3")


def live_day(store: SqliteStore, day: date) -> None:
    """Do a day as the owner would: read the cards, answer every question right."""
    d = build_day(store, day)
    when = datetime.combine(day, MORNING.timetz())
    mark_read(store, [c.id for c in d.cards], when)
    for p in d.quiz:
        record_answer(store, list(p.question.card_ids), 1.0, when + timedelta(minutes=5))


def test_rating_thresholds() -> None:
    assert [rating(s) for s in (1, 0.8, 0.79, 0.5, 0.49, 0)] == [
        fsrs.Rating.Good, fsrs.Rating.Good, fsrs.Rating.Hard,
        fsrs.Rating.Hard, fsrs.Rating.Again, fsrs.Rating.Again,
    ]  # fmt: skip
    with pytest.raises(ValueError):
        rating(1.5)


@pytest.mark.parametrize("per_day", [1, 2, 3])
@pytest.mark.parametrize("skipped", [1, 3])
def test_accept1_after_skipping_days_the_usual_volume_overdue_first(
    store: SqliteStore, skipped: int, per_day: int
) -> None:
    store.set_setting("cards_per_day", str(per_day))
    for i in range(6):  # a week of normal days: several cards come due at different times
        live_day(store, DAY1 + timedelta(days=i))
    last = DAY1 + timedelta(days=5)
    day = last + timedelta(days=skipped + 1)
    d = build_day(store, day)
    assert len(d.cards) == per_day and len(d.quiz) == 10
    assert d.due_cards > per_day  # more is due than one day can hold: not piled up
    dues = [store.review_state(c.id).due for c in d.cards]
    assert all(due is not None for due in dues) and dues == sorted(dues)
    all_due = sorted(
        s.due for c in range(20) if (s := store.review_state(cid(c))) and s.last_review
    )
    assert dues == all_due[:per_day]  # the most overdue


def test_accept2_the_card_answered_wrong_comes_back_sooner(store: SqliteStore) -> None:
    mark_read(store, [cid(0), cid(1)], MORNING)
    assert store.review_state(cid(0)) == replace(store.review_state(cid(1)), card_id=cid(0))
    later = MORNING + timedelta(minutes=5)
    record_answer(store, [cid(0)], 0.0, later)
    record_answer(store, [cid(1)], 1.0, later)
    wrong, right = store.review_state(cid(0)), store.review_state(cid(1))
    assert wrong.due < right.due
    assert (wrong.lapses, right.lapses, wrong.reps, right.reps) == (1, 0, 2, 2)


def test_accept3_todays_cards_get_at_most_half_the_quiz(tmp_path: Path) -> None:
    for per_card in (("choice",), ("choice",) * 3, ("choice",) * 8):
        for seed in range(10):
            store = seed_store(tmp_path / f"{len(per_card)}-{seed}.db", per_card=per_card)
            live_day(store, DAY1)
            d = build_day(store, DAY1 + timedelta(days=1), seed)
            today = {c.id for c in d.cards}
            on_today = [p for p in d.quiz if today & set(p.question.card_ids)]
            assert len(d.quiz) == 10 and len(on_today) <= len(d.quiz) // 2
            assert {p.pool for p in d.quiz} - {"today"} <= {"due", "new", "other"}
            store.close()


def test_a_two_card_question_touching_today_counts_as_today(store: SqliteStore) -> None:
    d = build_day(store, DAY1)
    first = d.cards[0].id
    note_id = store.note_by_path("n0.md").id
    for k in range(10):  # many questions keyed to another card but also about today's
        store.save_question(
            QuestionRow(f"q_pair{k:011x}", note_id, (cid(7), first), "choice", f"p{k}", "[]",
                        "a", "e", None, "uk", "t", "0" * 40, "{}", "active")
        )  # fmt: skip
    for seed in range(10):
        d = build_day(store, DAY1, seed)
        assert sum(first in p.question.card_ids or cid(1) in p.question.card_ids
                   for p in d.quiz) <= 5  # fmt: skip


def test_accept4_cards_with_an_open_note_issue_are_never_selected(store: SqliteStore) -> None:
    store.save_note_issue(NoteIssueRow(None, "n0.md", 3, "text 0", "fact", None, "open"))
    store.save_note_issue(NoteIssueRow(None, "n1.md", 1, "not in any card", "typo", None, "open"))
    store.save_note_issue(NoteIssueRow(None, "n2.md", 1, "text 10", "typo", None, "dismissed"))
    blocked = {cid(0)} | {cid(n) for n in range(5, 10)}  # the quoted card; all of n1
    seen = set()
    for i in range(12):
        d = build_day(store, DAY1 + timedelta(days=i), seed=i)
        seen |= {c.id for c in d.cards}
        seen |= {c for p in d.quiz for c in p.question.card_ids}
        mark_read(store, [c.id for c in d.cards], MORNING + timedelta(days=i))
    assert seen and not seen & blocked
    assert cid(10) in seen  # a dismissed issue blocks nothing


def test_accept5_same_date_and_seed_same_day(store: SqliteStore) -> None:
    live_day(store, DAY1)

    def key(d):
        return [c.id for c in d.cards], [(p.question.id, p.pool) for p in d.quiz]

    day = DAY1 + timedelta(days=2)
    assert key(build_day(store, day, 7)) == key(build_day(store, day, 7))
    assert len({str(key(build_day(store, day, s))) for s in range(5)}) > 1  # seed matters


def test_quiz_is_80_20_and_shrinks_with_supply(tmp_path: Path) -> None:
    d = build_day(seed_store(tmp_path / "a.db"), DAY1)
    assert [p.question.type for p in d.quiz].count("open") == 2
    small = seed_store(tmp_path / "b.db", notes=1, cards=1, per_card=("choice",))
    assert len(build_day(small, DAY1).quiz) == 2  # all it has


def test_only_active_questions_on_selectable_cards(store: SqliteStore) -> None:
    note_id = store.note_by_path("n0.md").id
    for q in store.questions(note_id):
        store.save_question(replace(q, status="stale"))
    other = store.note_by_path("n1.md")
    store.save_note(replace(other, status="deleted"))
    for i in range(5):
        d = build_day(store, DAY1, seed=i)
        notes = {q.note_id for q in (p.question for p in d.quiz)}
        assert note_id not in notes and other.id not in notes
        assert not {c.note_id for c in d.cards} & {other.id}


def test_reading_starts_the_schedule_and_words_are_capped(tmp_path: Path) -> None:
    store = seed_store(tmp_path / "db", notes=1, cards=3, words=MAX_DAY_WORDS - 50)
    d = build_day(store, DAY1)
    assert len(d.cards) == 1  # a second card would pass 400 words
    mark_read(store, [d.cards[0].id], MORNING)
    state = store.review_state(d.cards[0].id)
    assert state.reps == 1 and state.due > MORNING.isoformat()
    assert build_day(store, DAY1).cards[0].id != d.cards[0].id  # no longer new


def test_cli_today(capsys: pytest.CaptureFixture[str], _data_dir: Path) -> None:
    seed_store(_data_dir / "recholl.sqlite3").close()
    assert main(["today", "--date", "2026-12-08", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["date"] == "2026-12-08" and len(out["cards"]) == 2 and len(out["quiz"]) == 10
    assert main(["today", "--date", "2026-12-08"]) == 0
    assert "quiz: 10 question(s)" in capsys.readouterr().out


def test_due_cards_come_before_new_and_new_in_note_order(store: SqliteStore) -> None:
    mark_read(store, [cid(12)], MORNING - timedelta(days=5))  # due long ago
    d = build_day(store, DAY1)
    assert [c.id for c in d.cards] == [cid(12), cid(0)]


def test_cards_read_every_day_never_repeat_and_follow_note_order(store: SqliteStore) -> None:
    """Reviewer case: due cards shown for reading used to stay due for days."""
    shown: list[list[str]] = []
    other_days = 0
    for i in range(20):
        day = DAY1 + timedelta(days=i)
        d = build_day(store, day)
        ids = [c.id for c in d.cards]
        assert not set(ids) & set(shown[-1] if shown else [])  # not the same as yesterday
        today = {c.id for c in d.cards}
        for c in today:  # each of today's cards gets at least one question
            assert any(c in p.question.card_ids for p in d.quiz)
        was_due = sum(bool(s and s.last_review) for s in map(store.review_state, today))
        if any(p.pool == "other" for p in d.quiz):  # only when due and new are used up
            assert d.new_cards == len(today) - was_due  # no new card left outside today
            due_left = d.due_cards - was_due  # each card has 4 questions
            assert sum(p.pool == "due" for p in d.quiz) == 4 * due_left
            other_days += 1
        shown.append(ids)
        live_day(store, day)
    first_seen = list(dict.fromkeys(c for ids in shown for c in ids))
    assert first_seen == sorted(first_seen)  # new cards were read in note order
    assert other_days > 0  # the case above was exercised


def test_an_answer_on_a_card_never_read_is_practice_only(store: SqliteStore) -> None:
    record_answer(store, [cid(5)], 0.0, MORNING)
    assert store.review_state(cid(5)) is None
    mark_read(store, [cid(5)], MORNING)
    record_answer(store, [cid(5)], 0.0, MORNING + timedelta(minutes=1))
    assert store.review_state(cid(5)).reps == 2


def test_a_due_card_read_again_moves_on(store: SqliteStore) -> None:
    mark_read(store, [cid(0)], MORNING)
    first = store.review_state(cid(0)).due
    mark_read(store, [cid(0)], datetime.fromisoformat(first))
    assert store.review_state(cid(0)).due > first


@pytest.mark.parametrize(("utc_due", "is_due"), [("21:30", True), ("22:30", False)])
def test_a_day_ends_at_midnight_in_kyiv(store: SqliteStore, utc_due: str, is_due: bool) -> None:
    mark_read(store, [cid(3)], MORNING)
    state = store.review_state(cid(3))
    due = datetime.fromisoformat(f"2026-12-09T{utc_due}:00+00:00")  # Kyiv is UTC+2
    store.save_review_state(replace(state, due=due.isoformat()))
    d = build_day(store, date(2026, 12, 9))
    assert (d.cards[0].id == cid(3)) is is_due and d.due_cards == int(is_due)


def test_bad_settings_fall_back_or_are_clamped(
    store: SqliteStore, capsys: pytest.CaptureFixture[str]
) -> None:
    for value, cards in (("-1", 1), ("7", 3), ("abc", 2)):
        store.set_setting("cards_per_day", value)
        assert len(build_day(store, DAY1).cards) == cards
    store.set_setting("timezone", "Mars/X")
    assert len(build_day(store, DAY1).cards) == 2
    assert "unknown timezone" in capsys.readouterr().err


def test_each_of_todays_cards_gets_a_question_even_when_much_is_due(tmp_path: Path) -> None:
    store = seed_store(tmp_path / "db", notes=10, cards=4)
    mark_read(store, [cid(n) for n in range(40)], MORNING - timedelta(days=10))
    d = build_day(store, DAY1)
    assert d.due_cards == 40 and len(d.quiz) == 10
    for card in d.cards:
        assert any(card.id in p.question.card_ids for p in d.quiz)
    assert sum(p.pool == "today" for p in d.quiz) == len(d.cards)


def test_least_recently_answered_questions_come_first(store: SqliteStore) -> None:
    """Cards 0 and 1 are today's. Their first picks go round all 3 choice questions."""

    def first_choices() -> list[str]:  # the same date and seed: only the answers move it on
        quiz = [p.question for p in build_day(store, DAY1).quiz]
        return sorted(q.id for q in quiz if q.type == "choice" and q.card_ids[0] in today)

    today = {cid(0)}
    store.set_setting("cards_per_day", "1")
    store.set_setting("questions_per_day", "2")  # one of them on today's card
    seen = []
    for n in range(6):
        picked = first_choices()
        assert len(picked) == 1 and picked == first_choices()
        seen += picked
        quiz = store.save_quiz(QuizRow(None, DAY1.isoformat(), ()))
        at = (MORNING + timedelta(days=n)).isoformat()
        store.save_answer(AnswerRow(quiz.id, picked[0], "a", 1.0, at))
    assert len(set(seen[:3])) == 3 and seen[3:] == seen[:3]

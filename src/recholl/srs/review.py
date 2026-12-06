"""FSRS updates (owner, 2026-12-07):
- every "Read it" is a review rated Good: the first one starts the card's schedule, a later
  one (a due card read again) moves it on;
- each graded answer about a card that has been read is one more review, applied at once;
- an answer about a card never read is practice only: the card stays new and is read in
  note order.

Days only: no learning or relearning steps (minute steps make no sense for one session a
day) and no interval fuzzing, so a schedule is deterministic.
"""

from dataclasses import replace
from datetime import UTC, datetime

import fsrs

from recholl.store.protocol import ReviewState, Store

SCHEDULER = fsrs.Scheduler(learning_steps=(), relearning_steps=(), enable_fuzzing=False)
GOOD_AT = 0.8  # design §M4b: score ≥ 0.8 → Good, 0.5 → Hard, < 0.5 → Again
HARD_AT = 0.5


def rating(score: float) -> fsrs.Rating:
    if not 0 <= score <= 1:
        raise ValueError(f"score must be in 0..1, got {score}")
    if score >= GOOD_AT:
        return fsrs.Rating.Good
    return fsrs.Rating.Hard if score >= HARD_AT else fsrs.Rating.Again


def next_state(state: ReviewState | None, card_id: str, grade: fsrs.Rating, when: datetime):
    """The card's ReviewState after one review at `when` (aware datetime)."""
    if when.tzinfo is None:
        raise ValueError("review time must be timezone-aware")
    when = when.astimezone(UTC)
    card = fsrs.Card()
    if state is not None and state.last_review is not None:
        card = fsrs.Card(
            state=fsrs.State.Review,
            step=None,
            stability=state.stability,
            difficulty=state.difficulty,
            due=datetime.fromisoformat(state.due),
            last_review=datetime.fromisoformat(state.last_review),
        )
    card, _ = SCHEDULER.review_card(card, grade, when)
    old = state or ReviewState(card_id)
    lapsed = grade == fsrs.Rating.Again and old.reps > 0
    return replace(
        old,
        card_id=card_id,
        due=card.due.astimezone(UTC).isoformat(),
        stability=card.stability,
        difficulty=card.difficulty,
        reps=old.reps + 1,
        lapses=old.lapses + lapsed,
        last_review=when.isoformat(),
    )


def mark_read(store: Store, card_ids: list[str], when: datetime) -> None:
    """'Read it': one review rated Good for each card."""
    with store.transaction():
        for cid in card_ids:
            store.save_review_state(
                next_state(store.review_state(cid), cid, fsrs.Rating.Good, when)
            )


def record_answer(store: Store, card_ids: list[str], score: float, when: datetime) -> None:
    """A graded answer is one review of every card the question is about that has been read;
    for a card never read it is practice only."""
    grade = rating(score)
    with store.transaction():
        for cid in card_ids:
            state = store.review_state(cid)
            if state is not None and state.last_review is not None:
                store.save_review_state(next_state(state, cid, grade, when))

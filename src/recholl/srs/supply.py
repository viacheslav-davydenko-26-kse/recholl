"""Will the questions last? `local_agent` mode only: then the owner has to run the agent."""

from dataclasses import dataclass
from datetime import date

from recholl.srs.day import askable_questions, int_setting, selectable_cards
from recholl.store.protocol import Store

MIN_DAYS = 3  # design §M8b


@dataclass(frozen=True)
class Supply:
    unused: int  # never answered and not in today's quiz
    per_day: int
    empty_notes: list[str]  # paths of notes with usable cards and no fresh question

    @property
    def low(self) -> bool:
        return self.unused < MIN_DAYS * self.per_day


def low_supply(store: Store, day: date) -> Supply | None:
    """What to remind the owner of after `day`'s quiz was made, or None if all is well: also
    with no quiz wanted (0 questions a day) or no card to ask about."""
    per_day = int_setting(store, "questions_per_day", 0, 50)
    cards = selectable_cards(store)
    if not per_day or not cards:
        return None
    questions = askable_questions(store, cards)
    used = {a.question_id for a in store.answers()}
    session = store.daily_session(day.isoformat())
    if session is not None and session.quiz_id is not None:
        used |= set(store.quiz(session.quiz_id).question_ids)
    unused = sum(q.id not in used for q in questions)
    # A question that only waits for a note issue counts here: the agent wouldn't write another.
    empty = {
        i
        for i in {c.note_id for c in cards}
        if all(q.status != "active" for q in store.questions(i))
    }
    supply = Supply(unused, per_day, sorted(n.path for n in store.notes() if n.id in empty))
    return supply if supply.low or supply.empty_notes else None

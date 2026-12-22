"""Will the questions last? `local_agent` mode only: then the owner has to run the agent."""

from dataclasses import dataclass
from datetime import date

from recholl.srs.day import askable_questions, int_setting, selectable_cards
from recholl.store.protocol import QuestionRow, Store

MIN_DAYS = 3  # design §M8b
FILL_DAYS = 7  # when questions run out, the agent writes enough to last about this long
PER_CARD = 3  # how many new ones to expect for a card, at least (skill/recholl/SKILL.md)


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
    unused = len(_unused(store, askable_questions(store, cards), day))
    # A question that only waits for a note issue counts here: the agent wouldn't write another.
    empty = {
        i
        for i in {c.note_id for c in cards}
        if all(q.status != "active" for q in store.questions(i))
    }
    supply = Supply(unused, per_day, sorted(n.path for n in store.notes() if n.id in empty))
    return supply if supply.low or supply.empty_notes else None


def cards_to_ask_about(store: Store, day: date) -> list[str]:
    """Cards the agent should write more questions for: those with every question used, and when
    questions run out also those with the fewest left. Without this it would write only for
    new and changed cards, and the reminder would have no remedy. A card with no question at
    all isn't here: `recholl validate` already lists it as `todo`."""
    per_day = int_setting(store, "questions_per_day", 0, 50)
    if not per_day:
        return []
    cards = selectable_cards(store)
    questions = askable_questions(store, cards)
    unused = _unused(store, questions, day)
    left = {c: 0 for q in questions for c in q.card_ids}
    for q in unused:
        for c in q.card_ids:
            left[c] += 1
    ranked = sorted((c.id for c in cards if c.id in left), key=lambda c: left[c])  # stable
    count = sum(n == 0 for n in left.values())
    if len(unused) < MIN_DAYS * per_day:
        missing = FILL_DAYS * per_day - len(unused)
        count = max(count, -(-missing // PER_CARD))
    return ranked[:count]


def _unused(store: Store, questions: list[QuestionRow], day: date) -> list[QuestionRow]:
    """Never answered and not in the quiz of `day`."""
    used = {a.question_id for a in store.answers()}
    session = store.daily_session(day.isoformat())
    if session is not None and session.quiz_id is not None:
        used |= set(store.quiz(session.quiz_id).question_ids)
    return [q for q in questions if q.id not in used]

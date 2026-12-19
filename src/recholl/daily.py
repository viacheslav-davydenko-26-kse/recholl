"""The owner's day, settings and statistics. The API and the bot both go through here, so
they can't disagree. Every "today" is in the owner's time zone."""

from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta

from recholl.api.schemas import (
    CardOut,
    QuestionOut,
    SettingsOut,
    SettingsPatch,
    StatsOut,
    TodayOut,
)
from recholl.bot.cards import markdown_html
from recholl.quiz import shown_options
from recholl.srs.day import build_day, int_setting, selectable_cards, timezone_of
from recholl.srs.review import mark_read
from recholl.store.protocol import CardRow, DailySessionRow, QuestionRow, QuizRow, Store


@dataclass(frozen=True)
class Session:
    """The stored day, or a preview of it (`stored` False)."""

    row: DailySessionRow
    cards: list[CardRow]
    questions: list[QuestionRow]
    stored: bool


def today(store: Store, now: datetime) -> date:
    return now.astimezone(timezone_of(store)).date()


def due_day(store: Store, now: datetime) -> date | None:
    """Today, if its reminder is due and not sent. The clock compared is the owner's wall
    clock: a time skipped by a DST change is due right after the jump, a repeated one at its
    first pass. A server that was down sends later the same day. A time that had already
    passed when it was set starts tomorrow."""
    at = store.setting("notify_time")
    if not at:
        return None
    zone = timezone_of(store)
    local = now.astimezone(zone).replace(tzinfo=None)
    due = datetime.combine(local.date(), time.fromisoformat(at))
    if local < due:
        return None
    if changed := store.setting("notify_set_at"):
        if due < datetime.fromisoformat(changed).astimezone(zone).replace(tzinfo=None):
            return None
    row = store.daily_session(due.date().isoformat())
    if row is not None and row.sent_at is not None:
        return None
    return due.date()


def mark_sent(store: Store, day: date, now: datetime) -> str:
    """Record the send; a day with nothing to show gets an empty row for it."""
    stamp = now.astimezone(UTC).isoformat(timespec="seconds")
    with store.transaction():
        row = store.daily_session(day.isoformat()) or DailySessionRow(day.isoformat(), ())
        store.save_daily_session(replace(row, sent_at=stamp))
    return stamp


def preview(store: Store, day: date) -> Session:
    built = build_day(store, day)
    row = DailySessionRow(day.isoformat(), tuple(c.id for c in built.cards))
    return Session(row, built.cards, [p.question for p in built.quiz], stored=False)


def load_session(store: Store, day: date) -> Session | None:
    """The stored day. Cards and questions that have since been removed, ignored or made
    stale are left out: an ignored note's text must not be shown."""
    row = store.daily_session(day.isoformat())
    if row is None or (not row.shown_card_ids and row.quiz_id is None):
        return None  # an empty row only records that the reminder went out
    cards = {c.id: c for c in selectable_cards(store)}
    quiz = store.quiz(row.quiz_id) if row.quiz_id is not None else None
    questions = {q.id: q for n in store.notes() for q in store.questions(n.id)}
    asked = [questions.get(qid) for qid in (quiz.question_ids if quiz else ())]
    return Session(
        row,
        [cards[cid] for cid in row.shown_card_ids if cid in cards],
        [
            q
            for q in asked
            if q is not None and q.status == "active" and set(q.card_ids) <= cards.keys()
        ],
        stored=True,
    )


def get_or_create_session(store: Store, day: date) -> Session | None:
    """The day's cards and quiz, chosen once and then stored. A day may have a quiz and no
    cards (all read, none due). None (and nothing stored) when it has neither, so a later
    sync can still fill it."""
    with store.transaction():
        if existing := load_session(store, day):
            return existing
        new = preview(store, day)
        if not new.cards and not new.questions:
            return None
        quiz_id = None
        if new.questions:
            ids = tuple(q.id for q in new.questions)
            quiz_id = store.save_quiz(QuizRow(None, day.isoformat(), ids)).id
        old = store.daily_session(day.isoformat())
        row = replace(new.row, quiz_id=quiz_id, sent_at=old.sent_at if old else None)
        store.save_daily_session(row)
        return replace(new, row=row, stored=True)


def mark_session_read(store: Store, day: date, now: datetime) -> bool:
    """ "Read it": one review of each of the day's cards, once. False if the day isn't stored
    or was already read. Tapping an older day late skips cards reviewed since that day, and no
    card gets two reading reviews on one date."""
    with store.transaction():
        session = load_session(store, day)
        if session is None or session.row.read_at is not None:
            return False
        zone = timezone_of(store)
        tapped = today(store, now)

        def reviewed_since(card_id: str) -> bool:
            state = store.review_state(card_id)
            if state is None or state.last_review is None:
                return False
            last = datetime.fromisoformat(state.last_review).astimezone(zone).date()
            return last > day or last == tapped

        mark_read(store, [c.id for c in session.cards if not reviewed_since(c.id)], now)
        read_at = now.astimezone(UTC).isoformat(timespec="seconds")
        store.save_daily_session(replace(session.row, read_at=read_at))
        return True


def today_out(store: Store, now: datetime) -> TodayOut:
    """Read-only: the stored day, else a preview."""
    day = today(store, now)
    session = load_session(store, day) or preview(store, day)
    paths = {n.id: n.path for n in store.notes()}
    quiz = store.quiz(session.row.quiz_id) if session.row.quiz_id is not None else None
    return TodayOut(
        date=day,
        stored=session.stored,
        read_at=session.row.read_at,
        quiz_id=quiz.id if quiz else None,
        quiz_status=quiz.status if quiz else None,
        cards=[
            CardOut(
                id=c.id,
                note_path=paths[c.note_id],
                heading=list(c.heading),
                text=c.text,
                html=markdown_html(c.text),
                words=c.words,
            )
            for c in session.cards
        ],
        quiz=[question_out(day.isoformat(), q) for q in session.questions],
    )


def question_out(day: str, q: QuestionRow) -> QuestionOut:
    """A question as the API shows it before it is answered: no right answer."""
    options = shown_options(day, q) if q.options is not None else None
    return QuestionOut(
        id=q.id,
        type=q.type,
        prompt=q.prompt,
        prompt_html=markdown_html(q.prompt),
        options=options,
        options_html=[markdown_html(o) for o in options] if options is not None else None,
    )


def read_settings(store: Store) -> SettingsOut:
    return SettingsOut(
        notify_time=store.setting("notify_time"),
        timezone=timezone_of(store).key,
        cards_per_day=int_setting(store, "cards_per_day", 1, 3),
        questions_per_day=int_setting(store, "questions_per_day", 0, 50),
        language="uk" if store.setting("language") == "uk" else "en",
    )


def update_settings(store: Store, patch: SettingsPatch, now: datetime) -> SettingsOut:
    with store.transaction():
        for key, value in patch.model_dump(exclude_unset=True).items():
            if key in ("notify_time", "timezone") and store.setting(key) != str(value):
                store.set_setting("notify_set_at", now.astimezone(UTC).isoformat())
            store.set_setting(key, str(value))
    return read_settings(store)


def stats(store: Store, now: datetime) -> StatsOut:
    zone = timezone_of(store)
    end = datetime.combine(today(store, now) + timedelta(days=1), time(), zone)
    cards = selectable_cards(store)
    states = [s for c in cards if (s := store.review_state(c.id)) and s.last_review]
    answers = store.answers()
    scores = [a.score for a in answers if a.score is not None]
    return StatsOut(
        cards_total=len(cards),
        cards_learned=len(states),
        due_today=sum(datetime.fromisoformat(s.due) < end for s in states),
        answers_total=len(answers),
        accuracy=(accuracy := sum(scores) / len(scores) if scores else None),
        accuracy_percent=percent(accuracy),
    )


def percent(share: float | None) -> int | None:
    """A share as a whole percent, rounded the one way the bot and the page both show."""
    return None if share is None else int(f"{share * 100:.0f}")

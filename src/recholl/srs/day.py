"""`build_day`: which cards to read and which questions to ask on a date. Read-only.

Cards: due (overdue first, by due time), then new (never read, by note path and position), up to
`cards_per_day` and MAX_DAY_WORDS. A missed day is not piled up: the next day has the usual
volume, the oldest due first (decision 5).

Quiz: `questions_per_day` questions, about 80 % choice / 20 % open: one on each of today's
cards first, then due cards, more on today's cards (at most half in all), new cards, and
other reviewed cards only when those run out (owner, 2026-12-07). Only `active` questions
whose cards are all selectable. Within a card, questions never answered come first, then the
one answered longest ago.

Same store, date and seed → the same day.
"""

import random
import sys
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from recholl.check.report import blocked_cards
from recholl.store.protocol import CardRow, QuestionRow, ReviewState, Store

MAX_DAY_WORDS = 400  # ≈ 2 min at 200 words/min (decisions: card size)
OPEN_SHARE = 0.2
DEFAULTS = {"cards_per_day": "2", "questions_per_day": "10", "timezone": "Europe/Kyiv"}


@dataclass(frozen=True)
class Pick:
    question: QuestionRow
    pool: str  # due | new | today | other


@dataclass(frozen=True)
class Day:
    date: date
    cards: list[CardRow]
    quiz: list[Pick]
    due_cards: int  # selectable cards due by the end of the day
    new_cards: int


def setting(store: Store, key: str) -> str:
    return store.setting(key) or DEFAULTS[key]


def int_setting(store: Store, key: str, low: int, high: int) -> int:
    """A bad stored value falls back to the default (with a warning), then is clamped."""
    raw = setting(store, key)
    try:
        value = int(raw)
    except ValueError:
        print(f"warning: setting {key}={raw!r} is not a number; using the default", file=sys.stderr)
        value = int(DEFAULTS[key])
    return min(max(value, low), high)


def timezone_of(store: Store) -> ZoneInfo:
    raw = setting(store, "timezone")
    try:
        return ZoneInfo(raw)
    except (ZoneInfoNotFoundError, ValueError):
        print(f"warning: unknown timezone {raw!r}; using {DEFAULTS['timezone']}", file=sys.stderr)
        return ZoneInfo(DEFAULTS["timezone"])


def build_day(store: Store, day: date, seed: int = 0) -> Day:
    rng = random.Random(f"{day.isoformat()}#{seed}")
    tz = timezone_of(store)
    per_day = int_setting(store, "cards_per_day", 1, 3)  # design §3: range 1–3
    n_questions = int_setting(store, "questions_per_day", 0, 50)
    end = datetime.combine(day + timedelta(days=1), time(), tz).astimezone(UTC)
    cards = selectable_cards(store)
    states = {c.id: store.review_state(c.id) for c in cards}
    due = sorted(
        (c for c in cards if _reviewed(states[c.id]) and _due(states[c.id]) < end),
        key=lambda c: (_due(states[c.id]), c.id),
    )
    new = [c for c in cards if not _reviewed(states[c.id])]  # note path, then position

    today: list[CardRow] = []
    words = 0
    for card in due + new:
        if len(today) == per_day:
            break
        if today and words + card.words > MAX_DAY_WORDS:
            continue  # a smaller card later may still fit
        today.append(card)
        words += card.words

    today_ids = {c.id for c in today}
    pools = {
        "today": [c.id for c in today],
        "due": [c.id for c in due if c.id not in today_ids],
        "new": [c.id for c in new if c.id not in today_ids],
    }
    placed = today_ids | set(pools["due"]) | set(pools["new"])
    pools["other"] = [c.id for c in cards if c.id not in placed]
    questions = askable_questions(store, cards)
    asked = {a.question_id: a.answered_at for a in store.answers()}  # oldest first: last wins
    quiz = _quiz(questions, pools, n_questions, rng, asked)
    return Day(day, today, quiz, len(due), len(new))


def askable_questions(store: Store, cards: list[CardRow]) -> list[QuestionRow]:
    """Active questions about these selectable cards only."""
    ids = {c.id for c in cards}
    return [
        q
        for note in store.notes()
        if note.status == "active"
        for q in store.questions(note.id)
        if q.status == "active" and set(q.card_ids) <= ids
    ]


def selectable_cards(store: Store) -> list[CardRow]:
    """Active cards of active notes, minus those an open NoteIssue points at: the card whose
    text holds the issue's quote, or every card of the note if the quote is in none."""
    issues: dict[str, list[str]] = {}
    for issue in store.note_issues():
        if issue.status == "open":
            issues.setdefault(issue.note_path, []).append(issue.quote)
    out = []
    for note in sorted(store.notes(), key=lambda n: n.path):
        if note.status != "active":
            continue
        cards = [c for c in store.cards(note.id) if c.status == "active"]
        blocked = blocked_cards(issues.get(note.path, []), cards)
        out += [c for c in cards if c.id not in blocked]
    return out


def _reviewed(state: ReviewState | None) -> bool:
    return state is not None and state.last_review is not None


def _due(state: ReviewState | None) -> datetime:
    assert state is not None and state.due is not None
    return datetime.fromisoformat(state.due)


def _quiz(
    questions: list[QuestionRow],
    pools: dict[str, list[str]],
    total: int,
    rng: random.Random,
    asked: dict[str, str],
) -> list[Pick]:
    """Fill the choice and open quotas pool by pool. First one question for each of today's
    cards (so each gets an answer), then due, more of today's (at most half the quiz in
    all), new, and other cards only when those run out."""
    n_open = round(total * OPEN_SHARE)
    quota = {"choice": total - n_open, "open": n_open}
    half = total // 2
    stages = [("today", min(len(pools["today"]), half)), ("due", total), ("today", half)]
    stages += [("new", total), ("other", total)]
    today = set(pools["today"])
    ordered = {
        name: _round_robin(questions, cids, today, rng, asked) for name, cids in pools.items()
    }
    picked: list[Pick] = []
    used: set[str] = set()
    # First pass keeps the type quotas; the second fills what one type couldn't supply.
    for strict in (True, False):
        for name, cap in stages:
            for q in ordered[name]:
                if len(picked) == total:
                    break
                taken = sum(p.pool == name for p in picked)
                if q.id in used or taken >= cap:
                    continue
                if strict and sum(p.question.type == q.type for p in picked) >= quota[q.type]:
                    continue
                picked.append(Pick(q, name))
                used.add(q.id)
    rng.shuffle(picked)
    return picked


def _round_robin(
    questions: list[QuestionRow],
    card_ids: list[str],
    today: set[str],
    rng: random.Random,
    asked: dict[str, str],
) -> list[QuestionRow]:
    """Questions keyed to a card in `card_ids`, one per card in card order, then a second per
    card, and so on: the quiz spreads over cards. Within a card: least recently answered
    first (`asked`: question -> when), in seeded order where equal. A question is
    keyed to its first card on today's list if it has one (so it counts against today's
    half), otherwise to its first card."""
    by_card: dict[str, list[QuestionRow]] = {cid: [] for cid in card_ids}
    for q in questions:
        key = next((c for c in q.card_ids if c in today), q.card_ids[0])
        if key in by_card:
            by_card[key].append(q)
    for qs in by_card.values():
        qs.sort(key=lambda q: q.id)
        rng.shuffle(qs)
        qs.sort(key=lambda q: asked.get(q.id, ""))  # stable
    out = []
    for i in range(max((len(qs) for qs in by_card.values()), default=0)):
        out += [qs[i] for qs in by_card.values() if i < len(qs)]
    return out

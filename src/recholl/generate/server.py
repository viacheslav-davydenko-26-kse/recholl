"""The server writes questions itself (`GENERATION_MODE=server_api`): one AI call per card that has
no fresh question. Works from the stored cards and saves to the store, never to the notes."""

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from recholl.ai.adapter import AiError, BudgetExceeded
from recholl.ai.guard import GuardedAdapter, utc_today
from recholl.ai.usage import Notice, month_of
from recholl.check.checker import Stopped
from recholl.check.server import FAILED as CHECK_FAILED
from recholl.check.server import Stoppable, gave_up
from recholl.format.lang import note_language
from recholl.format.models import question_id
from recholl.generate.generator import Generated, generate
from recholl.notes.model import Card
from recholl.srs.day import int_setting, selectable_cards
from recholl.store.protocol import CardRow, NoteRow, Store
from recholl.sync.run import LAST_COMMIT, question_row

log = logging.getLogger(__name__)

# sync_state. Both are keyed by the card's content hash, so a rename doesn't pay again.
FAILED = "generate_failed"  # {hash: [days it failed, days when nothing got an answer]}
NOTHING = "generate_nothing"  # [hash]: the card teaches nothing, so it isn't asked about again
PAUSED = "generate_paused"  # "<month> <budget>": no calls until one of them changes
Failed = dict[str, list[int]]
MAX_UNANSWERED = 2  # cards in a row without any answer: the key or the connection
MAX_UNUSABLE = 5  # cards in a row without a usable question: the model or the prompt


@dataclass
class GenerateRun:
    written: int = 0  # cards that got questions
    questions: int = 0
    failed: list[CardRow] = field(default_factory=list)
    nothing: int = 0
    calls: int = 0  # answered calls
    left: int = 0  # cards still without questions, not counting the ones given up
    stopped: str = ""  # why the run ended early


def generate_missing(
    store: Store,
    adapter: GuardedAdapter,
    timing: str = "batch_on_pull",
    wait_for_check: bool = False,
    stopping: Callable[[], bool] = lambda: False,
) -> GenerateRun:
    """Slow: one or two AI calls per card. Each card is stored as soon as it is written.
    `wait_for_check`: leave a card alone until its note's current text was checked for errors."""
    run = GenerateRun()
    month = month_of(utc_today())
    if _paused(store, month, adapter.budget):
        log.info("generation is paused: the AI budget for %s is used up", month)
        run.stopped = "paused"
        return run
    failed: Failed = json.loads(store.sync_value(FAILED) or "{}")
    nothing: list[str] = json.loads(store.sync_value(NOTHING) or "[]")
    todo = _todo(store, wait_for_check, failed, nothing)
    limit = len(todo)
    if timing == "daily":
        limit = min(limit, int_setting(store, "questions_per_day", 0, 50))
    calls = Stoppable(adapter, stopping)
    unanswered = unusable = 0  # cards in a row
    for card in todo[:limit]:
        if (now := _still_missing(store, card)) is None:  # a sync changed it meanwhile
            continue
        note, language = now
        out = Generated()
        source = Card(
            card.id, note.path, card.heading, card.text, card.content_hash, card.words,
            card.sections,
        )  # fmt: skip
        commit = store.sync_value(LAST_COMMIT) or "0" * 40
        try:
            generate(calls, source, language, commit, out)
        except BudgetExceeded as exc:
            store.set_sync_value(PAUSED, f"{month} {adapter.budget}")
            run.stopped = str(exc)
        except Stopped as exc:
            run.stopped = str(exc)
        except AiError as exc:
            log.warning("generation: %s: no answer: %s", note.path, exc)
            run.failed.append(card)
            unanswered += 1
            if unanswered == MAX_UNANSWERED:
                run.stopped = f"{MAX_UNANSWERED} cards in a row got no answer"
        else:
            unanswered = 0
            if out.questions:
                _save(store, card, out)
                run.written += 1
                run.questions += len(out.questions)
                failed.pop(card.content_hash, None)
            elif out.nothing:
                nothing.append(card.content_hash)
                store.set_sync_value(NOTHING, json.dumps(nothing))
                run.nothing += 1
            else:
                log.warning("generation: %s: no usable question: %s", note.path, out.dropped)
                run.failed.append(card)
                unusable += 1
            if out.questions or out.nothing:
                unusable = 0
            if unusable == MAX_UNUSABLE:
                run.stopped = f"{MAX_UNUSABLE} cards in a row got no usable question"
        run.calls += out.calls
        if run.stopped:
            log.warning("generation stopped: %s", run.stopped)
            break
    _remember_failures(store, run, failed)
    run.left = len(_todo(store, wait_for_check, failed, nothing))
    counts = (run.written, run.questions, len(run.failed), run.nothing, run.left)
    log.info("generation: cards=%d questions=%d failed=%d nothing=%d left=%d", *counts)
    return run


def _paused(store: Store, month: str, budget: Decimal) -> bool:
    since, _, limit = (store.sync_value(PAUSED) or "").partition(" ")
    return since == month and budget <= Decimal(limit)


def _covered(store: Store, note_id: int) -> set[str]:
    """Cards of a note with a fresh question, from the agent or from the server."""
    return {c for q in store.questions(note_id) if q.status == "active" for c in q.card_ids}


def _todo(store: Store, wait_for_check: bool, failed: Failed, nothing: list[str]) -> list[CardRow]:
    """Cards to write questions for, the soonest needed first, those that failed before last."""
    notes = {n.id: n for n in store.notes()}
    covered = {i: _covered(store, i) for i, n in notes.items() if n.status == "active"}
    checked = _checked(store) if wait_for_check else None
    skip = {h for h, days in failed.items() if gave_up(*days)} | set(nothing)
    soon = datetime.now(UTC) + timedelta(days=2)  # asked from tomorrow

    def rank(card: CardRow) -> tuple:
        state = store.review_state(card.id)
        tried = card.content_hash in failed
        if state is None or state.due is None or state.last_review is None:
            return (tried, 1, "")  # new cards stay in the order they are read
        return (tried, 0 if datetime.fromisoformat(state.due) < soon else 2, state.due)

    cards = [
        c
        for c in selectable_cards(store)
        if c.id not in covered[c.note_id]
        and c.content_hash not in skip
        and (checked is None or (notes[c.note_id].path, notes[c.note_id].content_hash) in checked)
    ]
    return sorted(cards, key=rank)


def _checked(store: Store) -> set[tuple[str, str | None]]:
    """(path, text hash) of the notes whose check is over: done, or given up."""
    done = {(c.note_path, c.content_hash) for c in store.note_checks()}
    failed = json.loads(store.sync_value(CHECK_FAILED) or "{}")
    return done | {(path, text) for path, (text, *days) in failed.items() if gave_up(*days)}


def _still_missing(store: Store, card: CardRow) -> tuple[NoteRow, str] | None:
    """The card's note and language, or None: the card changed, went away or has questions now."""
    with store.transaction():  # one view of the store
        note = next((n for n in store.notes() if n.id == card.note_id), None)
        if note is None or note.status != "active" or card.id in _covered(store, card.note_id):
            return None
        cards = [c for c in store.cards(card.note_id) if c.status == "active"]
        if not any((c.id, c.content_hash) == (card.id, card.content_hash) for c in cards):
            return None
        return note, note_language(c.text for c in cards) or "en"


def _save(store: Store, card: CardRow, out: Generated) -> None:
    """They were paid for, so they are kept even if a sync changed the card during the call: the
    next sync finds them again if the text comes back. An ignored note keeps nothing."""
    with store.transaction():
        fresh = _still_missing(store, card) is not None
        note = next((n for n in store.notes() if n.id == card.note_id), None)
        if note is None or note.status == "ignored":
            return
        for q in out.questions:
            qid, status = question_id(q), "active" if fresh else "retired"
            old = store.question(qid)
            if old and old.origin == "repo" and old.status == "active":
                continue  # the agent wrote the same one meanwhile
            store.save_question(question_row(qid, card.note_id, q, status, "server"))


def _remember_failures(store: Store, run: GenerateRun, failed: Failed) -> None:
    """If no card at all got an answer, the key or the connection is probably to blame: such days
    are counted apart, and more of them are needed."""
    for text in {c.content_hash for c in run.failed}:
        days, silent = failed.get(text, (0, 0))
        failed[text] = [days + (run.calls > 0), silent + (run.calls == 0)]
    known = {c.content_hash for n in store.notes() for c in store.cards(n.id)}
    store.set_sync_value(FAILED, json.dumps({h: d for h, d in failed.items() if h in known}))
    if given_up := [c for c in run.failed if gave_up(*failed[c.content_hash])]:
        paths = {n.id: n.path for n in store.notes()}
        where = ", ".join(" › ".join([paths[c.note_id], *c.heading]) for c in given_up)
        text = (
            f"No questions could be written for {len(given_up)} card(s) after several days: "
            f"{where[:500]}. The server tries again when the text changes."
        )
        store.add_notice(Notice(f"generate_failed:{utc_today()}", month_of(utc_today()), text))

"""M8b: the reminder to write questions, sent once a day after the daily reminder."""

import asyncio
import threading
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest
from aiogram import Bot
from aiogram.exceptions import TelegramNetworkError
from aiogram.methods import SendMessage
from test_bot import OWNER, TOKEN, FakeSession
from test_reminder import LONG_AGO, Clock, run_minutes, sent, set_up
from test_srs import DAY1, MORNING, cid, seed_store

from recholl import daily
from recholl.api.schemas import SettingsPatch
from recholl.bot import reminder as reminder_module
from recholl.bot.reminder import Reminder
from recholl.srs.supply import low_supply
from recholl.store.protocol import AnswerRow, CardRow, NoteIssueRow, NoteRow
from recholl.store.sqlite import SqliteStore

DO = "generate with recholl"


@pytest.fixture
def store(tmp_path: Path) -> SqliteStore:
    """4 notes × 5 cards × 4 questions = 80, and 10 a day."""
    store = seed_store(tmp_path / "db.sqlite3")
    set_up(store, "09:00")
    return store


def job(store: SqliteStore, sync=None, session=None, on: bool = True) -> Reminder:
    bot = Bot(TOKEN, session=session or FakeSession())
    return Reminder(store, bot, OWNER, Clock(), sync, tell_supply=on)


def reminders(r: Reminder) -> list[str]:
    return [m.text for m in sent(r.bot.session) if DO in m.text]


def ticks(r: Reminder, count: int = 3) -> list[str]:
    async def go() -> None:
        for _ in range(count):
            await r.tick()

    asyncio.run(go())
    return reminders(r)


def leave_unused(store: SqliteStore, count: int) -> None:
    """Answer questions until `count` are left besides those in today's quiz."""
    quiz = daily.get_or_create_session(store, DAY1).row.quiz_id
    today = set(store.quiz(quiz).question_ids)
    rest = [q for n in store.notes() for q in store.questions(n.id) if q.id not in today]
    for q in rest[count:]:
        store.save_answer(AnswerRow(quiz, q.id, "a", 1.0, LONG_AGO.isoformat()))


def new_note(store: SqliteStore, path: str, status: str = "active", number: int = 900) -> None:
    note = store.save_note(NoteRow(None, path, status))
    card = cid(number)
    store.save_card(CardRow(card, note.id, ("H",), "text", "h" * 64, 100, (card,), 0))


def test_accept1_fires_when_questions_last_less_than_3_days(store: SqliteStore) -> None:
    leave_unused(store, 29)
    [text] = ticks(job(store))
    assert "29 unused" in text and "10 a day" in text and "Notes without" not in text


def test_accept1_fires_when_a_note_has_no_questions(store: SqliteStore) -> None:
    new_note(store, "new.md")
    [text] = ticks(job(store))
    assert "• new.md" in text and "running out" not in text


def test_accept1_silent_otherwise(store: SqliteStore) -> None:
    leave_unused(store, 30)  # exactly 3 days
    new_note(store, "ignored.md", "ignored")
    store.save_note(NoteRow(None, "no-cards.md", "active"))
    new_note(store, "wrong.md", number=901)  # its cards wait for the owner, not for questions
    store.save_note_issue(NoteIssueRow(None, "wrong.md", 1, "text", "typo", "better", "open"))
    r = job(store)
    assert ticks(r) == [] and len(sent(r.bot.session)) > 1
    leave_unused(store, 0)
    new_note(store, "new.md", number=902)
    daily.update_settings(store, SettingsPatch(questions_per_day=0), LONG_AGO)
    assert low_supply(store, DAY1) is None  # no quiz wanted


def test_accept2_at_most_once_a_day(store: SqliteStore) -> None:
    new_note(store, "new.md")
    r = job(store)
    day = timedelta(days=1)
    start = MORNING - timedelta(minutes=5)
    assert run_minutes(r, r.bot.session, start, start + timedelta(minutes=30)) == [
        "12-07 07:00",
        "12-07 07:01",  # after the cards
    ]
    assert len(reminders(r)) == 1
    again = job(store)  # a restart
    again.clock.now = MORNING + timedelta(hours=3)
    assert ticks(again) == []
    again.clock.now = MORNING + day
    assert len(ticks(again)) == 1


def test_a_move_west_does_not_repeat_it(store: SqliteStore) -> None:
    new_note(store, "new.md")
    r = job(store)
    assert len(ticks(r)) == 1
    daily.update_settings(store, SettingsPatch(timezone="Pacific/Honolulu"), LONG_AGO)
    yesterday = DAY1 - timedelta(days=1)
    daily.mark_sent(store, yesterday, MORNING)
    assert daily.today(store, r.clock.now) == yesterday
    assert len(ticks(r)) == 1
    r.clock.now += timedelta(hours=4)  # midnight there: 7 December for the second time
    assert daily.today(store, r.clock.now) == DAY1
    assert len(ticks(r)) == 1


def test_stale_and_blocked_questions(store: SqliteStore) -> None:
    [first, second, *_] = store.notes()
    for q in store.questions(first.id):
        store.save_question(replace(q, status="stale"))
    cards = [c.id for c in store.cards(second.id)]
    for i, q in enumerate(store.questions(second.id)):  # left: one about a blocked card too
        both = replace(q, card_ids=(cards[0], cards[1]))
        store.save_question(replace(q, status="retired") if i else both)
    issue = NoteIssueRow(None, second.path, 1, "text 6", "typo", "better", "open")
    store.save_note_issue(issue)
    supply = low_supply(store, DAY1)
    assert (supply.unused, supply.empty_notes) == (40, [first.path])


def test_not_before_the_daily_reminder(store: SqliteStore) -> None:
    new_note(store, "new.md")
    daily.get_or_create_session(store, DAY1)  # /today, early in the morning
    r = job(store)
    r.clock.now = MORNING - timedelta(hours=1)
    assert ticks(r) == []


def test_only_when_the_owners_agent_writes_the_questions(store: SqliteStore) -> None:
    new_note(store, "new.md")
    assert ticks(job(store, on=False)) == []


def test_it_waits_for_a_slow_sync(store: SqliteStore, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(reminder_module, "SYNC_WAIT", 0.01)
    go_on = threading.Event()
    r = job(store, sync=lambda: (go_on.wait(20), new_note(store, "new.md")))

    async def go() -> None:
        await r.tick()
        await r.tick()
        assert store.daily_session(DAY1.isoformat()).sent_at and reminders(r) == []
        go_on.set()
        await r._sync_task
        await r.tick()

    try:
        asyncio.run(go())
    finally:
        go_on.set()
    assert len(reminders(r)) == 1


def test_a_failed_send_is_tried_again(store: SqliteStore) -> None:
    class Flaky(FakeSession):
        failed = False

        async def make_request(self, bot, method, timeout=None):
            if isinstance(method, SendMessage) and DO in method.text and not self.failed:
                self.failed = True
                raise TelegramNetworkError(method=method, message="no network")
            return await super().make_request(bot, method, timeout)

    new_note(store, "new.md")
    assert len(ticks(job(store, session=Flaky()), 4)) == 1


def test_many_notes_are_cut_short(store: SqliteStore) -> None:
    for i in range(8):
        new_note(store, f"new{i}{'x' * 840}.md", number=900 + i)
    [text] = ticks(job(store))
    assert text.count("•") == 5 and "and 3 more" in text and len(text) < 4096


@pytest.mark.parametrize(("mode", "expected"), [("local_agent", True), ("server_api", False)])
def test_serve_turns_it_on_only_for_local_agent(
    store: SqliteStore, monkeypatch: pytest.MonkeyPatch, mode: str, expected: bool
) -> None:
    from recholl import serve

    seen = {}

    class Stop(Exception):
        pass

    def fake(*_: object, **kwargs: object) -> None:
        seen.update(kwargs)
        raise Stop

    monkeypatch.setenv("GENERATION_MODE", mode)
    monkeypatch.setattr(serve, "Reminder", fake)
    server = serve.build_server(store, "127.0.0.1", 0)
    with pytest.raises(Stop):
        asyncio.run(serve.run(server, store, Bot(TOKEN, session=FakeSession()), OWNER))
    assert seen["tell_supply"] is expected

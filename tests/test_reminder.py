"""M5a: the daily reminder, with a frozen clock and a fake Bot API."""

import asyncio
import logging
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import SendMessage, TelegramMethod
from test_bot import OWNER, TOKEN, FakeSession
from test_srs import DAY1, MORNING, cid, seed_store

from recholl import daily
from recholl.ai.usage import Notice
from recholl.api.schemas import SettingsPatch
from recholl.bot import reminder as reminder_module
from recholl.bot.cards import card_messages
from recholl.bot.reminder import Reminder, build_scheduler
from recholl.i18n import MESSAGES
from recholl.store.sqlite import SqliteStore

LONG_AGO = datetime(2026, 1, 1, tzinfo=UTC)


@pytest.fixture
def store(tmp_path: Path) -> SqliteStore:
    return seed_store(tmp_path / "db.sqlite3")


class Clock:
    def __init__(self, now: datetime = MORNING) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


def set_up(store: SqliteStore, at: str, zone: str = "Europe/Kyiv", now: datetime = LONG_AGO):
    daily.update_settings(store, SettingsPatch(notify_time=at, timezone=zone), now)


def reminder(store: SqliteStore, clock: Clock, sync=None) -> tuple[Reminder, FakeSession]:
    session = FakeSession()
    return Reminder(store, Bot(TOKEN, session=session), OWNER, clock, sync), session


def sent(session: FakeSession) -> list[SendMessage]:
    return [c for c in session.calls if isinstance(c, SendMessage)]


def run_minutes(job: Reminder, session: FakeSession, start: datetime, end: datetime) -> list[str]:
    """Tick every minute from `start` to `end`; the UTC times at which something was sent."""

    async def go() -> list[str]:
        times = []
        while job.clock.now < end:
            before = len(session.calls)
            await job.tick()
            if len(session.calls) > before:
                times.append(f"{job.clock.now:%m-%d %H:%M}")
            job.clock.now += timedelta(minutes=1)
        return times

    job.clock.now = start
    return asyncio.run(go())


# Kyiv: UTC+2; summer time (UTC+3) from 2027-03-28 03:00 to 2027-10-31 04:00 local.
@pytest.mark.parametrize(
    ("at", "first_day", "expected"),
    [
        ("09:00", "2027-03-27", ["03-27 07:00", "03-28 06:00", "03-29 06:00"]),
        ("09:00", "2027-10-30", ["10-30 06:00", "10-31 07:00", "11-01 07:00"]),
        # 03:30 is skipped on 03-28: sent right after the jump (04:00 local).
        ("03:30", "2027-03-27", ["03-27 01:30", "03-28 01:00", "03-29 00:30"]),
        # 03:30 happens twice on 10-31: sent once, the first time.
        ("03:30", "2027-10-30", ["10-30 00:30", "10-31 00:30", "11-01 01:30"]),
    ],
    ids=["spring", "autumn", "skipped-time", "repeated-time"],
)
def test_accept2_fires_at_notify_time_across_dst(
    store: SqliteStore, at: str, first_day: str, expected: list[str]
) -> None:
    set_up(store, at)
    start = datetime.fromisoformat(f"{first_day}T00:00+02:00").astimezone(UTC)
    if first_day.startswith("2027-10"):
        start = datetime.fromisoformat(f"{first_day}T00:00+03:00").astimezone(UTC)
    job, session = reminder(store, Clock())
    times = run_minutes(job, session, start, start + timedelta(days=3))
    assert sorted(set(times)) == times
    assert times == expected


def test_the_job_runs_every_minute_on_the_minute() -> None:
    async def check() -> None:
        job = build_scheduler(Reminder(None, None, OWNER, Clock())).get_job("reminder")  # type: ignore[arg-type]
        assert job.misfire_grace_time >= 60 and job.coalesce and job.max_instances == 1
        fired, now = [], datetime(2027, 3, 28, 0, 57, 30, tzinfo=UTC)
        for _ in range(5):  # across Kyiv's spring change
            now = job.trigger.get_next_fire_time(None, now + timedelta(seconds=1))
            fired.append(f"{now:%H:%M:%S}")
        assert fired == ["00:58:00", "00:59:00", "01:00:00", "01:01:00", "01:02:00"]

    asyncio.run(check())


def test_the_day_is_sent_once_even_after_a_restart(store: SqliteStore, tmp_path: Path) -> None:
    set_up(store, "09:00")
    job, session = reminder(store, Clock())
    asyncio.run(job.tick())
    messages = sent(session)
    assert [m.chat_id for m in messages] == [OWNER, OWNER, OWNER]
    assert messages[0].text == MESSAGES["en"]["day_header"].format(date="07.12.2026")
    assert [m.reply_markup for m in messages[:-1]] == [None, None]
    button = messages[-1].reply_markup.inline_keyboard[0][0]
    assert button.callback_data == f"read:{DAY1}"
    assert all(m.link_preview_options.is_disabled and m.parse_mode == "HTML" for m in messages)
    row = store.daily_session(DAY1.isoformat())
    assert row.sent_at == MORNING.isoformat(timespec="seconds")

    restarted, again = reminder(SqliteStore(tmp_path / "db.sqlite3"), Clock())
    asyncio.run(restarted.tick())
    assert again.calls == []
    assert daily.mark_session_read(store, DAY1, MORNING)  # reading keeps the send time
    assert store.daily_session(DAY1.isoformat()).sent_at == row.sent_at


def test_not_set_up_sends_nothing(store: SqliteStore) -> None:
    job, session = reminder(store, Clock())
    asyncio.run(job.tick())
    assert session.calls == []


def test_a_server_that_was_down_sends_later_that_day(store: SqliteStore) -> None:
    set_up(store, "09:00")
    job, session = reminder(store, Clock(MORNING + timedelta(hours=8)))
    asyncio.run(job.tick())
    assert sent(session)


def test_a_time_already_past_when_set_starts_tomorrow(store: SqliteStore) -> None:
    set_up(store, "08:00", now=MORNING)  # set at 09:00 Kyiv
    job, session = reminder(store, Clock())
    assert run_minutes(job, session, MORNING, MORNING + timedelta(days=1)) == ["12-08 06:00"]


def test_setting_the_same_time_again_does_not_skip_today(store: SqliteStore) -> None:
    set_up(store, "09:00")
    set_up(store, "09:00", now=MORNING + timedelta(hours=1))
    assert daily.due_day(store, MORNING + timedelta(hours=1)) == DAY1


def test_a_failed_send_is_tried_again_and_syncs_once(store: SqliteStore) -> None:
    set_up(store, "09:00")
    synced = []
    job, session = reminder(store, Clock(), sync=lambda: synced.append(1))
    session.fail = ConnectionError("no network")
    with pytest.raises(ConnectionError):
        asyncio.run(job.tick())
    assert store.daily_session(DAY1.isoformat()).sent_at is None
    session.fail = None
    asyncio.run(job.tick())
    assert store.daily_session(DAY1.isoformat()).sent_at and synced == [1]


def test_a_send_that_keeps_failing_does_not_repeat_earlier_cards(store: SqliteStore) -> None:
    class SecondFails(FakeSession):
        broken = True

        async def make_request(self, bot: Bot, method: TelegramMethod, timeout=None):
            if self.broken and len(self.calls) >= 1 and method.reply_markup is not None:
                raise ConnectionError("flood control")
            return await super().make_request(bot, method, timeout)

    set_up(store, "09:00")
    session = SecondFails()
    job = Reminder(store, Bot(TOKEN, session=session), OWNER, Clock())
    for _ in range(5):
        with pytest.raises(ConnectionError):
            asyncio.run(job.tick())
    assert len(sent(session)) == 2  # the header and the first card, once
    session.broken = False
    asyncio.run(job.tick())
    assert len(sent(session)) == 3 and sent(session)[-1].reply_markup is not None
    assert store.daily_session(DAY1.isoformat()).sent_at


def test_a_slow_sync_does_not_delay_the_reminder(
    store: SqliteStore, monkeypatch: pytest.MonkeyPatch
) -> None:
    release = threading.Event()
    monkeypatch.setattr(reminder_module, "SYNC_WAIT", 0.1)
    set_up(store, "09:00")
    job, session = reminder(store, Clock(), sync=lambda: release.wait(10))

    async def go() -> None:
        await job.tick()
        assert len(sent(session)) == 3 and not release.is_set()
        release.set()

    asyncio.run(go())


def test_a_failed_sync_still_sends_the_stored_notes(
    store: SqliteStore, caplog: pytest.LogCaptureFixture
) -> None:
    def broken() -> None:
        raise RuntimeError("git pull failed: offline")

    set_up(store, "09:00")
    job, session = reminder(store, Clock(), sync=broken)
    asyncio.run(job.tick())
    assert len(sent(session)) == 3 and "offline" in caplog.text


def test_notes_are_synced_before_the_day_is_built(tmp_path: Path) -> None:
    store = SqliteStore(tmp_path / "empty.sqlite3")
    set_up(store, "09:00")
    job, session = reminder(store, Clock(), sync=lambda: seed_store(tmp_path / "empty.sqlite3"))
    asyncio.run(job.tick())
    assert len(sent(session)) == 3


def test_a_day_without_cards_says_so_once(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    store = SqliteStore(tmp_path / "empty.sqlite3")
    set_up(store, "09:00")
    job, session = reminder(store, Clock())
    with caplog.at_level(logging.INFO):
        asyncio.run(job.tick())
        asyncio.run(job.tick())
    assert [m.text for m in sent(session)] == [MESSAGES["en"]["no_cards"]]
    assert f"reminder for {DAY1} sent at 2026-12-07T07:00:00+00:00" in caplog.text
    seed_store(tmp_path / "empty.sqlite3")  # notes arrive later the same day
    assert daily.get_or_create_session(store, DAY1).cards
    assert store.daily_session(DAY1.isoformat()).sent_at  # the send record is kept


def test_a_budget_notice_is_sent_once(store: SqliteStore) -> None:
    store.add_notice(Notice("budget_exceeded", "2026-12", "AI budget reached."))
    job, session = reminder(store, Clock())  # no reminder time: notices go out anyway
    asyncio.run(job.tick())
    asyncio.run(job.tick())
    assert [m.text for m in sent(session)] == ["AI budget reached."]


def test_a_card_telegram_cannot_parse_is_sent_plain(store: SqliteStore) -> None:
    class Picky(FakeSession):
        async def make_request(self, bot: Bot, method: TelegramMethod, timeout=None):
            if isinstance(method, SendMessage) and method.parse_mode == "HTML":
                raise TelegramBadRequest(method=method, message="can't parse entities")
            return await super().make_request(bot, method, timeout)

    set_up(store, "09:00")
    session = Picky()
    job = Reminder(store, Bot(TOKEN, session=session), OWNER, Clock())
    asyncio.run(job.tick())
    assert len(sent(session)) == 3 and store.daily_session(DAY1.isoformat()).sent_at
    assert store.review_state(cid(0)) is None  # sending is not reading


def test_card_messages_escape_and_keep_code() -> None:
    text = "a < b & c\n\n```python\nx = [1]\nprint('<hi>')\n```\nafter"
    [(html, plain)] = card_messages("Lists <1>", ("Intro",), text)
    assert html == (
        "<b>Lists &lt;1&gt; › Intro</b>\n\na &lt; b &amp; c\n"
        "<pre>x = [1]\nprint('&lt;hi&gt;')</pre>\nafter"
    )
    assert "```" not in plain and "a < b & c" in plain and "<pre>" not in plain


@pytest.mark.parametrize(
    "text",
    [
        "word " * 3000,
        "x" * 9000,
        "😀" * 5000,
        "```\n" + "line of code\n" * 900 + "```",
        "```\n" + "x" * 3799 + "\n\n\n```",  # the cut leaves only blank lines over
    ],
    ids=["words", "no-spaces", "emoji", "long-code", "blank-tail"],
)
def test_long_cards_are_split_within_telegrams_limit(text: str) -> None:
    messages = card_messages("T", (), text)
    assert messages
    for html, plain in messages:
        assert plain.strip()
        assert len(plain.encode("utf-16-le")) // 2 <= 4096  # Telegram counts the parsed text
        assert html.count("<pre>") == html.count("</pre>")
    joined = "".join(plain for _, plain in messages)
    for word in ("word", "x", "😀", "line of code"):
        assert joined.count(word) == text.count(word)

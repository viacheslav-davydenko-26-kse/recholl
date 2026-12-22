"""The daily job. APScheduler calls `tick` every minute; it sends today's cards once they are
due (`daily.due_day`), so DST, restarts and changed settings need no rescheduling."""

import asyncio
import logging
from collections.abc import Callable
from datetime import date, datetime
from pathlib import PurePosixPath

from aiogram import Bot
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from recholl import daily
from recholl.bot.cards import card_messages
from recholl.bot.day import read_keyboard
from recholl.bot.issues import announce, clip
from recholl.bot.quiz import start_keyboard
from recholl.bot.send import send, send_html
from recholl.i18n import t
from recholl.srs.supply import low_supply
from recholl.store.protocol import Store

log = logging.getLogger(__name__)

SYNC_WAIT = 40.0  # seconds; a slower sync goes on, and the reminder is still on time
SUPPLY = "supply_checked"  # sync_state: the last date the supply of questions was checked
MAX_NAMES = 5  # notes named in the supply reminder
PROGRESS = "reminder_progress"  # sync_state: "<date> <messages delivered>"


class Reminder:
    def __init__(
        self,
        store: Store,
        bot: Bot,
        owner_chat_id: int,
        clock: Callable[[], datetime],
        sync: Callable[[], None] | None = None,
        check: Callable[[], object] | None = None,
        tell_issues: bool = False,
        generate: Callable[[], object] | None = None,
        tell_supply: bool = False,
    ) -> None:
        """`sync` pulls and imports the notes. After the reminder `check` looks for errors in them,
        then `generate` writes questions. All block, so they run in a thread. `tell_issues`:
        send a message about new ones. `tell_supply`: say when questions run out."""
        self.store, self.bot, self.chat = store, bot, owner_chat_id
        self.clock, self.sync = clock, sync
        self.busy = asyncio.Lock()  # held during a tick: shutdown waits for it
        self.check, self.tell_issues = check, tell_issues
        self._synced: date | None = None
        self._sync_task: asyncio.Future | None = None
        self.generate, self.tell_supply = generate, tell_supply
        self._checking = False
        self._background: asyncio.Task | None = None

    async def tick(self) -> None:
        async with self.busy:
            try:
                await self._send_notices()
            except Exception:  # a notice must not stop the reminder
                log.exception("could not send a notice; trying again in a minute")
            try:
                await self._send_issues()
            except Exception:
                log.exception("could not send the note issues; trying again in a minute")
            try:
                await self._send_supply()
            except Exception:
                log.exception("could not send the supply reminder; trying again in a minute")
            day = daily.due_day(self.store, self.clock())
            if day is None:
                return
            await self._sync_once(day)
            await self._send_day(day)  # if it fails, nothing is recorded: next minute retries
            stamp = daily.mark_sent(self.store, day, self.clock())
            log.info("reminder for %s sent at %s", day, stamp)
            if (self.check or self.generate) and not self.working():
                self._checking = self.check is not None
                self._background = asyncio.create_task(self._run_background())

    def working(self) -> bool:
        return self._background is not None and not self._background.done()

    async def _run_background(self) -> None:
        """Not part of the tick: it can take an hour. The next tick after the check tells about
        new issues, and generation leaves out their cards."""
        try:
            if self._sync_task is not None:  # a slow sync may still be going on
                await asyncio.wait([self._sync_task])
            await self._in_thread("the note check", self.check)
        finally:
            self._checking = False
        await self._in_thread("generation", self.generate)

    async def _in_thread(self, name: str, job: Callable[[], object] | None) -> None:
        try:
            if job is not None:
                await asyncio.to_thread(job)
        except Exception as exc:  # like a failed sync: the text only, it may be a git error
            log.warning("%s failed: %s", name, exc)

    async def _send_issues(self) -> None:
        if not self.tell_issues or self._checking:  # one message, not one for each note
            return
        lang = self._language()
        await announce(self.bot, self.chat, self.store, lang, self._stamp())

    async def _send_supply(self) -> None:
        """Once a day, in the tick after the daily reminder, when the day's sync is done: new
        questions may be in it. The date is stored, so a restart doesn't repeat it."""
        if not self.tell_supply or (self._sync_task is not None and not self._sync_task.done()):
            return
        day = daily.today(self.store, self.clock())
        session = self.store.daily_session(day.isoformat())
        if session is None or session.sent_at is None:
            return
        if (
            self.store.sync_value(SUPPLY) or ""
        ) >= day.isoformat():  # >: moved to a zone further west
            return
        if supply := low_supply(self.store, day):
            lang = self._language()
            lines = []
            if supply.low:
                counts = {"count": supply.unused, "per_day": supply.per_day}
                lines.append(t(lang, "supply_low", **counts))
            if names := supply.empty_notes:
                lines.append(t(lang, "supply_notes", count=len(names)))
                lines += [f"• {clip(name, 150)}" for name in names[:MAX_NAMES]]
                if len(names) > MAX_NAMES:
                    lines.append(t(lang, "supply_more", count=len(names) - MAX_NAMES))
            lines.append(t(lang, "supply_do"))
            if names:
                lines.append(t(lang, "supply_ignore"))
            await send(self.bot, self.chat, "\n".join(lines))
        self.store.set_sync_value(SUPPLY, day.isoformat())

    def _language(self) -> str:
        return "uk" if self.store.setting("language") == "uk" else "en"

    def _stamp(self) -> str:
        return self.clock().isoformat(timespec="seconds")

    async def _sync_once(self, day: date) -> None:
        if self.sync is None or self._synced == day:
            return
        self._synced = day
        task = asyncio.ensure_future(asyncio.to_thread(self.sync))
        self._sync_task = task
        task.add_done_callback(_report_sync)
        done, _ = await asyncio.wait([task], timeout=SYNC_WAIT)  # doesn't cancel it
        if not done:
            log.warning("sync is slow, sending the stored notes")

    async def _send_day(self, day: date) -> None:
        lang = self._language()
        session = daily.get_or_create_session(self.store, day)
        if session is None or not session.cards:
            markup = start_keyboard(self.store, session.row.quiz_id if session else None, lang)
            text = t(lang, "no_cards_quiz" if markup else "no_cards")
            await send(self.bot, self.chat, text, markup)
            return
        notes = {n.id: n for n in self.store.notes()}
        # A line between the earlier days' cards in the chat and today's.
        header = t(lang, "day_header", date=f"{day:%d.%m.%Y}")
        messages = [(header, header)]
        for card in session.cards:
            note = notes[card.note_id]
            title = note.title or PurePosixPath(note.path).stem
            messages += card_messages(title, card.heading, card.text)
        delivered = self._delivered(day)
        for i, (html, plain) in enumerate(messages, 1):
            if i <= delivered:  # sent before a failure: don't repeat it every minute
                continue
            keyboard = read_keyboard(day, lang) if i == len(messages) else None
            await send_html(self.bot, self.chat, html, plain, keyboard)
            self.store.set_sync_value(PROGRESS, f"{day.isoformat()} {i}")

    def _delivered(self, day: date) -> int:
        saved, _, count = (self.store.sync_value(PROGRESS) or "").partition(" ")
        return int(count) if saved == day.isoformat() else 0

    async def _send_notices(self) -> None:
        for notice in self.store.unsent_notices():
            await send(self.bot, self.chat, notice.text)
            self.store.mark_notice_sent(notice, self._stamp())


def _report_sync(task: asyncio.Future) -> None:
    if not task.cancelled() and (exc := task.exception()) is not None:
        log.warning("sync failed, sending the stored notes: %s", exc)


def build_scheduler(reminder: Reminder) -> AsyncIOScheduler:
    scheduler = AsyncIOScheduler(timezone="UTC")
    scheduler.add_job(
        reminder.tick,
        CronTrigger(second=0, timezone="UTC"),
        id="reminder",
        misfire_grace_time=60,
        coalesce=True,
        max_instances=1,
    )
    return scheduler

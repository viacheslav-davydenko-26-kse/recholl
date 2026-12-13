"""The daily job. APScheduler calls `tick` every minute; it sends today's cards once they are
due (`daily.due_day`), so DST, restarts and changed settings need no rescheduling."""

import asyncio
import logging
from collections.abc import Callable
from datetime import date, datetime
from pathlib import PurePosixPath

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import InlineKeyboardMarkup, LinkPreviewOptions
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from recholl import daily
from recholl.bot.cards import card_messages
from recholl.bot.day import read_keyboard
from recholl.i18n import t
from recholl.store.protocol import Store

log = logging.getLogger(__name__)


class Reminder:
    def __init__(
        self,
        store: Store,
        bot: Bot,
        owner_chat_id: int,
        clock: Callable[[], datetime],
        sync: Callable[[], None] | None = None,
    ) -> None:
        """`sync` pulls and imports the notes; it blocks, so it runs in a thread."""
        self.store, self.bot, self.chat = store, bot, owner_chat_id
        self.clock, self.sync = clock, sync
        self.busy = asyncio.Lock()  # held during a tick: shutdown waits for it
        self._synced: date | None = None

    async def tick(self) -> None:
        async with self.busy:
            try:
                await self._send_notices()
            except Exception:  # a notice must not stop the reminder
                log.exception("could not send a notice; trying again in a minute")
            day = daily.due_day(self.store, self.clock())
            if day is None:
                return
            await self._sync_once(day)
            await self._send_day(day)  # if it fails, nothing is recorded: next minute retries
            stamp = daily.mark_sent(self.store, day, self.clock())
            log.info("reminder for %s sent at %s", day, stamp)

    async def _sync_once(self, day: date) -> None:
        if self.sync is None or self._synced == day:
            return
        self._synced = day
        try:
            await asyncio.to_thread(self.sync)
        except Exception as exc:
            log.warning("sync failed, sending the stored notes: %s", exc)

    async def _send(
        self, text: str, keyboard: InlineKeyboardMarkup | None = None, **kwargs
    ) -> None:
        await self.bot.send_message(
            self.chat,
            text,
            reply_markup=keyboard,
            link_preview_options=LinkPreviewOptions(is_disabled=True),  # no fetches of links
            **kwargs,
        )

    async def _send_day(self, day: date) -> None:
        lang = "uk" if self.store.setting("language") == "uk" else "en"
        session = daily.get_or_create_session(self.store, day)
        if session is None or not session.cards:
            await self._send(t(lang, "no_cards"))
            return
        notes = {n.id: n for n in self.store.notes()}
        messages = []
        for card in session.cards:
            note = notes[card.note_id]
            title = note.title or PurePosixPath(note.path).stem
            messages += card_messages(title, card.heading, card.text)
        for i, (html, plain) in enumerate(messages, 1):
            keyboard = read_keyboard(day, lang) if i == len(messages) else None
            try:
                await self._send(html, keyboard, parse_mode="HTML")
            except TelegramBadRequest as exc:  # one odd card must not block the day
                log.warning("sending a card as plain text: %s", exc.message)
                await self._send(plain, keyboard)

    async def _send_notices(self) -> None:
        for notice in self.store.unsent_notices():
            await self._send(notice.text)
            self.store.mark_notice_sent(notice, self.clock().isoformat(timespec="seconds"))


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

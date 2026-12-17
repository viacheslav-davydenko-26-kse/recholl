"""The "Read it" button under the day's cards, and `/stats`."""

from collections.abc import Callable
from contextlib import suppress
from datetime import date, datetime

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from recholl import daily
from recholl.api.schemas import StatsOut
from recholl.bot.quiz import start_keyboard
from recholl.bot.send import keyboard, send
from recholl.bot.settings import language
from recholl.i18n import t
from recholl.store.protocol import Store


def read_keyboard(day: date, lang: str) -> InlineKeyboardMarkup:
    return keyboard((t(lang, "read_button"), f"read:{day.isoformat()}"))


def stats_text(stats: StatsOut, lang: str) -> str:
    accuracy = t(lang, "stats_none") if stats.accuracy is None else f"{stats.accuracy:.0%}"
    return t(
        lang,
        "stats",
        learned=stats.cards_learned,
        cards=stats.cards_total,
        due=stats.due_today,
        answers=stats.answers_total,
        accuracy=accuracy,
    )


def router() -> Router:
    r = Router(name="day")

    @r.message(Command("stats"))
    async def stats(message: Message, store: Store, clock: Callable[[], datetime]) -> None:
        lang = language(store, message.from_user)
        await message.answer(stats_text(daily.stats(store, clock()), lang))

    @r.callback_query(F.data.startswith("read:"))
    async def read(
        query: CallbackQuery, bot: Bot, store: Store, clock: Callable[[], datetime]
    ) -> None:
        lang = language(store, query.from_user)
        try:
            day = date.fromisoformat(query.data.removeprefix("read:"))
        except ValueError:
            await query.answer()
            return
        first = daily.mark_session_read(store, day, clock())
        row = store.daily_session(day.isoformat())
        answer = "read_done" if first else "read_already" if row else "read_unknown"
        await query.answer(t(lang, answer))
        # Before the button goes: if this fails, tapping it again offers the quiz again.
        if markup := start_keyboard(store, row.quiz_id if row else None, lang):
            await send(bot, query.from_user.id, t(lang, "quiz_offer"), markup)
        if isinstance(query.message, Message):
            with suppress(TelegramBadRequest):  # a double tap: the button is gone already
                await query.message.edit_reply_markup(reply_markup=None)

    return r

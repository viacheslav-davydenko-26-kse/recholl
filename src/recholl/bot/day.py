"""The "Read it" button under the day's cards."""

from collections.abc import Callable
from contextlib import suppress
from datetime import date, datetime

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from recholl import daily
from recholl.bot.settings import language
from recholl.i18n import t
from recholl.store.protocol import Store


def read_keyboard(day: date, lang: str) -> InlineKeyboardMarkup:
    button = InlineKeyboardButton(
        text=t(lang, "read_button"), callback_data=f"read:{day.isoformat()}"
    )
    return InlineKeyboardMarkup(inline_keyboard=[[button]])


def router() -> Router:
    r = Router(name="day")

    @r.callback_query(F.data.startswith("read:"))
    async def read(query: CallbackQuery, store: Store, clock: Callable[[], datetime]) -> None:
        lang = language(store, query.from_user)
        try:
            day = date.fromisoformat(query.data.removeprefix("read:"))
        except ValueError:
            await query.answer()
            return
        if daily.mark_session_read(store, day, clock()):
            answer = "read_done"
        else:
            answer = "read_already" if store.daily_session(day.isoformat()) else "read_unknown"
        await query.answer(t(lang, answer))
        if isinstance(query.message, Message):
            with suppress(TelegramBadRequest):  # a double tap: the button is gone already
                await query.message.edit_reply_markup(reply_markup=None)

    return r

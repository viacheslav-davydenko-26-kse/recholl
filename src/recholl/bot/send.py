"""Sending one message to the owner, with plain text as the fallback."""

import logging
from collections.abc import Awaitable

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LinkPreviewOptions,
    Message,
)

log = logging.getLogger(__name__)


def keyboard(*buttons: tuple[str, str]) -> InlineKeyboardMarkup:
    """One row of (text, callback data)."""
    row = [InlineKeyboardButton(text=text, callback_data=data) for text, data in buttons]
    return InlineKeyboardMarkup(inline_keyboard=[row])


async def attempt(call: Awaitable[object]) -> bool:
    """Do a Telegram call that the next steps must not depend on. False if it failed."""
    try:
        await call
        return True
    except (TelegramAPIError, OSError) as exc:
        log.warning("a Telegram call failed: %s", exc)
        return False


async def toast(query: CallbackQuery, text: str | None = None) -> None:
    """Best effort: Telegram refuses answers to old taps, and the tap still counts."""
    await attempt(query.answer(text))


async def set_buttons(query: CallbackQuery, markup: InlineKeyboardMarkup | None = None) -> None:
    """Best effort too: after a double tap Telegram says "not modified"."""
    if isinstance(query.message, Message):
        await attempt(query.message.edit_reply_markup(reply_markup=markup))


async def send(
    bot: Bot, chat_id: int, text: str, markup: InlineKeyboardMarkup | None = None, **kwargs
) -> None:
    await bot.send_message(
        chat_id,
        text,
        reply_markup=markup,
        link_preview_options=LinkPreviewOptions(is_disabled=True),  # no fetches of links
        **kwargs,
    )


async def send_html(
    bot: Bot, chat_id: int, html: str, plain: str, markup: InlineKeyboardMarkup | None = None
) -> None:
    try:
        await send(bot, chat_id, html, markup, parse_mode="HTML")
    except TelegramBadRequest as exc:  # one odd note must not block the day
        log.warning("sending a message as plain text: %s", exc.message)
        await send(bot, chat_id, plain, markup)


async def send_all(
    bot: Bot,
    chat_id: int,
    messages: list[tuple[str, str]],
    markup: InlineKeyboardMarkup | None = None,
) -> None:
    """`(html, plain)` messages; the buttons go under the last one."""
    for i, (html, plain) in enumerate(messages, 1):
        await send_html(bot, chat_id, html, plain, markup if i == len(messages) else None)

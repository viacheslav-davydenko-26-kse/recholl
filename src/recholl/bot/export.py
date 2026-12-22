"""`/export`: the backup archive as a file in the owner's chat."""

import asyncio
import logging
from collections.abc import Callable
from datetime import datetime

from aiogram import Bot, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command
from aiogram.types import BufferedInputFile, Message

from recholl import daily
from recholl.bot.send import send
from recholl.bot.settings import language
from recholl.export.archive import build_archive, file_name
from recholl.i18n import t
from recholl.store.protocol import Store

log = logging.getLogger(__name__)
MAX_BYTES = 50_000_000  # Telegram's limit for a file from a bot


def router() -> Router:
    r = Router(name="export")

    @r.message(Command("export"))
    async def export(
        message: Message, bot: Bot, store: Store, clock: Callable[[], datetime]
    ) -> None:
        lang, chat, now = language(store, message.from_user), message.chat.id, clock()
        data = await asyncio.to_thread(build_archive, store, now)
        if len(data) > MAX_BYTES:
            await send(bot, chat, t(lang, "export_too_big"))
            return
        file = BufferedInputFile(data, file_name(daily.today(store, now)))
        try:
            await bot.send_document(chat, file, caption=t(lang, "export_done"))
        except TelegramAPIError as exc:
            log.warning("could not send the export: %s", exc)
            await send(bot, chat, t(lang, "export_failed"))

    return r

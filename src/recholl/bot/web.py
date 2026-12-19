"""`/web`: a link to the Today page, and `/web revoke` to turn every link off.

The token is in the message (the link opens `/login#<token>`), never in a log line: the
message is sent with no link preview, so Telegram doesn't fetch the page either."""

from collections.abc import Callable
from datetime import datetime

from aiogram import Bot, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import Message

from recholl.ai.redact import register_secret
from recholl.api.web_auth import LIFETIME, issue, revoke_all
from recholl.bot.send import send
from recholl.bot.settings import language
from recholl.i18n import t
from recholl.srs.day import timezone_of
from recholl.store.protocol import Store


def router(base_url: str) -> Router:
    r = Router(name="web")

    @r.message(Command("web"))
    async def web(
        message: Message,
        command: CommandObject,
        bot: Bot,
        store: Store,
        clock: Callable[[], datetime],
    ) -> None:
        lang = language(store, message.from_user)
        chat = message.chat.id
        action = (command.args or "").strip().lower()
        if action == "revoke":
            await send(bot, chat, t(lang, "web_revoked", count=revoke_all(store)))
            return
        if action:
            await send(bot, chat, t(lang, "web_usage"))
            return
        now = clock()
        token = issue(store, now)
        register_secret(token)
        until = (now + LIFETIME).astimezone(timezone_of(store))
        when = f"{until:%Y-%m-%d %H:%M} ({until.tzinfo})"
        await send(bot, chat, t(lang, "web_link", link=f"{base_url}/login#{token}", until=when))

    return r

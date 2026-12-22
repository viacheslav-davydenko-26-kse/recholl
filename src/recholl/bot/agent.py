"""`/agent`: a token for the owner's local agent, and `/agent revoke` to turn it off."""

from html import escape

from aiogram import Bot, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import Message

from recholl.ai.redact import register_secret
from recholl.api.agent import issue, revoke
from recholl.bot.send import send, send_html
from recholl.bot.settings import language
from recholl.i18n import t
from recholl.store.protocol import Store


def router(base_url: str) -> Router:
    r = Router(name="agent")

    @r.message(Command("agent"))
    async def agent(message: Message, command: CommandObject, bot: Bot, store: Store) -> None:
        lang = language(store, message.from_user)
        chat = message.chat.id
        action = (command.args or "").strip().lower()
        if action == "revoke":
            await send(bot, chat, t(lang, "agent_revoked" if revoke(store) else "agent_none"))
        elif action:
            await send(bot, chat, t(lang, "agent_usage"))
        else:
            token = issue(store)
            register_secret(token)
            plain = t(lang, "agent_token", url=base_url, token=token)
            code = {"url": escape(base_url), "token": f"<code>{token}</code>"}  # a tap copies it
            await send_html(bot, chat, t(lang, "agent_token", **code), plain)

    return r

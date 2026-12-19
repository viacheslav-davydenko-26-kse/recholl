"""Puts the bot together."""

from collections.abc import Callable
from datetime import UTC, datetime

from aiogram import Dispatcher, F, Router
from aiogram.types import Message

from recholl.ai.adapter import Adapter
from recholl.bot import day, quiz, settings, web
from recholl.bot.config import DEFAULT_WEB_BASE_URL
from recholl.bot.owner import OwnerOnly
from recholl.i18n import t
from recholl.store.protocol import Store


def _fallback() -> Router:
    r = Router(name="fallback")

    @r.message(F.text)
    async def help_(message: Message, store: Store) -> None:
        await message.answer(t(settings.language(store, message.from_user), "help"))

    return r


def build_dispatcher(
    store: Store,
    owner_chat_id: int,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    adapter: Adapter | None = None,
    web_base_url: str = DEFAULT_WEB_BASE_URL,
) -> Dispatcher:
    """`adapter` grades open answers; None without an AI key. `/web` links start with
    `web_base_url`.
    The dialog state is kept in memory: a restart only means sending /start again."""
    dp = Dispatcher(disable_fsm=True, store=store, clock=clock, adapter=adapter)
    # The owner check runs first, so a stranger's update never reaches the dialog state.
    dp.update.outer_middleware(OwnerOnly(owner_chat_id))
    dp.update.outer_middleware(dp.fsm)
    # `/web` before the quiz: typed text goes to an open question, but a command must not.
    routers = (settings.router(), day.router(), web.router(web_base_url), quiz.router())
    dp.include_routers(*routers, _fallback())
    return dp

"""Puts the bot together."""

from collections.abc import Callable
from datetime import UTC, datetime

from aiogram import Dispatcher, F, Router
from aiogram.types import Message

from recholl.ai.adapter import Adapter
from recholl.bot import day, quiz, settings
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
) -> Dispatcher:
    """`adapter` grades open answers; None without an AI key.
    The dialog state is kept in memory: a restart only means sending /start again."""
    dp = Dispatcher(disable_fsm=True, store=store, clock=clock, adapter=adapter)
    # The owner check runs first, so a stranger's update never reaches the dialog state.
    dp.update.outer_middleware(OwnerOnly(owner_chat_id))
    dp.update.outer_middleware(dp.fsm)
    dp.include_routers(settings.router(), day.router(), quiz.router(), _fallback())
    return dp

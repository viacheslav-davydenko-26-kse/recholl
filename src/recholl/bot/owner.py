"""Drop every update that isn't from the owner, in the private chat with the bot."""

from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject


class OwnerOnly(BaseMiddleware):
    """An outer middleware on all updates, ahead of the dialog state: a stranger's update
    reads and writes nothing and gets no reply."""

    def __init__(self, owner_chat_id: int) -> None:
        self.owner = owner_chat_id

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        chat, user = data.get("event_chat"), data.get("event_from_user")
        if chat is None or user is None:
            return None
        if chat.type != "private" or chat.id != self.owner or user.id != self.owner:
            return None
        return await handler(event, data)

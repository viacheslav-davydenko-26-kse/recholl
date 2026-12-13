"""Bot settings from env. Neither value is ever shown: both are masked in logs."""

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field

from recholl.ai.redact import install_logging_redaction, register_secret

_TOKEN = re.compile(r"^\d+:[A-Za-z0-9_-]+$")


class BotConfigError(Exception):
    """The bot settings can't be used. The message never holds a value."""


@dataclass(frozen=True)
class BotConfig:
    token: str = field(repr=False)
    owner_chat_id: int = field(repr=False)

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "BotConfig | None":
        """None when there is no token: the bot is off."""
        env = os.environ if env is None else env
        token = (env.get("TELEGRAM_BOT_TOKEN") or "").strip()
        if not token:
            return None
        chat = (env.get("OWNER_CHAT_ID") or "").strip()
        # Loading the token is when it can first leak, so the log filter goes in here.
        install_logging_redaction()
        register_secret(token)
        register_secret(chat)
        if not _TOKEN.match(token):
            raise BotConfigError("TELEGRAM_BOT_TOKEN doesn't look like a @BotFather token")
        if not chat.isdigit() or int(chat) == 0:
            # A group (negative ID) would let all its members in.
            raise BotConfigError("OWNER_CHAT_ID must be your own numeric chat ID")
        return cls(token, int(chat))

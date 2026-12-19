"""Bot settings from env. Neither secret is ever shown: both are masked in logs."""

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from recholl.ai.redact import install_logging_redaction, register_secret

_TOKEN = re.compile(r"^\d+:[A-Za-z0-9_-]+$")
DEFAULT_WEB_BASE_URL = "http://127.0.0.1:8000"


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


def web_base_url(env: Mapping[str, str] | None = None) -> str:
    """WEB_BASE_URL: where the phone reaches the Today page; `/web` links start with it.
    Default: this machine at RECHOLL_PORT (compose binds 127.0.0.1 only)."""
    env = os.environ if env is None else env
    port = (env.get("RECHOLL_PORT") or "").strip()
    default = f"http://127.0.0.1:{port}" if port else DEFAULT_WEB_BASE_URL
    url = (env.get("WEB_BASE_URL") or "").strip() or default
    try:
        parts = urlsplit(url)
        parts.port  # noqa: B018 - raises on a port that isn't a number
    except ValueError as exc:
        raise BotConfigError("WEB_BASE_URL is not a valid URL") from exc
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise BotConfigError("WEB_BASE_URL must start with http:// or https:// and name a host")
    if url.endswith("/") or any(c in url for c in "?#@ "):
        raise BotConfigError(
            "WEB_BASE_URL must be like https://host[:port], with no trailing slash"
        )
    return url

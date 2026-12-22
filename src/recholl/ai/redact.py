"""Keep secrets out of logs and exception text.

`register_secret` is called for every key as it is loaded. `install_logging_redaction` wraps the
log-record factory, so every record from every logger (and handler added later) is scrubbed,
including the formatted traceback."""

import logging
import re

_MIN_LEN = 4  # shorter strings would mangle ordinary text
_secrets: set[str] = set()
# Shapes of keys and auth headers, for secrets that were never registered.
_PATTERNS = (
    re.compile(r"sk-[A-Za-z0-9_-]{8,}"),
    re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._~+/=-]{8,}"),
    re.compile(r"(?i)\b(x-api-key|authorization)(['\"]?\s*[:=]\s*['\"]?)[^\s'\",}]+"),
)
# A Telegram bot token, also as it sits in an API URL (`…/bot<token>/getUpdates`).
_TELEGRAM = re.compile(r"\d{6,}:[A-Za-z0-9_-]{30,}")
# A web token in its cookie (`recholl_token=…`) or in a `/web` link (`…/login#…`).
_WEB_TOKEN = re.compile(r"(recholl_token=\"?|/login#)[^\s;,'\"&]+")
# A token for the local agent (`/agent` in the bot).
_AGENT_TOKEN = re.compile(r"rcla_[A-Za-z0-9_-]{8,}")
MASK = "[REDACTED]"


def register_secret(value: str | None) -> None:
    if value and len(value) >= _MIN_LEN:
        _secrets.add(value)


def scrub(text: str) -> str:
    for secret in sorted(_secrets, key=len, reverse=True):
        text = text.replace(secret, MASK)
    text = _TELEGRAM.sub(MASK, text)
    text = _WEB_TOKEN.sub(rf"\1{MASK}", text)
    text = _AGENT_TOKEN.sub(MASK, text)
    text = _PATTERNS[0].sub(MASK, text)
    text = _PATTERNS[1].sub(rf"\1 {MASK}", text)
    return _PATTERNS[2].sub(rf"\1\2{MASK}", text)


_installed = False


def install_logging_redaction() -> None:
    """Idempotent. Call once at startup, before the first AI call."""
    global _installed
    if _installed:
        return
    _installed = True
    make = logging.getLogRecordFactory()

    def factory(*args, **kwargs) -> logging.LogRecord:
        record = make(*args, **kwargs)
        try:
            message = record.getMessage()
        except (TypeError, ValueError):  # a bad format call must not hide a secret in its args
            message = f"{record.msg} {record.args}"
        record.msg, record.args = scrub(message), None
        if record.exc_info and record.exc_info[0] is not None and not record.exc_text:
            record.exc_text = logging.Formatter().formatException(record.exc_info)
        if record.exc_text:
            record.exc_text = scrub(record.exc_text)
        if record.stack_info:
            record.stack_info = scrub(record.stack_info)
        return record

    logging.setLogRecordFactory(factory)

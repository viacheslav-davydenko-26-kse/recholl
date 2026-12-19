import logging
import traceback
from decimal import Decimal

import pytest

from recholl.ai.adapter import AiError, Completion, Request
from recholl.ai.config import AiConfig
from recholl.ai.guard import GuardedAdapter
from recholl.ai.redact import MASK, install_logging_redaction, scrub
from recholl.store.sqlite import SqliteStore

KEY = "sk-ant-api03-TESTKEY1234567890abcdef"


@pytest.fixture(autouse=True)
def _installed() -> None:
    install_logging_redaction()
    AiConfig.from_env({"AI_API_KEY": KEY})  # registers the key, as the app does at startup


class LeakyAdapter:
    """Fails like a careless HTTP client: the key is in the exception text."""

    model = "claude-haiku-5-5"

    def complete(self, request: Request) -> Completion:
        raise ConnectionError(f"401 for POST /v1/messages with x-api-key: {KEY}")


def test_key_is_not_in_the_exception_text() -> None:
    adapter = GuardedAdapter(LeakyAdapter(), SqliteStore(":memory:"), Decimal("2"))
    with pytest.raises(AiError) as info:
        adapter.complete(Request("s", "u", 100))
    exc = info.value
    assert KEY not in str(exc)
    assert exc.__context__ is None and exc.__cause__ is None  # the raw error is not kept
    assert KEY not in "".join(traceback.format_exception(exc))  # incl. __context__ and __cause__


def test_key_is_not_in_captured_logs(caplog: pytest.LogCaptureFixture) -> None:
    log = logging.getLogger("recholl.test")
    with caplog.at_level(logging.DEBUG):
        log.info("calling with key %s", KEY)
        log.info(f"calling with {KEY}")
        log.warning("header %(h)s", {"h": f"Authorization: Bearer {KEY}"})
        try:
            LeakyAdapter().complete(Request("s", "u", 1))
        except ConnectionError:
            log.exception("call failed")
        log.error("bad format %d", KEY)  # a broken format call must not leak either
    assert caplog.records and KEY not in caplog.text
    assert all(KEY not in r.getMessage() and KEY not in (r.exc_text or "") for r in caplog.records)
    assert MASK in caplog.text


def test_from_env_installs_the_log_filter_itself(monkeypatch: pytest.MonkeyPatch) -> None:
    from recholl.ai import redact

    monkeypatch.setattr(redact, "_installed", False)
    old = logging.getLogRecordFactory()
    try:
        AiConfig.from_env({"AI_API_KEY": KEY, "AI_BASE_URL": "http://u:hunter2pw@host/v1"})
        record = logging.getLogRecordFactory()("n", logging.INFO, "f", 1, f"k={KEY}", None, None)
        assert KEY not in record.getMessage()
        assert "hunter2pw" not in scrub("GET http://u:hunter2pw@host/v1")
    finally:
        logging.setLogRecordFactory(old)


def test_config_repr_hides_the_key() -> None:
    cfg = AiConfig.from_env({"AI_API_KEY": KEY, "AI_MONTHLY_BUDGET_USD": "0.50"})
    assert KEY not in repr(cfg) and cfg.budget == Decimal("0.50")


def test_scrub_catches_unregistered_key_shapes() -> None:
    other = "sk-proj-AbCdEf0123456789"
    assert other not in scrub(f"key={other}")
    assert "s3cr3tvalue" not in scrub("headers: {'x-api-key': 's3cr3tvalue'}")
    assert "abc123def456" not in scrub("Authorization: Bearer abc123def456")
    assert scrub("nothing secret here") == "nothing secret here"


@pytest.mark.parametrize(
    ("env", "message"),
    [
        ({"AI_MONTHLY_BUDGET_USD": "lots"}, "must be a number"),
        ({"AI_MONTHLY_BUDGET_USD": "-1"}, "0 or more"),
        ({"AI_PROVIDER": "gemini"}, "AI_PROVIDER"),
    ],
)
def test_bad_config_is_rejected(env: dict[str, str], message: str) -> None:
    with pytest.raises(AiError, match=message):
        AiConfig.from_env(env)


def test_config_defaults() -> None:
    cfg = AiConfig.from_env({})
    assert (cfg.provider, cfg.model, cfg.budget) == (
        "anthropic",
        "claude-haiku-5-5",
        Decimal("2.00"),
    )


def test_a_telegram_token_is_masked_even_if_never_registered() -> None:
    token = "9876543210" + ":" + "Zz_-9" * 7  # built here: no token-shaped text in the repo
    url = f"https://api.telegram.org/bot{token}/getUpdates"
    assert scrub(url) == f"https://api.telegram.org/bot{MASK}/getUpdates"
    assert scrub("due 2026-12-13T09:00:00") == "due 2026-12-13T09:00:00"


def test_a_web_token_is_masked_in_a_cookie_and_in_a_link() -> None:
    token = "Ab_-" * 11  # the shape of secrets.token_urlsafe(32), never issued or registered
    cookie = f"Cookie: theme=dark; recholl_token={token}; other=1"
    assert scrub(cookie) == f"Cookie: theme=dark; recholl_token={MASK}; other=1"
    link = f"open http://127.0.0.1:8000/login#{token} today"
    assert scrub(link) == f"open http://127.0.0.1:8000/login#{MASK} today"
    assert token not in scrub(f'set-cookie: recholl_token="{token}"; HttpOnly')
    assert scrub("GET /login HTTP/1.1") == "GET /login HTTP/1.1"

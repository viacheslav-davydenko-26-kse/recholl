import json
import re
from decimal import Decimal
from pathlib import Path

import httpx2
import pytest

from recholl.ai import http
from recholl.ai.adapter import AiError, BudgetExceeded, Request
from recholl.ai.config import AiConfig
from recholl.ai.factory import build_adapter
from recholl.ai.redact import install_logging_redaction
from recholl.ai.usage import UsageRow
from recholl.store.sqlite import SqliteStore

KEY = "sk-ant-api03-PROVIDERKEY0987654321zz"
REQ = Request(system="sys", user="user text", max_tokens=300)


def config(**env: str) -> AiConfig:
    install_logging_redaction()
    return AiConfig.from_env({"AI_API_KEY": KEY, **env})


class Server:
    """A mocked transport that counts requests and replays canned responses."""

    def __init__(self, *responses: httpx2.Response) -> None:
        self.responses, self.seen = list(responses), []

    def client(self) -> httpx2.Client:
        def handler(request: httpx2.Request) -> httpx2.Response:
            self.seen.append(request)
            return self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]

        return httpx2.Client(transport=httpx2.MockTransport(handler))


def anthropic_ok(text: str = "hi", **extra) -> httpx2.Response:
    body = {
        "content": [{"type": "thinking", "thinking": ""}, {"type": "text", "text": text}],
        "usage": {"input_tokens": 800, "output_tokens": 60},
        "stop_reason": "end_turn",
        **extra,
    }
    return httpx2.Response(200, json=body)


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(http.time, "sleep", lambda s: None)


def test_anthropic_request_shape_and_reply() -> None:
    server = Server(anthropic_ok("ok"))
    adapter = build_adapter(config(), SqliteStore(":memory:"), server.client())
    done = adapter.complete(REQ)
    (req,) = server.seen
    assert str(req.url) == "https://api.anthropic.com/v1/messages"
    assert req.headers["x-api-key"] == KEY and "anthropic-version" in req.headers
    body = json.loads(req.content)
    assert body["model"] == "claude-haiku-5-5" and body["max_tokens"] == 300
    assert body["system"] == "sys" and body["messages"] == [
        {"role": "user", "content": "user text"}
    ]
    assert body["thinking"] == {"type": "disabled"}
    assert not {"temperature", "top_p", "top_k"} & body.keys()
    assert (done.text, done.tokens_in, done.tokens_out) == ("ok", 800, 60)
    assert done.cost == Decimal("0.00011")  # 800 * 0.10/M + 60 * 0.50/M


def test_openai_compat_request_shape_and_reply() -> None:
    reply = {
        "choices": [{"message": {"content": "yo"}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 50, "completion_tokens": 5},
    }
    server = Server(httpx2.Response(200, json=reply))
    cfg = config(
        AI_PROVIDER="openai_compat",
        AI_MODEL="gpt-x",
        AI_BASE_URL="http://localhost:11434/v1/",
        AI_PRICE_IN_PER_MTOK="0",
        AI_PRICE_OUT_PER_MTOK="0",
    )
    done = build_adapter(cfg, SqliteStore(":memory:"), server.client()).complete(REQ)
    (req,) = server.seen
    assert str(req.url) == "http://localhost:11434/v1/chat/completions"
    assert req.headers["authorization"] == f"Bearer {KEY}"
    body = json.loads(req.content)
    assert [m["role"] for m in body["messages"]] == ["system", "user"]
    assert (done.text, done.tokens_in, done.tokens_out, done.cost) == ("yo", 50, 5, 0)


def test_unpriced_model_is_refused_before_any_request() -> None:
    server = Server(httpx2.Response(200, json={}))
    cfg = config(AI_PROVIDER="openai_compat", AI_MODEL="gpt-x")
    with pytest.raises(AiError, match="AI_PRICE_IN_PER_MTOK"):
        build_adapter(cfg, SqliteStore(":memory:"), server.client()).complete(REQ)
    assert server.seen == []


def test_budget_exceeded_makes_no_http_request_through_the_real_client() -> None:
    server, store = Server(anthropic_ok()), SqliteStore(":memory:")
    from datetime import UTC, datetime

    store.add(
        UsageRow(datetime.now(UTC).date(), "grade", "claude-haiku-5-5", 0, 0, Decimal("0.01"))
    )
    adapter = build_adapter(config(AI_MONTHLY_BUDGET_USD="0.01"), store, server.client())
    for _ in range(2):
        with pytest.raises(BudgetExceeded):
            adapter.complete(REQ)
    assert server.seen == [] and len(store.notices()) == 1


def test_retries_429_then_succeeds_and_gives_up_after_the_limit() -> None:
    server = Server(httpx2.Response(429, json={"error": {"message": "slow down"}}), anthropic_ok())
    done = build_adapter(config(), SqliteStore(":memory:"), server.client()).complete(REQ)
    assert done.text == "hi" and len(server.seen) == 2
    down = Server(httpx2.Response(503, text="down"))
    with pytest.raises(AiError, match="HTTP 503"):
        build_adapter(config(), SqliteStore(":memory:"), down.client()).complete(REQ)
    assert len(down.seen) == 3  # 1 try + 2 retries


def test_client_errors_are_not_retried() -> None:
    server = Server(httpx2.Response(400, json={"error": {"message": "bad request"}}))
    with pytest.raises(AiError, match="HTTP 400: bad request"):
        build_adapter(config(), SqliteStore(":memory:"), server.client()).complete(REQ)
    assert len(server.seen) == 1


def test_key_is_not_in_provider_errors(caplog: pytest.LogCaptureFixture) -> None:
    echo = httpx2.Response(401, json={"error": {"message": f"invalid key {KEY}"}})
    server = Server(echo)
    with pytest.raises(AiError) as info:
        build_adapter(config(), SqliteStore(":memory:"), server.client()).complete(REQ)
    assert KEY not in str(info.value) and "HTTP 401" in str(info.value)

    def boom(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("connection refused", request=request)

    client = httpx2.Client(transport=httpx2.MockTransport(boom))
    with pytest.raises(AiError) as info:
        build_adapter(config(), SqliteStore(":memory:"), client).complete(REQ)
    exc = info.value
    assert KEY not in str(exc) and exc.__context__ is None and exc.__cause__ is None
    assert KEY not in caplog.text


def test_refusal_and_cut_off_replies_are_billed_but_unusable() -> None:
    store = SqliteStore(":memory:")
    refusal = httpx2.Response(
        200,
        json={
            "content": [],
            "stop_reason": "refusal",
            "usage": {"input_tokens": 90, "output_tokens": 1},
        },
    )
    with pytest.raises(AiError, match="declined"):
        build_adapter(config(), store, Server(refusal).client()).complete(REQ)
    cut = httpx2.Response(
        200,
        json={
            "content": [{"type": "thinking", "thinking": ""}],
            "stop_reason": "max_tokens",
            "usage": {"input_tokens": 100, "output_tokens": 300},
        },
    )
    with pytest.raises(AiError, match="max_tokens"):
        build_adapter(config(), store, Server(cut).client()).complete(REQ)
    assert [(r.tokens_in, r.tokens_out) for r in store.usage_rows()] == [(90, 1), (100, 300)]


def test_missing_key_is_a_clear_error_and_no_request() -> None:
    server = Server(anthropic_ok())
    cfg = AiConfig.from_env({})
    with pytest.raises(AiError, match="AI_API_KEY is not set"):
        build_adapter(cfg, SqliteStore(":memory:"), server.client()).complete(REQ)
    assert server.seen == []


def test_providers_are_only_reached_through_the_factory() -> None:
    root = Path(__file__).parent.parent / "src" / "recholl"
    pattern = re.compile(
        r"recholl\.ai\.(anthropic|openai_compat)"
        r"|from recholl\.ai import .*\b(anthropic|openai_compat)\b"
    )
    offenders = [
        str(p.relative_to(root))
        for p in root.rglob("*.py")
        if p.parent.name != "ai" and pattern.search(p.read_text(encoding="utf-8"))
    ]
    assert offenders == []


def test_thinking_is_sent_and_long_replies_get_a_longer_timeout() -> None:
    server = Server(anthropic_ok())
    adapter = build_adapter(config(), SqliteStore(":memory:"), server.client())
    adapter.complete(Request("sys", "text", max_tokens=16_000, thinking=True))
    adapter.complete(REQ)
    long, short = server.seen
    assert json.loads(long.content)["thinking"] == {"type": "adaptive"}
    assert (long.extensions["timeout"]["read"], short.extensions["timeout"]["read"]) == (400, 60)


def test_a_read_timeout_is_not_retried() -> None:
    seen = []

    def slow(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        raise httpx2.ReadTimeout("too slow", request=request)

    client = httpx2.Client(transport=httpx2.MockTransport(slow))
    with pytest.raises(AiError, match="ReadTimeout"):
        build_adapter(config(), SqliteStore(":memory:"), client).complete(REQ)
    assert len(seen) == 1  # it may have been billed

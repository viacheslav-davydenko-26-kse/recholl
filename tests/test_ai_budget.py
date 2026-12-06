from datetime import date
from decimal import Decimal

import pytest

from recholl.ai.adapter import AiError, BudgetExceeded, Completion, Request
from recholl.ai.guard import GuardedAdapter
from recholl.ai.pricing import PRICES, cost, estimate_input_tokens, price_for, worst_case
from recholl.ai.usage import UsageRow
from recholl.store.sqlite import SqliteStore

DAY = date(2026, 12, 6)
HAIKU = PRICES["claude-haiku-5-5"]


class Transport:
    """Stands in for the HTTP layer: counts the requests that would have been sent."""

    def __init__(self) -> None:
        self.requests = 0


class CountingAdapter:
    model = "claude-haiku-5-5"

    def __init__(self, transport: Transport, reply: Completion | Exception) -> None:
        self.transport, self.reply = transport, reply

    def complete(self, request: Request) -> Completion:
        self.transport.requests += 1
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply


def guarded(budget: str, spent: str = "0", reply: Completion | Exception | None = None):
    transport, store = Transport(), SqliteStore(":memory:")
    if Decimal(spent):
        store.add(UsageRow(DAY, "grade", "claude-haiku-5-5", 0, 0, Decimal(spent)))
    inner = CountingAdapter(transport, reply or Completion('{"score": 1}', 700, 40))
    return GuardedAdapter(inner, store, Decimal(budget), today=lambda: DAY), transport, store


REQ = Request(system="You grade answers.", user="Question and answer", max_tokens=400)


def test_budget_spent_refuses_without_http_and_notifies_once() -> None:
    adapter, transport, store = guarded(budget="0.01", spent="0.01")
    for _ in range(3):
        with pytest.raises(BudgetExceeded):
            adapter.complete(REQ)
    assert transport.requests == 0
    assert len(store.notices()) == 1
    assert store.notices()[0].kind == "budget_exceeded" and store.notices()[0].month == "2026-12"


def test_notice_comes_again_next_month() -> None:
    transport, store = Transport(), SqliteStore(":memory:")
    days = [date(2026, 12, 31), date(2027, 1, 1)]
    adapter = GuardedAdapter(
        CountingAdapter(transport, Completion("x", 1, 1)),
        store,
        Decimal("0"),
        today=lambda: days.pop(0),
    )
    for _ in range(2):
        with pytest.raises(BudgetExceeded):
            adapter.complete(REQ)
    assert [n.month for n in store.notices()] == ["2026-12", "2027-01"]


def test_call_under_budget_is_logged_with_real_cost() -> None:
    adapter, transport, store = guarded(budget="2.00")
    adapter.complete(REQ)
    assert transport.requests == 1
    (row,) = store.usage_rows()
    assert (row.purpose, row.tokens_in, row.tokens_out) == ("grade", 700, 40)
    assert row.cost == cost(HAIKU, 700, 40) == Decimal("0.00009")
    assert store.spent("2026-12") == row.cost and not store.notices()


def test_guard_blocks_when_the_worst_case_would_pass_the_budget() -> None:
    # $0.0001 left: the real cost would be $0.00009, but the worst case (400 out) is higher.
    adapter, transport, store = guarded(budget="0.0003", spent="0.0001")
    estimate = worst_case(HAIKU, estimate_input_tokens(REQ.system, REQ.user), REQ.max_tokens)
    assert Decimal("0.0001") + estimate > Decimal("0.0003")
    with pytest.raises(BudgetExceeded):
        adapter.complete(REQ)
    assert transport.requests == 0


def test_other_months_do_not_count() -> None:
    transport, store = Transport(), SqliteStore(":memory:")
    store.add(UsageRow(date(2026, 11, 30), "grade", "claude-haiku-5-5", 0, 0, Decimal("5")))
    adapter = GuardedAdapter(
        CountingAdapter(transport, Completion("x", 1, 1)), store, Decimal("2"), today=lambda: DAY
    )
    adapter.complete(REQ)
    assert transport.requests == 1


def test_unknown_model_fails_closed() -> None:
    transport, store = Transport(), SqliteStore(":memory:")
    inner = CountingAdapter(transport, Completion("x", 1, 1))
    inner.model = "mystery-1"
    with pytest.raises(AiError, match="no price"):
        GuardedAdapter(inner, store, Decimal("2")).complete(REQ)
    assert transport.requests == 0 and price_for("claude-haiku-5-5") is HAIKU


def test_long_prompts_use_the_higher_haiku_tier() -> None:
    assert cost(HAIKU, 100_000, 0) == Decimal("0.01")
    assert cost(HAIKU, 100_001, 0) == Decimal("0.0500005")
    assert cost(HAIKU, 1000, 1000) == Decimal("0.0006")


def test_provider_exceptions_are_wrapped() -> None:
    adapter, _, store = guarded(budget="2", reply=RuntimeError("boom"))
    with pytest.raises(AiError, match="RuntimeError: boom"):
        adapter.complete(REQ)
    assert not store.usage_rows()  # a failed call is not logged as spend


def test_provider_error_leaves_no_raw_context() -> None:
    adapter, _, _ = guarded(budget="2", reply=RuntimeError("secret detail"))
    with pytest.raises(AiError) as info:
        adapter.complete(REQ)
    assert info.value.__context__ is None and info.value.__cause__ is None


def test_max_tokens_must_be_positive() -> None:
    with pytest.raises(ValueError, match="max_tokens"):
        Request("s", "u", 0)


def test_estimate_counts_utf8_bytes() -> None:
    assert estimate_input_tokens("日本語") == 9 + 64  # 3 characters, 9 bytes


def test_in_flight_calls_count_against_the_budget() -> None:
    estimate = worst_case(HAIKU, estimate_input_tokens(REQ.system, REQ.user), REQ.max_tokens)
    transport, store = Transport(), SqliteStore(":memory:")
    adapter = GuardedAdapter(
        CountingAdapter(transport, Completion("x", 1, 1)),
        store,
        estimate * Decimal("1.5"),  # room for one worst-case call, not two
        today=lambda: DAY,
    )

    class Reentrant(CountingAdapter):
        def complete(self, request: Request) -> Completion:
            with pytest.raises(BudgetExceeded):  # a second call while the first is in flight
                adapter.complete(request)
            return super().complete(request)

    adapter.inner = Reentrant(transport, Completion("x", 1, 1))
    adapter.complete(REQ)
    assert transport.requests == 1
    adapter.complete(REQ)  # the reservation was released: this one is fine again
    assert transport.requests == 2


def test_budget_month_is_utc() -> None:
    from recholl.ai.guard import utc_today

    assert (
        utc_today().isoformat()
        == __import__("datetime").datetime.now(__import__("datetime").UTC).date().isoformat()
    )

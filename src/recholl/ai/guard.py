"""The budget guard: the only way the rest of the app reaches a provider."""

import logging
import threading
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, date, datetime
from decimal import Decimal

from recholl.ai.adapter import Adapter, AiError, BudgetExceeded, Completion, Request
from recholl.ai.pricing import PRICES, Price, cost, estimate_input_tokens, price_for, worst_case
from recholl.ai.usage import Notice, UsageRow, UsageStore, month_of

log = logging.getLogger(__name__)

BACKGROUND_SHARE = Decimal("0.9")  # of the budget; the rest is only for grading


def utc_today() -> date:
    """The budget month is the UTC month, the same on every host (Docker is usually UTC)."""
    return datetime.now(UTC).date()


class GuardedAdapter:
    """Before each call: worst-case cost = prompt estimate + `max_tokens` at the output price.
    If spent + that estimate is over the budget, make no request, notify once, raise.
    Generation and the note check stop at 90 % of it, so grading always has something left."""

    def __init__(
        self,
        inner: Adapter,
        store: UsageStore,
        budget: Decimal,
        prices: dict[str, Price] | None = None,
        today: Callable[[], date] = utc_today,
    ) -> None:
        self.inner, self.store, self.budget = inner, store, budget
        self.prices = PRICES if prices is None else prices
        self.today = today
        self.model = inner.model
        self._lock = threading.Lock()
        self._reserved = Decimal(0)  # worst-case cost of calls in flight

    def complete(self, request: Request) -> Completion:
        price = price_for(self.model, self.prices)
        day = self.today()
        month = month_of(day)
        tokens = estimate_input_tokens(request.system, request.user)
        estimate = worst_case(price, tokens, request.max_tokens)
        with self._lock:  # check and reserve together, so two threads can't both pass
            spent = self.store.spent(month) + self._reserved
            grading = request.purpose == "grade"
            if spent + estimate > self.budget * (1 if grading else BACKGROUND_SHARE):
                text = f"spent ${spent:.4f} of ${self.budget:.2f}, "
                text += f"next call could cost up to ${estimate:.4f}. "
                if grading:
                    kind = "budget_exceeded"
                    text = f"AI budget for {month} reached: {text}Paid calls are stopped."
                else:
                    kind = f"background_paused:{self.budget}"  # a raised limit can be reached too
                    text = (
                        f"AI budget for {month} is nearly used up: {text}Writing questions and "
                        f"checking notes are paused; the last {1 - BACKGROUND_SHARE:.0%} is kept "
                        "for grading your answers."
                    )
                if self.store.add_notice(Notice(kind, month, text)):
                    log.warning(text)
                refused = BudgetExceeded(text)
            else:
                refused = None
                self._reserved += estimate
        if refused:
            raise refused
        failure = ""
        try:
            done = self.inner.complete(request)
        except AiError as exc:
            if exc.usage:  # billed but unusable (refusal, cut off): still counts as spend
                self._log(request, day, price, *exc.usage)
            raise
        except Exception as exc:  # providers must raise AiError; never leak a raw HTTP error
            failure = f"{type(exc).__name__}: {exc}"
        finally:
            with self._lock:
                self._reserved -= estimate
        if failure:
            raise AiError(failure)  # outside the except block: no raw error in __context__
        spent_now = self._log(request, day, price, done.tokens_in, done.tokens_out)
        return replace(done, cost=spent_now)

    def _log(self, request: Request, day: date, price: Price, tin: int, tout: int) -> Decimal:
        amount = cost(price, tin, tout)
        self.store.add(UsageRow(day, request.purpose, self.model, tin, tout, amount))
        return amount

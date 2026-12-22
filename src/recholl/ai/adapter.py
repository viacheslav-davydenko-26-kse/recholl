"""The thin interface every AI provider implements. Callers use `Adapter` only."""

from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

from recholl.ai.redact import scrub


class AiError(Exception):
    """Any AI failure. The message is scrubbed of registered secrets before it is stored."""

    def __init__(self, message: str = "", usage: tuple[int, int] | None = None) -> None:
        super().__init__(scrub(message))
        self.usage = usage  # (tokens_in, tokens_out) when the provider billed a failed call


class BudgetExceeded(AiError):
    """The worst-case cost of a call would pass the monthly budget; no request was made."""


@dataclass(frozen=True)
class Request:
    system: str
    user: str
    max_tokens: int
    purpose: str = "grade"  # grade | generate | check (the AiUsage `purpose`)
    thinking: bool = (
        False  # let the model think first; billed as output, inside max_tokens (Anthropic only)
    )

    def __post_init__(self) -> None:
        if self.max_tokens < 1:  # a zero would zero the worst-case estimate
            raise ValueError("max_tokens must be at least 1")


@dataclass(frozen=True)
class Completion:
    text: str
    tokens_in: int
    tokens_out: int
    cost: Decimal | None = None  # filled in by the guard


class Adapter(Protocol):
    model: str

    def complete(self, request: Request) -> Completion:
        """Send one request. Raises `AiError` (never a provider or HTTP exception)."""

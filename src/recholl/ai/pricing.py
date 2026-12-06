"""Price table and cost maths. Money is `Decimal`: never compare floats against a budget.

Prices: USD per million tokens, from the provider's docs (dates in docs/decisions.md)."""

from dataclasses import dataclass
from decimal import Decimal

from recholl.ai.adapter import AiError

MTOK = Decimal(1_000_000)


@dataclass(frozen=True)
class Price:
    input: Decimal  # per MTok
    output: Decimal
    long_input: Decimal | None = None  # used when the prompt is over `long_over` tokens
    long_output: Decimal | None = None
    long_over: int = 100_000


PRICES: dict[str, Price] = {
    # Checked 2026-12-06: https://platform.claude.com/docs/en/about-claude/pricing
    "claude-haiku-5-5": Price(
        Decimal("0.10"), Decimal("0.50"), long_input=Decimal("0.50"), long_output=Decimal("2.50")
    ),
}
DEFAULT_MODEL = "claude-haiku-5-5"


def price_for(model: str, table: dict[str, Price] | None = None) -> Price:
    prices = PRICES if table is None else table
    if model not in prices:
        # Fail closed: an unpriced call could not be counted against the budget.
        raise AiError(
            f"no price for model {model!r}: add it to ai/pricing.py or set "
            "AI_PRICE_IN_PER_MTOK and AI_PRICE_OUT_PER_MTOK"
        )
    return prices[model]


def _rates(price: Price, tokens_in: int) -> tuple[Decimal, Decimal]:
    if price.long_input is not None and price.long_output is not None:
        if tokens_in > price.long_over:
            return price.long_input, price.long_output
    return price.input, price.output


def cost(price: Price, tokens_in: int, tokens_out: int) -> Decimal:
    rate_in, rate_out = _rates(price, tokens_in)
    return (rate_in * tokens_in + rate_out * tokens_out) / MTOK


def estimate_input_tokens(*texts: str) -> int:
    """A deliberate over-count: one token per UTF-8 byte is never below a tokenizer's real
    count (a token is at least one byte), plus a margin for message framing."""
    return sum(len(t.encode()) for t in texts) + 64


def worst_case(price: Price, input_tokens: int, max_tokens: int) -> Decimal:
    """Cost if the prompt is `input_tokens` and the reply fills `max_tokens`."""
    return cost(price, input_tokens, max_tokens)

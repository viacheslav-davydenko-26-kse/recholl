"""AI settings from env (design §3 Config). The key is never shown by `repr`."""

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from recholl.ai.adapter import AiError
from recholl.ai.pricing import DEFAULT_MODEL
from recholl.ai.redact import install_logging_redaction, register_secret

PROVIDERS = ("anthropic", "openai_compat")
DEFAULT_BUDGET = Decimal("2.00")


@dataclass(frozen=True)
class AiConfig:
    provider: str = "anthropic"
    model: str = DEFAULT_MODEL
    base_url: str = ""  # empty = the provider's default endpoint
    budget: Decimal = DEFAULT_BUDGET  # USD per month
    api_key: str = field(default="", repr=False)
    price_in: Decimal | None = None  # USD per MTok, for models not in the built-in table
    price_out: Decimal | None = None

    @property
    def enabled(self) -> bool:
        """A key is set, or a local OpenAI-compatible server that needs none (Ollama)."""
        return bool(self.api_key or (self.provider == "openai_compat" and self.base_url))

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "AiConfig":
        env = os.environ if env is None else env
        try:
            budget = Decimal(env.get("AI_MONTHLY_BUDGET_USD") or DEFAULT_BUDGET)
        except InvalidOperation:
            raise AiError("AI_MONTHLY_BUDGET_USD must be a number, e.g. 2.00") from None
        if not budget.is_finite() or budget < 0:
            raise AiError("AI_MONTHLY_BUDGET_USD must be 0 or more")
        provider = env.get("AI_PROVIDER") or "anthropic"
        if provider not in PROVIDERS:
            raise AiError(f"AI_PROVIDER must be one of {', '.join(PROVIDERS)}")
        prices = []
        for name in ("AI_PRICE_IN_PER_MTOK", "AI_PRICE_OUT_PER_MTOK"):
            try:
                prices.append(Decimal(env[name]) if env.get(name) else None)
            except InvalidOperation:
                raise AiError(f"{name} must be a number") from None
        if (prices[0] is None) != (prices[1] is None) or any(
            p is not None and p < 0 for p in prices
        ):
            raise AiError("set both AI_PRICE_IN_PER_MTOK and AI_PRICE_OUT_PER_MTOK, 0 or more")
        key = env.get("AI_API_KEY", "")
        base_url = env.get("AI_BASE_URL", "")
        # Loading a key is the moment it can first leak, so the log filter goes in here.
        install_logging_redaction()
        register_secret(key)
        if "@" in base_url:  # user:password@host
            register_secret(base_url)
        return cls(
            provider=provider,
            model=env.get("AI_MODEL") or DEFAULT_MODEL,
            base_url=base_url,
            budget=budget,
            api_key=key,
            price_in=prices[0],
            price_out=prices[1],
        )

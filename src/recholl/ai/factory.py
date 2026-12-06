"""The only way to get an adapter: it is always behind the budget guard."""

import logging
from decimal import Decimal

import httpx2

from recholl.ai.adapter import Adapter
from recholl.ai.anthropic import AnthropicAdapter
from recholl.ai.config import AiConfig
from recholl.ai.guard import GuardedAdapter
from recholl.ai.openai_compat import OpenAICompatAdapter
from recholl.ai.pricing import PRICES, Price
from recholl.ai.usage import UsageStore

log = logging.getLogger(__name__)


def build_adapter(
    config: AiConfig, store: UsageStore, client: httpx2.Client | None = None
) -> GuardedAdapter:
    inner: Adapter
    if config.provider == "anthropic":
        inner = AnthropicAdapter(config, client)
    else:
        inner = OpenAICompatAdapter(config, client)
    prices = dict(PRICES)
    if config.price_in is not None and config.price_out is not None:
        if config.model in prices:
            log.warning("AI_PRICE_* replaces the built-in price of %s", config.model)
        prices[config.model] = Price(Decimal(config.price_in), Decimal(config.price_out))
    return GuardedAdapter(inner, store, config.budget, prices=prices)

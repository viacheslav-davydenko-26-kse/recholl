"""Anthropic Messages API client (checked against the docs on 2026-12-06)."""

import httpx2

from recholl.ai.adapter import AiError, Completion, Request
from recholl.ai.config import AiConfig
from recholl.ai.http import new_client, post_json, timeout_for

VERSION = "2026-10-21"  # the `anthropic-version` header shown in the platform docs


class AnthropicAdapter:
    def __init__(self, config: AiConfig, client: httpx2.Client | None = None) -> None:
        self.model = config.model
        self._key = config.api_key
        base = (config.base_url or "https://api.anthropic.com").rstrip("/")
        self._url = f"{base}/v1/messages"
        self._client = client or new_client()

    def complete(self, request: Request) -> Completion:
        if not self._key:
            raise AiError("AI_API_KEY is not set")
        body = {
            "model": self.model,
            "max_tokens": request.max_tokens,
            "system": request.system,
            "messages": [{"role": "user", "content": request.user}],
            # Haiku 5.5 thinks by default and thinking is billed as output: off unless asked for.
            "thinking": {"type": "adaptive" if request.thinking else "disabled"},
        }
        headers = {
            "x-api-key": self._key,
            "anthropic-version": VERSION,
            "content-type": "application/json",
        }
        data = post_json(self._client, self._url, headers, body, timeout=timeout_for(request))
        usage = data.get("usage") or {}
        # Caching isn't used. If it is turned on, cache writes cost more than this counts.
        tin = sum(
            int(usage.get(k) or 0)
            for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
        )
        tout = int(usage.get("output_tokens") or 0)
        blocks = data.get("content") or []  # pick by type, never by position
        text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
        stop = data.get("stop_reason")
        if stop == "refusal":
            raise AiError("the model declined the request", usage=(tin, tout))
        if not text.strip():
            raise AiError(f"empty reply (stop_reason={stop})", usage=(tin, tout))
        return Completion(text, tin, tout)

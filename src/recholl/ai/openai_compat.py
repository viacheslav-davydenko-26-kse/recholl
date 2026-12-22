"""OpenAI-compatible chat completions (OpenAI, OpenRouter, Ollama: set AI_BASE_URL)."""

import httpx2

from recholl.ai.adapter import AiError, Completion, Request
from recholl.ai.config import AiConfig
from recholl.ai.http import new_client, post_json, timeout_for


class OpenAICompatAdapter:
    def __init__(self, config: AiConfig, client: httpx2.Client | None = None) -> None:
        self.model = config.model
        self._key = config.api_key
        base = (config.base_url or "https://api.openai.com/v1").rstrip("/")
        self._url = f"{base}/chat/completions"
        self._client = client or new_client()

    def complete(self, request: Request) -> Completion:
        body = {
            "model": self.model,
            "max_tokens": request.max_tokens,
            "messages": [
                {"role": "system", "content": request.system},
                {"role": "user", "content": request.user},
            ],
        }
        headers = {"content-type": "application/json"}
        if self._key:  # a local Ollama needs no key
            headers["authorization"] = f"Bearer {self._key}"
        data = post_json(self._client, self._url, headers, body, timeout=timeout_for(request))
        usage = data.get("usage") or {}
        tin, tout = int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0)
        choices = data.get("choices") or [{}]
        text = (choices[0].get("message") or {}).get("content") or ""
        if not text.strip():
            reason = choices[0].get("finish_reason")
            raise AiError(f"empty reply (finish_reason={reason})", usage=(tin, tout))
        return Completion(text, tin, tout)

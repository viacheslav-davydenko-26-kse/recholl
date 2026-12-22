"""One POST with bounded retries. Errors never carry headers, URLs or request objects."""

import time
from collections.abc import Callable
from typing import Any

import httpx2

from recholl.ai.adapter import AiError, Request

RETRY_STATUS = {429, 500, 502, 503, 504, 529}


def new_client() -> httpx2.Client:
    return httpx2.Client(timeout=httpx2.Timeout(60.0, connect=10.0))


def timeout_for(request: Request) -> httpx2.Timeout:
    """Long replies need longer: a call that times out may be billed without being counted."""
    return httpx2.Timeout(max(60.0, request.max_tokens / 40), connect=10.0)


def _detail(resp: httpx2.Response) -> str:
    try:
        err = resp.json()["error"]
        return str(err["message"] if isinstance(err, dict) else err)[:200]
    except (ValueError, KeyError, TypeError):
        return resp.text[:200]


def post_json(
    client: httpx2.Client,
    url: str,
    headers: dict[str, str],
    body: dict[str, Any],
    *,
    timeout: httpx2.Timeout | None = None,
    retries: int = 2,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    for attempt in range(retries + 1):
        problem = ""
        try:
            resp = client.post(url, headers=headers, json=body, timeout=timeout or client.timeout)
        except httpx2.HTTPError as exc:  # exc.request holds the key header: don't keep exc
            problem = f"{type(exc).__name__} while calling the AI provider"
            if isinstance(exc, httpx2.ReadTimeout):
                break  # it may be billed, and we can't count it: don't pay for it again
        else:
            if resp.status_code < 400:
                try:
                    data = resp.json()
                except ValueError:
                    raise AiError("the AI provider sent a reply that is not JSON") from None
                if not isinstance(data, dict):
                    raise AiError("the AI provider sent an unexpected reply")
                return data
            problem = f"the AI provider returned HTTP {resp.status_code}: {_detail(resp)}"
            if resp.status_code not in RETRY_STATUS:
                break
        if attempt < retries:
            sleep(2.0**attempt)
    raise AiError(problem)

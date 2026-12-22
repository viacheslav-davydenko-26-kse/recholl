"""`GENERATION_MODE` and `GENERATION_TIMING` (design §3 Config)."""

import os
from collections.abc import Mapping

MODE, TIMING = "GENERATION_MODE", "GENERATION_TIMING"
MODES = ("local_agent", "server_api")  # the first is the default
TIMINGS = ("batch_on_pull", "daily")


def _choice(name: str, allowed: tuple[str, ...], env: Mapping[str, str] | None) -> str:
    value = (os.environ if env is None else env).get(name, "").strip().lower() or allowed[0]
    if value not in allowed:
        raise ValueError(f"{name} must be {' or '.join(allowed)}")
    return value


def generation_mode(env: Mapping[str, str] | None = None) -> str:
    return _choice(MODE, MODES, env)


def generation_timing(env: Mapping[str, str] | None = None) -> str:
    return _choice(TIMING, TIMINGS, env)

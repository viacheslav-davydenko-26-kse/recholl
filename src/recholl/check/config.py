"""The `CHECK_NOTE_ERRORS` switch (design §3 Config). Off by default."""

import os
from collections.abc import Mapping

NAME = "CHECK_NOTE_ERRORS"
_ON, _OFF = {"1", "true", "yes", "on"}, {"", "0", "false", "no", "off"}


def check_note_errors(env: Mapping[str, str] | None = None) -> bool:
    value = (os.environ if env is None else env).get(NAME, "").strip().lower()
    if value not in _ON | _OFF:
        raise ValueError(f"{NAME} must be on or off")
    return value in _ON

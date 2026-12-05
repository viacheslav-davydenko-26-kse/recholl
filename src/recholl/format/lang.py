"""A note's language from its Cyrillic share of letters, code left out (decisions: M2 format v1)."""

import re
from collections.abc import Iterable

FENCE = re.compile(r"^\s*(`{3,}|~{3,})")
INLINE_CODE = re.compile(r"(`+).+?\1", re.S)
MIN_LETTERS = 10


def _without_code(text: str) -> str:
    kept, fence = [], None
    for line in text.split("\n"):
        m = FENCE.match(line)
        if fence is None and m:
            fence = m[1]
        elif fence is not None:
            if (
                m
                and m[1][0] == fence[0]
                and len(m[1]) >= len(fence)
                and not line[m.end() :].strip()
            ):
                fence = None
        else:
            kept.append(line)
    return INLINE_CODE.sub(" ", "\n".join(kept))


def cyrillic_share(text: str) -> float | None:
    """Share of Cyrillic letters outside code; None if fewer than MIN_LETTERS letters."""
    letters = [c for c in _without_code(text) if c.isalpha()]
    if len(letters) < MIN_LETTERS:
        return None
    return sum("Ѐ" <= c <= "ӿ" for c in letters) / len(letters)


def note_language(texts: Iterable[str]) -> str | None:
    """`uk` if at least half the letters of a note's card texts are Cyrillic, else `en`."""
    share = cyrillic_share("\n\n".join(texts))
    return None if share is None else ("uk" if share >= 0.5 else "en")

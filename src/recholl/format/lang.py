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


PROMPT_UK_MIN = 0.2  # a uk prompt may be mostly Latin identifiers, but needs some Ukrainian
PROMPT_EN_MAX = 0.7  # an en prompt may quote Ukrainian words, but not be mostly Ukrainian


def prompt_language(prompt: str, language: str) -> str | None:
    """The language a prompt clearly reads as, if that contradicts `language`; else None.

    One-sided and loose on purpose: Ukrainian prompts name Python methods and English
    terms without backticks, and English vocabulary prompts may quote Ukrainian words.
    """
    share = cyrillic_share(prompt)
    if share is None:
        return None
    if language == "uk" and share < PROMPT_UK_MIN:
        return "en"
    if language == "en" and share >= PROMPT_EN_MAX:
        return "uk"
    return None


def note_language(texts: Iterable[str]) -> str | None:
    """`uk` if at least half the letters of a note's card texts are Cyrillic, else `en`."""
    share = cyrillic_share("\n\n".join(texts))
    return None if share is None else ("uk" if share >= 0.5 else "en")

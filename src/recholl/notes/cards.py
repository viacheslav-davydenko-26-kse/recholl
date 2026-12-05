"""ParsedNote → cards: size rules, merging, IDs and content hashes."""

from pathlib import Path

from recholl.notes.model import Card, ParsedNote


def split_cards(note: ParsedNote, note_path: str) -> list[Card]:
    """Split one parsed note into cards. `note_path` is relative POSIX, NFC."""
    raise NotImplementedError


def cards_for_dir(root: Path) -> list[Card]:
    """Cards for every note `iter_notes(root)` yields, in that order. Read-only."""
    raise NotImplementedError

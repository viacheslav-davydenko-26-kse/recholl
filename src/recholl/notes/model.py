"""Data shapes shared by the parser, the splitter and the CLI."""

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True, slots=True)
class Block:
    """One block of a section's own text. Code blocks and tables are never split."""

    kind: Literal["para", "code", "table"]
    text: str


@dataclass(frozen=True, slots=True)
class Section:
    """Text under one heading, without its sub-headings' text.

    `heading` is the heading path from H1 down; `()` is the text before the first heading.
    `had_embed` is true when an embed or image was removed from this section.
    """

    heading: tuple[str, ...]
    level: int
    blocks: tuple[Block, ...]
    had_embed: bool


@dataclass(frozen=True, slots=True)
class ParsedNote:
    """A note after frontmatter parsing and embed removal, in document order."""

    title: str | None
    course: str | None
    tags: tuple[str, ...]
    sections: tuple[Section, ...]


@dataclass(frozen=True, slots=True)
class Card:
    """A readable piece of a note. `id` is stable across text edits; `content_hash` is not.

    `sections` holds the ID of every section (or part of a split section) merged into the
    card, in order; the first one is `id`. When an edit changes which sections merge, the
    server can carry progress from an old card whose ID is listed here.
    """

    id: str
    note_path: str  # POSIX, relative to the notes root, Unicode NFC
    heading: tuple[str, ...]  # heading path of the card's first section
    text: str
    content_hash: str
    words: int
    sections: tuple[str, ...]

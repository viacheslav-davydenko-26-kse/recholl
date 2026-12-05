"""Markdown note → ParsedNote: frontmatter, heading tree, blocks, embed removal."""

from recholl.notes.model import ParsedNote


def parse_note(text: str) -> ParsedNote:
    """Parse a note's full text. Pure: no file access."""
    raise NotImplementedError

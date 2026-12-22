"""Where a quote is in a note, and broken characters, which need no AI to find."""

import re
from dataclasses import dataclass

# Private-use code points (text copied from a PDF with its own font) and U+FFFD.
_BROKEN = "\ue000-\uf8ff\U000f0000-\U000ffffd\U00100000-\U0010fffd\ufffd"
BROKEN_CHAR = re.compile(f"[{_BROKEN}]")
_CONTEXT = 30  # characters shown on each side of a broken character


@dataclass(frozen=True)
class Place:
    line: int  # 1-based
    start: int  # of the quote in that line
    quote: str  # exact text of the note
    core: tuple[int, int] | None = None  # start and end before the quote was made unique

    def overlaps(self, other: "Place") -> bool:
        """Compares the text first quoted: words added to make a quote unique don't count."""
        start, end = self.core or (self.start, self.start + len(self.quote))
        first, last = other.core or (other.start, other.start + len(other.quote))
        return self.line == other.line and start < last and first < end


def _occurrences(lines: list[str], quote: str) -> list[Place]:
    out = []
    for number, line in enumerate(lines, 1):
        start = line.find(quote)
        while start != -1:
            out.append(Place(number, start, quote))
            start = line.find(quote, start + 1)
    return out


def _loose(lines: list[str], quote: str) -> list[Place]:
    """Spaces and broken characters may differ: a model often can't copy those."""
    words = BROKEN_CHAR.sub(" ", quote).split()
    if not words:
        return []
    inside = f"[{_BROKEN}]*"  # a broken character may sit anywhere, also inside a word
    parts = (inside.join(map(re.escape, word)) for word in words)
    pattern = re.compile(rf"[\s{_BROKEN}]+".join(parts))
    return [
        Place(n, m.start(), m[0]) for n, line in enumerate(lines, 1) for m in pattern.finditer(line)
    ]


def locate(text: str, quote: str, line: int) -> Place | None:
    """The quote's place in the note, or None if it isn't there. `line` only chooses between
    several matches (the nearest one). The quote grows word by word until it occurs once in
    the note, up to the whole line."""
    lines = text.split("\n")
    quote = quote.strip()
    if not quote or "\n" in quote:
        return None
    found = _occurrences(lines, quote) or _loose(lines, quote)
    if not found:
        return None
    place = min(found, key=lambda p: abs(p.line - line))
    return _grow(lines, place)


def _grow(lines: list[str], place: Place) -> Place:
    row = lines[place.line - 1]
    start, end = place.start, place.start + len(place.quote)
    first, last = len(row) - len(row.lstrip()), len(row.rstrip())
    text = "\n".join(lines)

    def repeated(quote: str) -> bool:
        return text.find(quote, text.find(quote) + 1) != -1

    while (start > first or end < last) and repeated(row[start:end]):
        while start > first and row[start - 1].isspace():
            start -= 1
        while start > first and not row[start - 1].isspace():
            start -= 1
        while end < last and row[end].isspace():
            end += 1
        while end < last and not row[end].isspace():
            end += 1
    core = (place.start, place.start + len(place.quote))
    return Place(place.line, start, row[start:end], core)


def broken_lines(text: str) -> list[tuple[Place, str]]:
    """Each line with broken characters: a quote around the first one, and their code points."""
    lines = text.split("\n")
    out = []
    for number, row in enumerate(lines, 1):
        if m := BROKEN_CHAR.search(row):
            start = max(0, m.start() - _CONTEXT)
            piece = row[start : m.end() + _CONTEXT]
            start += len(piece) - len(piece.lstrip())
            codes = dict.fromkeys(f"U+{ord(c):04X}" for c in BROKEN_CHAR.findall(row))
            out.append((_grow(lines, Place(number, start, piece.strip())), ", ".join(codes)))
    return out

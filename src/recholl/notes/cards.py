"""ParsedNote → cards: size rules, merging, IDs and content hashes."""

import hashlib
import re
import sys
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from recholl.notes.ignore import iter_notes
from recholl.notes.model import Block, Card, ParsedNote, Section
from recholl.notes.parse import parse_note

MAX_WORDS = 400
TARGET_MAX = 250
TARGET_MIN = 80
EMBED_SECTION_MAX_WORDS = 10

WORD = re.compile(r"\w+(?:['’-]\w+)*")
MD_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
WIKI_LINK = re.compile(r"\[\[([^\]|]*)(?:\|([^\]]*))?\]\]")
URL = re.compile(r"https?://\S+")


def count_words(text: str) -> int:
    """Words in Markdown text; pipes, dashes and other punctuation don't count."""
    return len(WORD.findall(text))


@dataclass
class _Unit:
    """A section, or one part of a long section, before merging."""

    heading: tuple[str, ...]
    level: int
    blocks: list[Block]
    occurrence: int
    part: int

    @property
    def text(self) -> str:
        head = [f"{'#' * self.level} {self.heading[-1]}"] if self.heading else []
        return "\n\n".join(head + [b.text for b in self.blocks])

    @property
    def words(self) -> int:
        return count_words(self.text)


def _visible(text: str) -> str:
    """Text as read: links become their label, bare URLs disappear."""
    text = MD_LINK.sub(r"\1", text)
    text = WIKI_LINK.sub(lambda m: m[2] or m[1], text)
    return URL.sub("", text)


def _only_links(text: str) -> bool:
    text = URL.sub("", WIKI_LINK.sub("", MD_LINK.sub("", text)))
    return not re.sub(r"[\W_]+", "", text)


def _keep(section: Section) -> bool:
    if not section.blocks:
        return False
    if section.had_embed:
        words = sum(count_words(_visible(b.text)) for b in section.blocks)
        if words <= EMBED_SECTION_MAX_WORDS:
            return False
    return not all(_only_links(b.text) for b in section.blocks)


def _split(unit: _Unit, note_path: str) -> list[_Unit]:
    """Split a long unit between blocks, filling each part up to TARGET_MAX words."""
    if unit.words <= TARGET_MAX:
        return [unit]
    parts: list[_Unit] = []
    cur = _Unit(unit.heading, unit.level, [], unit.occurrence, 1)
    for block in unit.blocks:
        words = count_words(block.text)
        if words > MAX_WORDS:
            where = " › ".join(unit.heading) or "(top)"
            print(
                f"warning: {note_path} › {where}: one block has {words} words "
                f"(> {MAX_WORDS}), kept whole",
                file=sys.stderr,
            )
        if cur.blocks and cur.words + words > TARGET_MAX:
            parts.append(cur)
            cur = _Unit(unit.heading, unit.level, [], unit.occurrence, len(parts) + 1)
        cur.blocks.append(block)
    if cur.words < TARGET_MIN:  # a short tail joins the previous part if that stays ≤ MAX_WORDS
        last = parts[-1]
        joined = _Unit(
            last.heading, last.level, last.blocks + cur.blocks, last.occurrence, last.part
        )
        if joined.words <= MAX_WORDS:
            parts[-1] = joined
            return parts
    parts.append(cur)
    return parts


def _related(prev: _Unit, nxt: _Unit) -> bool:
    """`nxt` is under `prev` (or the same section), or they share a parent."""
    n = len(prev.heading)
    return nxt.heading[:n] == prev.heading or nxt.heading[:-1] == prev.heading[:-1]


def _merge(groups: list[list[_Unit]], forward: bool) -> list[list[_Unit]]:
    """Join related neighbours while the total stays ≤ TARGET_MAX.

    Forward: a short group takes in the next one. Backward: a short group that is
    still alone after that (e.g. a note's last tiny section) joins the previous one.
    """
    out: list[list[_Unit]] = []
    for group in groups:
        if out and _related(out[-1][-1], group[0]):
            prev, cur = sum(u.words for u in out[-1]), sum(u.words for u in group)
            if (prev if forward else cur) < TARGET_MIN and prev + cur <= TARGET_MAX:
                out[-1].extend(group)
                continue
        out.append(group)
    return out


def _hash(text: str) -> str:
    text = unicodedata.normalize("NFC", text).replace("\r\n", "\n")
    text = "\n".join(line.rstrip() for line in text.split("\n"))
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return hashlib.sha256(text.encode()).hexdigest()


def _unit_id(unit: _Unit, note_path: str) -> str:
    key = [note_path, "\x1e".join(unit.heading), str(unit.occurrence), str(unit.part)]
    return "c_" + hashlib.sha256("\x1f".join(key).encode()).hexdigest()[:16]


def _card(group: list[_Unit], note_path: str) -> Card:
    """A card takes its first unit's ID; `sections` lists every unit's ID, first included."""
    ids = tuple(_unit_id(u, note_path) for u in group)
    text = "\n\n".join(u.text for u in group)
    return Card(
        id=ids[0],
        note_path=note_path,
        heading=group[0].heading,
        text=text,
        content_hash=_hash(text),
        words=count_words(text),
        sections=ids,
    )


def split_cards(note: ParsedNote, note_path: str) -> list[Card]:
    """Split one parsed note into cards. `note_path` is relative POSIX, NFC."""
    if any(tag.lower() == "todo" for tag in note.tags):
        return []
    seen: dict[tuple[str, ...], int] = {}
    units: list[_Unit] = []
    for section in note.sections:
        seen[section.heading] = seen.get(section.heading, 0) + 1
        if _keep(section):
            unit = _Unit(
                section.heading, section.level, list(section.blocks), seen[section.heading], 1
            )
            units.extend(_split(unit, note_path))

    groups = _merge(_merge([[u] for u in units], forward=True), forward=False)
    return [_card(group, note_path) for group in groups]


def read_note(path: Path) -> str | None:
    """A note's text with `\\n` line ends, or None (and a warning) if it can't be read as UTF-8."""
    try:
        text = path.read_bytes().decode("utf-8-sig")
    except UnicodeDecodeError:
        print(f"warning: {path}: not valid UTF-8, skipped", file=sys.stderr)
        return None
    except OSError as exc:
        print(f"warning: {path}: can't read ({exc.strerror}), skipped", file=sys.stderr)
        return None
    return text.replace("\r\n", "\n").replace("\r", "\n")


def cards_for_dir(root: Path) -> list[Card]:
    """Cards for every note `iter_notes(root)` yields, in that order. Read-only."""
    root = Path(root).absolute()  # iter_notes yields absolute paths
    cards: list[Card] = []
    for path in iter_notes(root):
        text = read_note(path)
        if text is not None:
            note_path = unicodedata.normalize("NFC", path.relative_to(root).as_posix())
            cards.extend(split_cards(parse_note(text), note_path))
    return cards

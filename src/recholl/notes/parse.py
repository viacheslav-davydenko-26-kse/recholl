"""Markdown note → ParsedNote: frontmatter, heading tree, blocks, embed removal.

A small hand-written line scanner. It understands only what card splitting needs:
frontmatter, code fences, ATX headings, tables, embeds and reference links.
"""

import re
import unicodedata

from recholl.notes.model import Block, ParsedNote, Section

# Fences are recognised at any indent (not only ≤ 3 spaces as in CommonMark): Obsidian
# notes often put a fence inside a list item indented by a tab, and treating it as code
# keeps the whole block in one piece. The closing line uses the same rule.
FENCE_OPEN = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
HEADING = re.compile(r"^ {0,3}(#{1,6})(?:\s+(.*))?$")
TABLE_ROW = re.compile(r"^ {0,3}\|")
# A link destination with an optional title; `[^1]:` footnotes and `[Note]: prose` stay.
REF_DEF = re.compile(
    r"^\s{0,3}\[([^\]^][^\]]*)\]:\s*(<[^>]*>|\S+)(\s+(\"[^\"]*\"|'[^']*'|\([^)]*\)))?\s*$"
)
REF_LINK = re.compile(r"\[([^\]]+)\]\[([^\]]*)\]")
EMBEDS = (
    re.compile(r"!\[\[[^\]]*\]\]"),
    re.compile(r"!\[[^\]]*\]\((?:[^()\n]|\([^()\n]*\))*\)"),
    re.compile(r"<img\b[^>]*>", re.IGNORECASE),
)
YAML_KEY = re.compile(r"^([A-Za-z_][\w-]*)\s*:\s*(.*)$")
YAML_ITEM = re.compile(r"^\s*-\s+(.+)$")


def parse_note(text: str) -> ParsedNote:
    """Parse a note's full text. Pure: no file access."""
    text = unicodedata.normalize("NFC", text.lstrip("﻿"))
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    meta, body = _split_frontmatter(lines)
    tags = meta.get("tags", [])
    tags = [tags] if isinstance(tags, str) else tags
    return ParsedNote(
        title=_str_or_none(meta.get("title")),
        course=_str_or_none(meta.get("program")),
        tags=tuple(t.lstrip("#").strip() for t in tags if t.lstrip("#").strip()),
        sections=tuple(_sections(body)),
    )


def _str_or_none(value: str | list[str] | None) -> str | None:
    return value if isinstance(value, str) and value else None


def _split_frontmatter(lines: list[str]) -> tuple[dict[str, str | list[str]], list[str]]:
    """Return (frontmatter, body). Without a closing `---` there is no frontmatter.

    Like Obsidian, a note that starts with `---` has frontmatter up to the next `---`,
    even if it was meant as a horizontal rule.
    """
    if not lines or lines[0].rstrip() != "---":
        return {}, lines
    for end in range(1, len(lines)):
        if lines[end].rstrip() in ("---", "..."):
            return _parse_yaml(lines[1:end]), lines[end + 1 :]
    return {}, lines


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        return value[1:-1]
    return value


def _parse_yaml(lines: list[str]) -> dict[str, str | list[str]]:
    """Top-level `key: value`, `key:` + `- item` lists and inline `[a, b]`. Rest ignored."""
    meta: dict[str, str | list[str]] = {}
    key = None
    for line in lines:
        if m := YAML_KEY.match(line):
            key, value = m[1], m[2].strip()
            if value.startswith("[") and value.endswith("]"):
                meta[key] = [_unquote(v) for v in value[1:-1].split(",") if v.strip()]
            else:
                meta[key] = _unquote(value) if value else []
        elif (m := YAML_ITEM.match(line)) and key and isinstance(meta.get(key), list):
            meta[key].append(_unquote(m[1]))  # type: ignore[union-attr]
    return meta


def _fence_ids(lines: list[str]) -> list[int | None]:
    """For each line, the number of the code fence it belongs to (open/close included)."""
    ids: list[int | None] = []
    fence: tuple[str, int] | None = None  # (char, length) of the open fence
    count = 0
    for line in lines:
        m = FENCE_OPEN.match(line)
        if fence is None:
            if m and not (m[1][0] == "`" and "`" in m[2]):
                fence, count = (m[1][0], len(m[1])), count + 1
                ids.append(count)
            else:
                ids.append(None)
            continue
        ids.append(count)
        char, length = fence
        if m and m[1][0] == char and len(m[1]) >= length and not m[2].strip():
            fence = None
    return ids


def _heading_text(raw: str | None) -> str:
    text = re.sub(r"(^|\s)#+\s*$", "", (raw or "").strip())
    return " ".join(text.split())


def _sections(lines: list[str]) -> list[Section]:
    fences = _fence_ids(lines)
    defs = (REF_DEF.match(line) for line, fence in zip(lines, fences, strict=True) if fence is None)
    refs = {m[1].lower() for m in defs if m}

    def unref(m: re.Match[str]) -> str:
        label = (m[2] or m[1]).lower()
        return m[1] if label in refs else m[0]

    sections: list[Section] = []
    stack: list[tuple[int, str]] = []
    rows: list[tuple[int | None, str]] = []
    had_embed = False

    def flush() -> None:
        if stack or rows:
            heading = tuple(t for _, t in stack)
            level = stack[-1][0] if stack else 0
            sections.append(Section(heading, level, tuple(_blocks(rows)), had_embed))

    for line, fence in zip(lines, fences, strict=True):
        if fence is None:
            if (m := HEADING.match(line)) and not _heading_text(m[2]):
                continue  # a bare `#` line: no name, so neither a heading nor text
            if m:
                flush()
                rows, had_embed = [], False
                level = len(m[1])
                while stack and stack[-1][0] >= level:
                    stack.pop()
                stack.append((level, _heading_text(m[2])))
                continue
            if REF_DEF.match(line):
                continue
            stripped = line
            for pattern in EMBEDS:
                stripped = pattern.sub("", stripped)
            if stripped != line:
                had_embed = True
                if not stripped.strip():
                    continue
            line = REF_LINK.sub(unref, stripped)
        rows.append((fence, line.rstrip()))
    flush()
    return sections


def _blocks(rows: list[tuple[int | None, str]]) -> list[Block]:
    """Group a section's lines: one block per fence, per table run, per paragraph."""
    blocks: list[Block] = []
    buf: list[str] = []
    key: object = None

    def flush() -> None:
        if buf:
            kind = "code" if isinstance(key, int) else key
            blocks.append(Block(kind, "\n".join(buf)))  # type: ignore[arg-type]
            buf.clear()

    for fence, line in rows:
        if fence is not None:
            new_key: object = fence
        elif not line.strip():
            flush()
            key = None
            continue
        else:
            new_key = "table" if TABLE_ROW.match(line) else "para"
        if new_key != key:
            flush()
            key = new_key
        buf.append(line)
    flush()
    return blocks

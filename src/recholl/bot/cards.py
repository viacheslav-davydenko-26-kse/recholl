"""A card as Telegram messages: its Markdown as Telegram HTML, each message within the limit."""

import re
from html import escape, unescape

from recholl.bot.markdown import inline
from recholl.notes.parse import fence_ids

# Telegram allows 4096 UTF-16 units of text; the rest is room for the heading line.
LIMIT = 3800
_HEADING = re.compile(r"^\s{0,3}#{1,6}\s+(.*?)(?:\s+#+)?\s*$")
_RULE = re.compile(r"^\s{0,3}([-*_])(?:\s*\1){2,}\s*$")
_BULLET = re.compile(r"^(\s*)[-*+]\s+(?:\[([ xX])\]\s+)?")
_QUOTE = re.compile(r"^\s{0,3}>\s?")
_CALLOUT = re.compile(r"^\[!\w+\][+-]?\s*(.*)$")
_TAG = re.compile(r"<[^>]+>")


def _units(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def _cut(line: str, limit: int) -> list[str]:
    pieces = []
    while _units(line) > limit:
        end = limit
        while _units(line[:end]) > limit:
            end -= 1
        space = line.rfind(" ", 0, end)
        end = space + 1 if space > 0 else end
        pieces.append(line[:end])
        line = line[end:]
    return [*pieces, line]


def _blocks(text: str) -> list[tuple[str, str]]:
    """(kind, line) for each line, without the fence lines themselves. Kinds: code, table,
    quote, text."""
    lines = text.split("\n")
    ids = fence_ids(lines)
    out = []
    for i, (line, fence) in enumerate(zip(lines, ids, strict=True)):
        if fence is None:
            stripped = line.strip()
            if _QUOTE.match(line):
                out.append(("quote", _QUOTE.sub("", line)))
            elif stripped.startswith("|") and stripped.endswith("|"):
                out.append(("table", stripped))
            else:
                out.append(("text", line))
            continue
        opens = i == 0 or ids[i - 1] != fence
        last = i + 1 == len(lines) or ids[i + 1] != fence
        if not opens and not (last and line.strip()[:3] in ("```", "~~~")):
            out.append(("code", line))
    return out


def _line(line: str) -> str:
    if m := _HEADING.match(line):
        return f"<b>{inline(m[1], code=False)}</b>"
    if _RULE.match(line):
        return ""
    if m := _BULLET.match(line):
        mark = {None: "•", " ": "☐"}.get(m[2], "☑")
        return f"{m[1]}{mark} {inline(line[m.end() :])}"
    return inline(line)


def _quoted(line: str) -> str:
    if m := _CALLOUT.match(line):  # an Obsidian callout: keep its title only
        return f"<b>{inline(m[1], code=False)}</b>" if m[1] else ""
    return inline(line, code=False)


def _html(chunk: list[tuple[str, str]]) -> str:
    parts: list[str] = []
    run: list[str] = []
    kind = "text"

    def flush() -> None:
        if kind in ("code", "table"):
            if body := "\n".join(run).strip("\n"):
                parts.append(f"<pre>{escape(body, False)}</pre>")
        elif kind == "quote":
            if body := "\n".join(_quoted(x) for x in run).strip("\n"):
                parts.append(f"<blockquote>{body}</blockquote>")
        elif body := "\n".join(_line(x) for x in run).strip("\n"):
            parts.append(body)
        run.clear()

    for line_kind, line in chunk:
        if line_kind != kind:
            flush()
            kind = line_kind
        run.append(line)
    flush()
    return re.sub(r"\n{3,}", "\n\n", "\n".join(parts))


def _plain(html: str) -> str:
    return unescape(_TAG.sub("", html))  # every literal `<` is escaped, so these are our tags


def card_messages(title: str, heading: tuple[str, ...], text: str) -> list[tuple[str, str]]:
    """`(html, plain)` for each message of one card; `plain` is the fallback if Telegram
    can't read the HTML."""
    lines = text.split("\n")
    if heading and lines and (m := _HEADING.match(lines[0])) and m[1] == heading[-1]:
        lines = lines[1:]  # the header line already names it
    chunks: list[list[tuple[str, str]]] = [[]]
    size = 0
    for kind, line in _blocks("\n".join(lines)):
        for piece in _cut(line, LIMIT):
            if chunks[-1] and size + _units(piece) + 1 > LIMIT:
                chunks.append([])
                size = 0
            chunks[-1].append((kind, piece))
            size += _units(piece) + 1
    head = escape(_plain(inline(" › ".join((title, *heading))))[:200], False)
    # Telegram refuses an empty message: a chunk of blank lines or rules gives no text.
    bodies = [body for c in chunks if (body := _html(c)).strip()] or [""]
    bodies[0] = f"<b>{head}</b>\n\n{bodies[0]}".rstrip()
    return [(body, _plain(body)) for body in bodies]

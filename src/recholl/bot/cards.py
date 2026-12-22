"""A card as Telegram messages: its Markdown as Telegram HTML, each message within the limit."""

import re
from html import escape, unescape

from recholl.bot.markdown import inline
from recholl.notes.parse import fence_ids

# Telegram allows 4096 UTF-16 units of text; the rest is room for the heading line.
LIMIT = 3800
_HEADING = re.compile(r"^\s{0,3}#{1,6}\s")
_LIST = re.compile(r"^\s*(?:[-*+]|[0-9]+[.)])\s")
_RULE = re.compile(r"^\s{0,3}([-*_])(?:\s*\1){2,}\s*$")
_BULLET = re.compile(r"^(\s*)[-*+]\s+(?:\[([ xX])\]\s+)?")
_QUOTE = re.compile(r"^\s{0,3}>\s?")
_CALLOUT = re.compile(r"^\[!\w+\][+-]?\s*(.*)$")
_TAG = re.compile(r"<[^>]+>")


def _units(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


def cut(line: str, limit: int) -> list[str]:
    """`line` in pieces of at most `limit` Telegram units, cut at spaces if possible."""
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


def _heading(line: str) -> str | None:
    """A heading's text, or None. (String methods: a regex for the closing #s is quadratic.)"""
    if not (m := _HEADING.match(line)):
        return None
    body = line[m.end() :].strip()
    open_ = body.rstrip("#")
    return open_.rstrip() if open_ != body and open_.endswith((" ", "\t")) else body


def _fenced(lines: list[str]) -> list[tuple[bool, str]]:
    """(inside a code fence, line), without the fence lines themselves."""
    ids = fence_ids(lines)
    out = []
    for i, (line, fence) in enumerate(zip(lines, ids, strict=True)):
        if fence is None:
            out.append((False, line))
            continue
        opens = i == 0 or ids[i - 1] != fence
        last = i + 1 == len(lines) or ids[i + 1] != fence
        if not opens and not (last and line.strip()[:3] in ("```", "~~~")):
            out.append((True, line))
    return out


def _blocks(text: str) -> list[tuple[str, str]]:
    """(kind, line) for each line. Kinds: code, table, quote, raw (math), text."""
    out: list[tuple[str, str]] = []
    quote: list[str] = []
    in_list = math = False

    def end_quote() -> None:  # a fence inside a quote or callout is code too
        out.extend(("code" if code else "quote", line) for code, line in _fenced(quote))
        quote.clear()

    for code, line in _fenced(text.split("\n")):
        if not code and _QUOTE.match(line):
            quote.append(_QUOTE.sub("", line))
            continue
        end_quote()
        stripped = line.strip()
        indented = line.startswith(("    ", "\t"))
        if code:
            out.append(("code", line))
            continue
        if math or stripped == "$$":
            math = math != (stripped == "$$")
            out.append(("raw", line))
            continue
        if _LIST.match(line):
            in_list = True
        elif stripped and not indented:
            in_list = False
        if stripped.startswith("|") and stripped.endswith("|"):
            out.append(("table", stripped))
        elif indented and stripped and not in_list:  # an indented code block
            out.append(("code", line))
        else:
            out.append(("text", line))
    end_quote()
    return out


def _bold(text: str) -> str:
    body = inline(text, code=False)
    return f"<b>{body}</b>" if body.strip() else ""  # Telegram refuses an empty message


def _line(line: str) -> str:
    if (title := _heading(line)) is not None:
        return _bold(title)
    if _RULE.match(line):
        return ""
    if m := _BULLET.match(line):
        mark = {None: "•", " ": "☐"}.get(m[2], "☑")
        return f"{m[1]}{mark} {inline(line[m.end() :])}"
    return inline(line)


def _quoted(line: str) -> str:
    if m := _CALLOUT.match(line):  # an Obsidian callout: keep its title only
        return _bold(m[1])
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
            if (body := "\n".join(_quoted(x) for x in run).strip("\n")).strip():
                parts.append(f"<blockquote>{body}</blockquote>")
        elif kind == "raw":
            parts.append(escape("\n".join(run), False))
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
    if heading and _heading(lines[0]) == heading[-1]:
        lines = lines[1:]  # the header line already names it
    chunks: list[list[tuple[str, str]]] = [[]]
    size = 0
    for kind, line in _blocks("\n".join(lines)):
        for piece in cut(line, LIMIT):
            if chunks[-1] and size + _units(piece) + 1 > LIMIT:
                chunks.append([])
                size = 0
            chunks[-1].append((kind, piece))
            size += _units(piece) + 1
    # The title is a file name or frontmatter, not Markdown: `__init__` stays.
    head = " › ".join((title, *(_plain(inline(h)) for h in heading)))
    head = escape(head.encode("utf-16-le")[:400].decode("utf-16-le", "ignore"), False)
    # Telegram refuses an empty message: a chunk of blank lines or rules gives no text.
    bodies = [body for c in chunks if _plain(body := _html(c)).strip()] or [""]
    bodies[0] = f"<b>{head}</b>\n\n{bodies[0]}".rstrip()
    return [(body, _plain(body)) for body in bodies]


def markdown_html(text: str) -> str:
    """Card or question Markdown as the same small HTML subset, in one piece (the web page
    shows it with `white-space: pre-wrap`; nothing in it is Telegram-specific)."""
    return _html(_blocks(text))


def section(title: str, text: str, markdown: bool = True) -> list[tuple[str, str]]:
    """A bold title with its text right under it, as `card_messages` does for a card. With
    `markdown` off the text is shown as typed (the owner's own words)."""
    if markdown:
        return [
            (html.replace("</b>\n\n", "</b>\n", 1) if i == 0 else html, plain)
            for i, (html, plain) in enumerate(card_messages(title, (), text))
        ]
    pieces = cut(text, LIMIT)
    html = [escape(p, False) for p in pieces]
    html[0] = f"<b>{escape(title, False)}</b>\n{html[0]}"
    return [(h, _plain(h)) for h in html]


def pack(parts: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Join small messages into as few as fit the limit."""
    out: list[tuple[str, str]] = []
    for html, plain in parts:
        if out and _units(out[-1][1]) + _units(plain) + 2 <= LIMIT:
            html, plain = f"{out[-1][0]}\n\n{html}", f"{out[-1][1]}\n\n{plain}"
            out.pop()
        out.append((html, plain))
    return out

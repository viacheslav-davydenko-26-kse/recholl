"""A card as Telegram messages: HTML, code blocks as code, each within Telegram's limit."""

from html import escape

from recholl.notes.parse import fence_ids

# Telegram allows 4096 UTF-16 units of text; the rest is room for the heading line.
LIMIT = 3800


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


def _blocks(text: str) -> list[tuple[bool, str]]:
    """(is code, line) for each line, without the fence lines themselves."""
    lines = text.split("\n")
    ids = fence_ids(lines)
    out = []
    for i, (line, fence) in enumerate(zip(lines, ids, strict=True)):
        if fence is None:
            out.append((False, line))
            continue
        opens = i == 0 or ids[i - 1] != fence
        closes = (i + 1 == len(lines) or ids[i + 1] != fence) and line.strip()[:3] in ("```", "~~~")
        if not opens and not closes:
            out.append((True, line))
    return out


def _html(chunk: list[tuple[bool, str]]) -> str:
    parts: list[str] = []
    run: list[str] = []
    code = False

    def flush() -> None:
        if body := "\n".join(run).strip("\n"):
            parts.append(f"<pre>{escape(body, False)}</pre>" if code else escape(body, False))
        run.clear()

    for is_code, line in chunk:
        if is_code != code:
            flush()
            code = is_code
        run.append(line)
    flush()
    return "\n".join(parts)


def card_messages(title: str, heading: tuple[str, ...], text: str) -> list[tuple[str, str]]:
    """`(html, plain)` for each message of one card; `plain` is the fallback if Telegram
    can't read the HTML."""
    chunks: list[list[tuple[bool, str]]] = [[]]
    size = 0
    for is_code, line in _blocks(text):
        for piece in _cut(line, LIMIT):
            if chunks[-1] and size + _units(piece) + 1 > LIMIT:
                chunks.append([])
                size = 0
            chunks[-1].append((is_code, piece))
            size += _units(piece) + 1
    head = " › ".join((title, *heading))[:200]
    # Telegram refuses an empty message: a cut can leave a piece with only blank lines.
    chunks = [c for c in chunks if any(line.strip() for _, line in c)] or [[]]
    out = []
    for i, chunk in enumerate(chunks):
        html, plain = _html(chunk), "\n".join(line for _, line in chunk)
        if i == 0:
            html, plain = f"<b>{escape(head, False)}</b>\n\n{html}", f"{head}\n\n{plain}"
        out.append((html, plain))
    return out

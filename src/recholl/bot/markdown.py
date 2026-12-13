"""One line of Obsidian Markdown as Telegram HTML.

Code, math and escaped characters are set aside first, so nothing inside them counts as
formatting. The other spans are converted from the outside in, so tags always nest. All text
is escaped. Telegram allows no code inside other formatting, so there it stays plain text."""

import re
from html import escape

# The opening run of backticks is matched whole (`(?!`)`), or a long run takes minutes.
_LITERAL = re.compile(
    r"\\(?P<char>[\\`*_{}\[\]()#+\-.!|>~=$])"
    r"|(?<!`)(?P<tick>`+)(?!`)(?P<code>.+?)(?<!`)(?P=tick)(?!`)"
    r"|(?P<math>\$\$.+?\$\$|\$(?=[^\s$])[^$\n]*?(?<=[^\s$])\$(?![0-9]))"
)
_SPANS = re.compile(
    r"\[\[(?P<wiki>[^\[\]\n]+)\]\]"
    r"|\[(?P<label>(?:[^\[\]\n]|\[[^\[\]\n]*\])+)\]\((?P<url>(?:[^()\s]|\([^()\s]*\))+)\)"
    r"|(?<![\w*])\*\*\*(?=\S)(?P<bi>.+?)(?<=\S)\*\*\*(?![\w*])"
    r"|\*\*(?=\S)(?P<b1>.+?)(?<=\S)\*\*"
    r"|(?<!\w)__(?=\S)(?P<b2>.+?)(?<=\S)__(?!\w)"
    r"|(?<![\w*])\*(?=[^\s*])(?P<i1>.+?)(?<=[^\s*])\*(?![\w*])"
    r"|(?<!\w)_(?=[^\s_])(?P<i2>.+?)(?<=[^\s_])_(?!\w)"
    r"|~~(?=\S)(?P<strike>.+?)(?<=\S)~~"
    r"|==(?=\S)(?P<mark>.+?)(?<=\S)=="
)
_TAGS = {"b1": "b", "b2": "b", "i1": "i", "i2": "i", "strike": "s", "mark": "u"}
_SLOT = re.compile("\x00([0-9]+)\x00")


def inline(text: str, code: bool = True) -> str:
    """`code`: whether a code span may become a code entity here."""
    aside: list[tuple[str, str]] = []  # (kind, text) for each slot

    def take(m: re.Match) -> str:
        kind = "code" if m["code"] is not None else "text"
        aside.append((kind, m["code"].strip() if kind == "code" else m["char"] or m["math"]))
        return f"\x00{len(aside) - 1}\x00"

    def spans(part: str, plain: bool, links: bool) -> str:
        out, end = [], 0
        for m in _SPANS.finditer(part):
            out.append(restore(escape(part[end : m.start()], False), plain))
            end = m.end()
            kind = m.lastgroup
            if kind == "wiki":  # [[Note#Heading|shown]]: there is nothing to link to
                target, _, shown = m["wiki"].partition("|")
                name = shown or target.strip("#").replace("#", "›")
                out.append(restore(escape(name, False), True))
            elif kind == "url":
                url = m["url"]
                web = url.lower().startswith(("http://", "https://"))
                if web and links:
                    label = spans(m["label"], True, False)
                    out.append(f'<a href="{escape(url)}">{label}</a>')
                elif url.partition("#")[0].endswith(".md"):  # another note
                    out.append(spans(m["label"], True, links))
                else:  # not a link we can make: `a[0](x)` stays as typed
                    out.append(restore(escape(m[0], False), True))
            elif kind == "bi":
                out.append(f"<b><i>{spans(m['bi'], True, links)}</i></b>")
            else:
                tag = _TAGS[kind]
                out.append(f"<{tag}>{spans(m[kind], True, links)}</{tag}>")
        out.append(restore(escape(part[end:], False), plain))
        return "".join(out)

    def restore(part: str, plain: bool) -> str:
        def put(m: re.Match) -> str:
            kind, raw = aside[int(m[1])]
            body = escape(raw, False)
            return f"<code>{body}</code>" if kind == "code" and not plain else body

        return _SLOT.sub(put, part)

    return spans(_LITERAL.sub(take, text.replace("\x00", "")), not code, True)

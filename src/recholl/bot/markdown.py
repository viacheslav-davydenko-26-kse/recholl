"""One line of Obsidian Markdown as Telegram HTML.

Spans are found left to right and converted from the outside in, so tags always nest. All
other text is escaped. Telegram allows no code inside other formatting, so there it stays
plain text."""

import re
from html import escape

_SPANS = re.compile(
    r"(?P<esc>\\(?P<char>[\\`*_{}\[\]()#+\-.!|>~=]))"
    r"|(?P<tick>`+)(?P<code>.+?)(?<!`)(?P=tick)(?!`)"
    r"|\[\[(?P<wiki>[^\[\]\n]+)\]\]"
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


def inline(text: str, code: bool = True) -> str:
    """`code`: whether a code span may become a code entity here."""
    out, end = [], 0
    for m in _SPANS.finditer(text):
        out.append(escape(text[end : m.start()], False))
        end = m.end()
        kind = m.lastgroup
        if kind == "esc":
            out.append(escape(m["char"], False))
        elif kind == "code":
            body = escape(m["code"].strip(), False)
            out.append(f"<code>{body}</code>" if code else body)
        elif kind == "wiki":  # [[Note#Heading|shown]]: there is nothing to link to
            target, _, shown = m["wiki"].partition("|")
            out.append(escape(shown or target.strip("#").replace("#", " › "), False))
        elif kind == "url":
            label, url = inline(m["label"], code=False), m["url"]
            if url.startswith(("http://", "https://")):
                out.append(f'<a href="{escape(url)}">{label}</a>')
            else:
                out.append(label)
        elif kind == "bi":
            out.append(f"<b><i>{inline(m['bi'], code=False)}</i></b>")
        else:
            tag = _TAGS[kind]
            out.append(f"<{tag}>{inline(m[kind], code=False)}</{tag}>")
    out.append(escape(text[end:], False))
    return "".join(out)

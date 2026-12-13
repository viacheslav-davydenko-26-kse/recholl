"""Cards are sent with their Markdown turned into Telegram formatting, not as raw marks."""

from html.parser import HTMLParser
from pathlib import Path

import pytest

from recholl.bot.cards import card_messages
from recholl.bot.markdown import inline
from recholl.notes.cards import cards_for_dir

FIXTURES = Path(__file__).parent / "fixtures" / "notes"


@pytest.mark.parametrize(
    ("source", "html"),
    [
        ("a **bold** and __bold__", "a <b>bold</b> and <b>bold</b>"),
        ("an *italic* and _italic_", "an <i>italic</i> and <i>italic</i>"),
        ("***both***", "<b><i>both</i></b>"),
        ("`x < 1` and ``a`b``", "<code>x &lt; 1</code> and <code>a`b</code>"),
        ("**call `f()`** now", "<b>call f()</b> now"),
        ("==marked== ~~gone~~", "<u>marked</u> <s>gone</s>"),
        ("[[Note]], [[Note|the note]], [[Note#Part]]", "Note, the note, Note › Part"),
        (
            "[site](https://e.org/a_(b)?x=1&y=2)",
            '<a href="https://e.org/a_(b)?x=1&amp;y=2">site</a>',
        ),
        ("[local](other.md) [js](javascript:alert(1))", "local js"),
        ("2 * 3 * 4, snake_case_name, a_b", "2 * 3 * 4, snake_case_name, a_b"),
        (r"\*not italic\*", "*not italic*"),
        ("`**raw**` <b>", "<code>**raw**</code> &lt;b&gt;"),
        ("**a *b** c*", "<b>a *b</b> c*"),
    ],
)
def test_inline(source: str, html: str) -> None:
    assert inline(source) == html


def test_blocks() -> None:
    text = (
        "# Intro\n\n## Sub `x`\n---\n- one\n  * two\n- [ ] todo\n- [x] done\n1. first\n"
        "> [!note] Mind this\n> quoted `code`\n\n| a | b |\n|---|---|\n| 1 | **2** |\n"
    )
    [(html, plain)] = card_messages("T", ("Intro",), text)
    assert html == (
        "<b>T › Intro</b>\n\n<b>Sub x</b>\n\n• one\n  • two\n☐ todo\n☑ done\n1. first\n"
        "<blockquote><b>Mind this</b>\nquoted code</blockquote>\n"
        "<pre>| a | b |\n|---|---|\n| 1 | **2** |</pre>"
    )
    assert "<" not in plain and "Mind this" in plain


class Nesting(HTMLParser):
    """What Telegram requires: tags close in order and nothing sits inside code."""

    def __init__(self) -> None:
        super().__init__()
        self.open: list[str] = []

    def handle_starttag(self, tag: str, attrs: list) -> None:
        assert not {"pre", "code"} & set(self.open)
        if tag in ("pre", "code"):
            assert set(self.open) <= {"a"} - {"a"}
        self.open.append(tag)

    def handle_endtag(self, tag: str) -> None:
        assert self.open.pop() == tag


def test_every_fixture_card_gives_well_formed_messages_without_raw_marks() -> None:
    cards = cards_for_dir(FIXTURES)
    assert cards
    for card in cards:
        for html, plain in card_messages("T", card.heading, card.text):
            parser = Nesting()
            parser.feed(html)
            assert parser.open == [] and plain.strip()
            outside = plain if "<pre>" not in html and "<code>" not in html else ""
            assert "**" not in outside and "\n# " not in outside

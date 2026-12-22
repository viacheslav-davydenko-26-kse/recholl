"""M5a Accept 3: every message key exists in both `uk` and `en`."""

import ast
import re
import string
from pathlib import Path

from recholl.bot import issues, quiz, settings
from recholl.i18n import MESSAGES

SRC = Path(__file__).parent.parent / "src" / "recholl"
STATIC = SRC / "web" / "static"
PAGE = "page_"  # served to the web page by /api/texts; its JS reads them as `T.<key>`


def placeholders(text: str) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(text) if name}


def used_keys() -> set[str]:
    """Every key the code passes to `t()`: literals, and the per-field tables."""
    keys = {*settings.ASK.values(), *settings.BAD.values(), *settings.BUTTON.values()}
    keys |= {*quiz.TOAST.values(), *issues.KIND.values()}
    for path in SRC.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "t":
                key = node.args[1]  # also `"a" if x else "b"`
                for part in (key.body, key.orelse) if isinstance(key, ast.IfExp) else [key]:
                    if isinstance(part, ast.Constant) and isinstance(part.value, str):
                        keys.add(part.value)
    keys |= {"issue_dismissed", "issue_closed", "issue_undone"}  # picked in bot/issues.py
    keys |= {"read_done", "read_already", "read_unknown"}  # picked in bot/day.py
    return keys | {k for k in MESSAGES["en"] if k.startswith(PAGE)}  # see the test below


def page_keys_in_js() -> set[str]:
    words = set()
    for path in STATIC.glob("*.js"):
        words |= set(re.findall(r"\bT\.([a-z_]+)", path.read_text(encoding="utf-8")))
    return {PAGE + w for w in words}


def test_both_languages_have_the_same_keys_and_placeholders() -> None:
    assert set(MESSAGES) == {"uk", "en"}
    assert set(MESSAGES["uk"]) == set(MESSAGES["en"])
    for key, text in MESSAGES["en"].items():
        assert text.strip() and MESSAGES["uk"][key].strip(), key
        assert placeholders(text) == placeholders(MESSAGES["uk"][key]), key


def test_every_used_key_exists_and_none_is_unused() -> None:
    assert used_keys() == set(MESSAGES["en"])


def test_every_setting_has_its_texts() -> None:
    for table in (settings.ASK, settings.BAD, settings.BUTTON):
        assert set(table) == set(settings.FIELDS)


def test_the_web_page_uses_exactly_the_page_texts() -> None:
    """Every `page_*` key is used by the JS, and every `T.<key>` the JS reads exists."""
    assert page_keys_in_js() == {k for k in MESSAGES["en"] if k.startswith(PAGE)}

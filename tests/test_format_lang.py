from pathlib import Path

from recholl.format.lang import cyrillic_share, note_language
from recholl.notes.cards import cards_for_dir

FIXTURES = Path(__file__).parent / "fixtures" / "notes"


def test_fixture_notes_languages() -> None:
    by_note: dict[str, list[str]] = {}
    for card in cards_for_dir(FIXTURES):
        by_note.setdefault(card.note_path.split("/")[0], []).append(card.text)
    assert note_language(by_note["ENG121-English_for_Professional"]) == "en"
    assert note_language(by_note["CS101-Computer_Science"]) == "uk"
    assert note_language(by_note["CS201-Programing_Basics"]) == "uk"


def test_code_is_left_out() -> None:
    text = "Що виведе цей код?\n```python\nprint('hello world hello world')\n```\n"
    assert cyrillic_share(text) == 1.0
    assert cyrillic_share("Що робить `lst.append(element_here)` тут?") == 1.0
    indented = "Пункт списку тут\n\t~~~\n\tenglish english english\n\t~~~\n"
    assert cyrillic_share(indented) == 1.0


def test_too_few_letters() -> None:
    assert cyrillic_share("Так? `code code code code`") is None
    assert note_language(["ok", "1 2 3"]) is None
    assert cyrillic_share("half і половина") == 9 / 13

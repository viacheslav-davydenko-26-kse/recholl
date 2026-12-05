import re
import shutil
import unicodedata
from pathlib import Path

import pytest

from recholl.notes.cards import MAX_WORDS, cards_for_dir, count_words, read_note, split_cards
from recholl.notes.model import Card
from recholl.notes.parse import parse_note

NOTES = Path(__file__).parent / "fixtures" / "notes"
VCS = "CS101-Computer_Science/Системи контролю версій.md"
LISTS = "CS201-Programing_Basics/Списки.md"


def cards_of(rel: str, root: Path = NOTES) -> list[Card]:
    return [c for c in cards_for_dir(root) if c.note_path == unicodedata.normalize("NFC", rel)]


def note_cards(text: str) -> list[Card]:
    return split_cards(parse_note(text), "n.md")


# Accept items over the fixtures


def test_todo_note_gives_no_cards() -> None:
    assert cards_of("CS101-Computer_Science/Системи числення.md") == []


def test_tenses_only_vocabulary() -> None:
    cards = cards_of("ENG121-English_for_Professional/Present and Past tenses.md")
    assert cards
    assert all(c.heading[0] == "Vocabulary" for c in cards)
    assert not any("Grammar" in c.text for c in cards)


def test_no_frontmatter_or_embeds_in_cards() -> None:
    for card in cards_for_dir(NOTES):
        assert not re.search(r"^(title|program|tags|urls|links):", card.text, re.MULTILINE)
        assert "![[" not in card.text


def _raw_code_and_tables(text: str) -> list[str]:
    """Fenced blocks and table runs found in the source with plain regexes."""
    lines = [line.rstrip() for line in text.split("\n")]
    src = "\n".join(lines)
    found = [m.group(0) for m in re.finditer(r"^[ \t]*(```|~~~).*?^[ \t]*\1$", src, re.M | re.S)]
    found += re.findall(r"(?:^\|.*\n?)+", src, re.MULTILINE)
    return [f.strip("\n") for f in found]


def test_cards_are_small_and_never_split_code_or_tables() -> None:
    cards = cards_for_dir(NOTES)
    assert cards
    for card in cards:
        assert card.words <= MAX_WORDS
        assert card.words == count_words(card.text)
        fences = [ln for ln in card.text.split("\n") if ln.lstrip().startswith(("```", "~~~"))]
        assert len(fences) % 2 == 0, card.heading
    for path in NOTES.rglob("*.md"):
        rel = path.relative_to(NOTES).as_posix()
        ours = cards_of(rel)
        if not ours:
            continue
        for block in _raw_code_and_tables(read_note(path) or ""):
            assert sum(block in c.text for c in ours) == 1, (rel, block[:60])


def test_ids_are_deterministic() -> None:
    first, second = cards_for_dir(NOTES), cards_for_dir(NOTES)
    assert [c.id for c in first] == [c.id for c in second]
    assert [c.content_hash for c in first] == [c.content_hash for c in second]
    assert len({c.id for c in first}) == len(first)


def test_editing_a_paragraph_keeps_ids_and_changes_one_hash(tmp_path: Path) -> None:
    for rel in (LISTS, VCS):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(NOTES / rel, tmp_path / rel)
    path = tmp_path / LISTS
    old = "Зрізи та індекси дозволяють гнучко маніпулювати елементами у списку"
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, old.replace("гнучко", "зручно")), encoding="utf-8")

    before, after = cards_of(LISTS), cards_of(LISTS, tmp_path)
    assert [c.id for c in before] == [c.id for c in after]
    changed = [a.id for a, b in zip(after, before, strict=True) if a.content_hash != b.content_hash]
    assert len(changed) == 1
    assert [c.content_hash for c in cards_of(VCS, tmp_path)] == [
        c.content_hash for c in cards_of(VCS)
    ]


# Unit tests


def test_duplicate_headings_get_distinct_ids() -> None:
    cards = [c for c in cards_of(LISTS) if c.heading == ("Корисні дрібниці",)]
    assert len(cards) == 2
    assert cards[0].id != cards[1].id


def test_reference_link_in_fixture() -> None:
    (card,) = [c for c in cards_of(VCS) if "Linus" in c.text]
    assert "Linus Torvalds" in card.text
    assert "[1.1.1.]" not in card.text


def test_oversized_block_kept_whole_with_warning(capsys: pytest.CaptureFixture[str]) -> None:
    big = " ".join(f"w{i}" for i in range(450))
    cards = note_cards(f"# Big\nshort intro words\n\n{big}\n\nshort tail")
    assert any(big in c.text for c in cards)
    err = capsys.readouterr().err
    assert "warning: n.md › Big: one block has 450 words (> 400), kept whole" in err


def test_long_section_split_between_blocks() -> None:
    paras = [" ".join(f"p{j}w{i}" for i in range(60)) for j in range(8)]
    cards = note_cards("# Long\n" + "\n\n".join(paras))
    assert len(cards) > 1
    assert all(c.words <= 250 for c in cards)
    assert all(c.text.startswith("# Long\n") for c in cards)
    assert len({c.id for c in cards}) == len(cards)
    joined = "\n\n".join(c.text for c in cards)
    assert all(p in joined for p in paras)


@pytest.mark.parametrize(
    "front", ["tags:\n  - x\n  - todo", "tags: [TODO, x]", "tags: todo", "tags: '#todo'"]
)
def test_todo_tag_forms(front: str) -> None:
    assert note_cards(f"---\n{front}\n---\n# A\nsome real text here") == []


def test_frontmatter_fallback_does_not_crash() -> None:
    assert note_cards("---\ntitle: x\n# A\nbody text")
    assert note_cards("---\n:::\n  - x\n---\n# A\nbody text")


def test_empty_and_link_only_sections() -> None:
    assert note_cards("") == []
    assert note_cards("---\ntitle: x\n---\n") == []
    assert note_cards("# A\n![[img.png]]\nsee [here](https://x.y)") == []
    assert note_cards("# A\n- [a](https://x.y)\n- [[Other note]]\n- https://z.w") == []


def test_whitespace_only_edit_keeps_hash() -> None:
    a = note_cards("# A\nline one\nline two\n\nmore")
    b = note_cards("# A  \nline one   \nline two\n\n\n\nmore\n\n")
    assert [c.id for c in a] == [c.id for c in b]
    assert [c.content_hash for c in a] == [c.content_hash for c in b]


def test_small_siblings_merge_but_not_into_other_branch() -> None:
    cards = note_cards("# A\n## A1\none\n## A2\ntwo\n# B\nthree")
    assert [c.heading for c in cards] == [("A", "A1"), ("B",)]
    assert cards[0].text == "## A1\n\none\n\n## A2\n\ntwo"


def test_cards_for_dir_relative_root(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(NOTES.parent)
    assert [c.id for c in cards_for_dir(Path("notes"))] == [c.id for c in cards_for_dir(NOTES)]


def test_ignored_paths_give_no_cards(tmp_path: Path) -> None:
    body = "# Topic\n\n" + "word " * 100 + "\n"
    for rel in [".obsidian/x.md", "private/secret.md", "kept.md"]:
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(body, encoding="utf-8")
    (tmp_path / "a.pdf").write_bytes(b"%PDF-1.4 " + body.encode())
    (tmp_path / ".recholl-ignore").write_text("private/\n", encoding="utf-8")
    assert {c.note_path for c in cards_for_dir(tmp_path)} == {"kept.md"}


# M2 item 0: a card lists the IDs of the sections merged into it


M1_IDS = [
    "c_49f67feb37004b75",
    "c_9b21bdb347ff44b4",
    "c_04760fd8793e6932",
    "c_49e597d7e3a6e250",
    "c_5c3119a682ca3596",
    "c_e1de243114b8caf2",
    "c_9941557b815dd8bf",
    "c_5c74cf6667c01e8d",
    "c_ac3f610e2f304800",
    "c_53dea8f9d80df18b",
    "c_c4260c601bedda87",
    "c_01e89a5427dbb2af",
]


def test_sections_keep_m1_ids_and_start_with_the_card_id() -> None:
    cards = cards_for_dir(NOTES)
    assert [c.id for c in cards] == M1_IDS
    assert all(c.sections[0] == c.id for c in cards)
    all_sections = [s for c in cards for s in c.sections]
    assert len(all_sections) == len(set(all_sections))
    assert any(len(c.sections) > 1 for c in cards)


def test_a_section_leaving_a_merge_gets_an_id_listed_in_the_old_card() -> None:
    short = "word " * 30
    before = note_cards(f"# A\n{short}\n\n# B\n{short}\n")
    assert len(before) == 1 and len(before[0].sections) == 2
    after = note_cards(f"# A\n{'word ' * 120}\n\n# B\n{'word ' * 90}\n")
    assert [c.id for c in after] == list(before[0].sections)

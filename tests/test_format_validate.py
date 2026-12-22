import json
import shutil
import unicodedata
from collections.abc import Callable
from pathlib import Path

import pytest

from recholl.cli import main
from recholl.format.validate import Problem, validate_repo, write_cards
from recholl.notes.cards import cards_for_dir

HERE = Path(__file__).parent
NOTES = HERE / "fixtures" / "notes"
GOOD = HERE / "data" / "m2" / "good" / ".recholl"
LISTS = "CS201-Programing_Basics/Списки"
VCS = "CS101-Computer_Science/Системи контролю версій"
ENG = "ENG121-English_for_Professional/Present and Past tenses"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    shutil.copytree(NOTES, tmp_path, dirs_exist_ok=True)
    shutil.copytree(GOOD, tmp_path / ".recholl")
    return tmp_path


def qfile(repo: Path, note: str = LISTS) -> Path:
    return repo / ".recholl" / "questions" / f"{note}.json"


def edit(repo: Path, change: Callable[[dict], None], note: str = LISTS) -> None:
    path = qfile(repo, note)
    data = json.loads(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def messages(repo: Path) -> list[str]:
    return [str(p) for p in validate_repo(repo).problems]


def only(repo: Path) -> str:
    msgs = messages(repo)
    assert len(msgs) == 1, msgs
    return msgs[0]


def test_good_repo(repo: Path) -> None:
    report = validate_repo(repo)
    assert report.problems == [] and report.todo == []
    assert report.card_count == 12 and 16 <= report.question_count <= 20


def test_good_questions_follow_the_supply_shape(repo: Path) -> None:
    qs = []
    for note, lang in ((LISTS, "uk"), (VCS, "uk"), (ENG, "en")):
        questions = json.loads(qfile(repo, note).read_text(encoding="utf-8"))["questions"]
        assert {q["language"] for q in questions} == {lang}
        qs += questions
    assert sum(q["type"] == "choice" for q in qs) / len(qs) >= 0.7


def test_broken_json(repo: Path) -> None:
    qfile(repo).write_text('{"note_path": "x",\n  "questions": [,]}', encoding="utf-8")
    msg = only(repo)
    assert msg.startswith(f".recholl/questions/{LISTS}.json: line 2 col") and "bad JSON" in msg


def test_missing_field(repo: Path) -> None:
    edit(repo, lambda d: d["questions"][3].pop("explanation"))
    assert only(repo).endswith("questions[3].explanation: Field required")


def test_unknown_top_level_field(repo: Path) -> None:
    edit(repo, lambda d: d.update(extra=1))
    assert ": extra: Extra inputs are not permitted" in only(repo)


def test_correct_not_an_option(repo: Path) -> None:
    edit(repo, lambda d: d["questions"][0].update(correct="nope"))
    assert only(repo).endswith("questions[0]: correct must be the exact text of one of the options")


def test_rubric_must_sum_to_one(repo: Path) -> None:
    def change(d: dict) -> None:
        d["questions"][2]["rubric"][0]["points"] = 0.3

    edit(repo, change)
    assert "questions[2]: rubric points must add up to 1, got 0.8" in only(repo)


def test_duplicate_question(repo: Path) -> None:
    edit(
        repo,
        lambda d: d["questions"].append(
            dict(d["questions"][0], correct=d["questions"][0]["options"][1])
        ),
    )
    msg = only(repo)
    assert "questions[12]: duplicate of" in msg and "questions[0]" in msg


def test_wrong_note_path(repo: Path) -> None:
    edit(repo, lambda d: d.update(note_path="Списки.md"))
    assert only(repo).endswith(f"note_path: is 'Списки.md' but this file is for '{LISTS}.md'")


def test_missing_note(repo: Path) -> None:
    shutil.copy(qfile(repo), qfile(repo).with_name("Інше.json"))
    edit(
        repo,
        lambda d: d.update(note_path="CS201-Programing_Basics/Інше.md"),
        note=LISTS[:-6] + "Інше",
    )
    assert "note missing: CS201-Programing_Basics/Інше.md" in only(repo)


def test_missing_card(repo: Path) -> None:
    def change(d: dict) -> None:
        q = d["questions"][0]
        q["card_hashes"] = {"c_0000000000000000": q["card_hashes"].popitem()[1]}
        q["card_ids"] = ["c_0000000000000000"]

    edit(repo, change)
    assert "questions[0]: card c_0000000000000000 no longer exists [Що виведе" in only(repo)


def test_merged_card(repo: Path) -> None:
    card = next(c for c in cards_for_dir(repo) if len(c.sections) > 1 and LISTS in c.note_path)
    old = card.sections[1]

    def change(d: dict) -> None:
        q = d["questions"][0]
        q["card_hashes"] = {old: q["card_hashes"].popitem()[1]}
        q["card_ids"] = [old]

    edit(repo, change)
    assert f"card {old} was merged into {card.id}; regenerate" in only(repo)


def test_ignored_note(repo: Path) -> None:
    (repo / ".recholl-ignore").write_text("CS201-Programing_Basics/\n", encoding="utf-8")
    shutil.rmtree(repo / ".recholl" / "cards" / "CS201-Programing_Basics")
    report = validate_repo(repo)
    assert [str(p) for p in report.problems] == [
        f".recholl/questions/{LISTS}.json: note is ignored by .recholl-ignore "
        f"(or always excluded): {LISTS}.md"
    ]
    assert report.card_count == 3 and report.todo == []


def test_stale_question_after_note_edit(repo: Path) -> None:
    note = repo / f"{LISTS}.md"
    text = note.read_text(encoding="utf-8")
    note.write_text(
        text.replace("`list.sort()` нічого не повертає", "`sort()` повертає None"), encoding="utf-8"
    )
    sort_card = next(c.id for c in cards_for_dir(repo) if c.heading[-1] == "Реверс та сортування")
    report = validate_repo(repo)
    msgs = [str(p) for p in report.problems]
    assert any(f"stale: card {sort_card} changed" in m for m in msgs)
    assert any("stale cards snapshot" in m for m in msgs)
    assert report.todo == [sort_card]


def test_language_field_mismatch(repo: Path) -> None:
    edit(repo, lambda d: d["questions"][0].update(language="en"))
    msgs = messages(repo)
    assert len(msgs) == 2
    assert "language is 'en' but the note is 'uk'" in msgs[0]
    assert "prompt reads as 'uk' but language is 'en'" in msgs[1]


def test_english_prompt_on_uk_note(repo: Path) -> None:
    edit(
        repo,
        lambda d: d["questions"][1].update(prompt="Why is a diff-based VCS slower to restore?"),
        note=VCS,
    )
    assert "questions[1]: prompt reads as 'en' but language is 'uk'" in only(repo)


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        (None, "missing; run `recholl init`"),
        ("2\n", "unsupported format version '2'; this recholl reads 1"),
    ],
)
def test_version(repo: Path, content: str | None, expected: str) -> None:
    path = repo / ".recholl" / "version"
    path.unlink() if content is None else path.write_text(content, encoding="utf-8")
    assert only(repo) == f".recholl/version: {expected}"


def test_stale_cards_snapshot(repo: Path) -> None:
    extra = repo / ".recholl" / "cards" / "gone.json"
    extra.write_text("{}", encoding="utf-8")
    (repo / ".recholl" / "cards" / f"{ENG}.json").unlink()
    msgs = messages(repo)
    assert msgs == [
        f".recholl/cards/{ENG}.json: missing; stale cards snapshot; run `recholl cards . --write`",
        ".recholl/cards/gone.json: stale cards snapshot; run `recholl cards . --write`",
    ]
    assert sorted(write_cards(repo)) == [f".recholl/cards/{ENG}.json", ".recholl/cards/gone.json"]
    assert messages(repo) == []


def test_todo_lists_cards_without_questions(repo: Path) -> None:
    qfile(repo, VCS).unlink()
    report = validate_repo(repo)
    assert report.problems == []
    assert report.todo == [c.id for c in cards_for_dir(repo) if VCS in c.note_path]


def test_non_json_in_questions(repo: Path) -> None:
    (repo / ".recholl" / "questions" / "notes.txt").write_text("x", encoding="utf-8")
    assert (
        only(repo) == ".recholl/questions/notes.txt: not a .json file; only questions belong here"
    )


def test_problem_str() -> None:
    assert str(Problem("f", "", "m")) == "f: m"
    assert str(Problem("f", "w", "m")) == "f: w: m"


def test_write_cards_only_under_recholl_cards(tmp_path: Path) -> None:
    shutil.copytree(NOTES, tmp_path, dirs_exist_ok=True)
    before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    written = write_cards(tmp_path)
    assert len(written) == 3 and all(w.startswith(".recholl/cards/") for w in written)
    assert {p: p.read_bytes() for p in before} == before
    (tmp_path / "CS201-Programing_Basics" / "Списки.md").unlink()
    assert write_cards(tmp_path) == [f".recholl/cards/{LISTS}.json"]
    assert not (tmp_path / ".recholl" / "cards" / "CS201-Programing_Basics").exists()
    assert write_cards(tmp_path) == []


def test_cli_validate(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["validate", str(repo)]) == 0
    out, err = capsys.readouterr()
    assert out == "" and "questions=20 cards=12 todo=0 problems=0" in err

    qfile(repo, VCS).unlink()
    edit(repo, lambda d: d["questions"][0].update(correct="nope"))
    assert main(["validate", str(repo), "--json"]) == 1
    out, err = capsys.readouterr()
    data = json.loads(out)
    keys = {"problems", "todo", "questions", "cards", "languages", "to_check", "blocked"}
    assert set(data) == keys and len(data["to_check"]) == 3 and data["blocked"] == []
    assert data["languages"] == {f"{VCS}.md": "uk", f"{LISTS}.md": "uk", f"{ENG}.md": "en"}
    assert set(data["problems"][0]) == {"file", "where", "message"}
    assert len(data["todo"]) == 2 + 9 and data["cards"] == 12
    assert "problems=1" in err

    assert main(["validate", str(repo / "nope")]) == 2
    (repo / ".recholl-ignore").write_bytes(b"\xff\xfe")
    assert main(["validate", str(repo)]) == 2


def test_cli_validate_commit(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["validate", str(repo), "--commit", "HEAD"]) == 1  # not a git repo
    assert "HEAD: git rev-parse failed" in capsys.readouterr().out


def test_cli_cards_write_is_idempotent(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    shutil.copytree(NOTES, tmp_path, dirs_exist_ok=True)
    assert main(["cards", str(tmp_path), "--write"]) == 0
    assert "3 file(s)" in capsys.readouterr().err
    assert main(["cards", str(tmp_path), "--write"]) == 0
    assert "0 file(s)" in capsys.readouterr().err
    good = {p.relative_to(GOOD): p.read_bytes() for p in (GOOD / "cards").rglob("*.json")}
    root = tmp_path / ".recholl"
    assert {p.relative_to(root): p.read_bytes() for p in (root / "cards").rglob("*.json")} == good
    assert main(["cards", str(tmp_path / "nope"), "--write"]) == 2


# Review fixes


@pytest.mark.parametrize(
    "prompt",
    ["Що повертає list.sort() у Python?", "Яка складність binary search у sorted array?"],
)
def test_uk_prompt_with_latin_terms_is_accepted(repo: Path, prompt: str) -> None:
    edit(repo, lambda d: d["questions"][0].update(prompt=prompt))
    assert messages(repo) == []


def test_en_prompt_quoting_ukrainian_is_accepted(repo: Path) -> None:
    prompt = "Which English word matches «прозорість» in this sentence about teams?"
    edit(repo, lambda d: d["questions"][0].update(prompt=prompt), note=ENG)
    assert messages(repo) == []


def test_card_from_another_note(repo: Path) -> None:
    other = cards_for_dir(repo)[0]  # a CS101 card
    assert other.note_path.startswith("CS101")

    def change(d: dict) -> None:
        q = d["questions"][0]
        q["card_ids"] = [other.id]
        q["card_hashes"] = {other.id: other.content_hash}

    edit(repo, change)
    assert f"card {other.id} is in {other.note_path}, not in this note" in only(repo)


def test_non_json_in_cards_folder(repo: Path) -> None:
    (repo / ".recholl" / "cards" / "notes.txt").write_text("x", encoding="utf-8")
    assert (
        only(repo) == ".recholl/cards/notes.txt: not a .json file; only card snapshots belong here"
    )


def test_write_cards_refuses_a_symlinked_cards_folder(tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "precious.json").write_text("{}", encoding="utf-8")
    notes = tmp_path / "notes"
    (notes / ".recholl").mkdir(parents=True)
    (notes / ".recholl" / "cards").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match="symlink"):
        write_cards(notes)
    assert (outside / "precious.json").exists()


def test_cards_json_and_write_are_exclusive(repo: Path) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["cards", str(repo), "--json", "--write"])
    assert exc.value.code == 2


def test_note_stored_with_an_nfd_name_is_found(repo: Path) -> None:
    nfc = repo / f"{VCS}.md"
    nfd = repo / unicodedata.normalize("NFD", f"{VCS}.md")
    assert nfd != nfc  # "й" decomposes
    nfc.rename(nfd)
    assert messages(repo) == []

import hashlib
import json
import re
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

from recholl.cli import main
from recholl.format.models import ChoiceQuestion, OpenQuestion
from recholl.init import DEFAULT_IGNORE, InitError, init_repo, skill_source
from recholl.notes.ignore import iter_notes

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures" / "notes"
SCHEMAS = ("cards", "note-issues", "questions")
SKILL_FILES = ["SKILL.md", "check-notes.md", "question-examples.md", "grade-answers.md"]
SKILL_FILES += [*(f"schemas/{name}.schema.json" for name in SCHEMAS)]
EXPECTED = sorted(
    [".recholl/version", ".recholl-ignore"]
    + [f"{d}/{f}" for d in (".claude/skills/recholl", ".recholl/skill") for f in SKILL_FILES]
)


def tree(root: Path) -> dict[str, str]:
    """Repo-relative path → sha256 of every file."""
    return {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in root.rglob("*")
        if p.is_file()
    }


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    repo = tmp_path / "notes"
    shutil.copytree(FIXTURES, repo)
    (repo / ".obsidian").mkdir()
    (repo / ".obsidian" / "app.json").write_text("{}")
    (repo / "README.txt").write_text("not a note\n")
    return repo


def test_init_creates_only_expected_files_and_keeps_the_rest(repo: Path) -> None:
    before = tree(repo)
    notes_before = list(iter_notes(repo))
    results = init_repo(repo, force=False)
    assert sorted(path for _, path in results) == EXPECTED
    assert {action for action, _ in results} == {"created"}
    after = tree(repo)
    assert sorted(set(after) - set(before)) == EXPECTED
    assert {k: after[k] for k in before} == before  # every existing file byte-identical
    assert (repo / ".recholl/version").read_text() == "1\n"
    src = skill_source()
    for f in SKILL_FILES:
        assert (repo / ".claude/skills/recholl" / f).read_bytes() == (src / f).read_bytes()
        assert (repo / ".recholl/skill" / f).read_bytes() == (src / f).read_bytes()
    assert list(iter_notes(repo)) == notes_before  # installed SKILL.md is not a note


def test_default_ignore_is_comments_only(repo: Path) -> None:
    init_repo(repo, force=False)
    text = (repo / ".recholl-ignore").read_text()
    assert text == DEFAULT_IGNORE
    lines = [line for line in text.splitlines() if line.strip()]
    assert lines and all(line.startswith("#") for line in lines)
    for word in (".obsidian/", ".trash/", ".git/", ".recholl/", ".claude/", "# private/"):
        assert word in text


def test_second_run_is_up_to_date(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["init", str(repo)]) == 0
    capsys.readouterr()
    assert main(["init", str(repo)]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert sorted(lines) == sorted(f"up-to-date: {p}" for p in EXPECTED)


def test_changed_file_is_kept_unless_forced(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    init_repo(repo, force=False)
    skill = repo / ".claude/skills/recholl/SKILL.md"
    skill.write_text("my own edits\n")
    assert main(["init", str(repo)]) == 1
    out = capsys.readouterr().out
    assert "changed-kept: .claude/skills/recholl/SKILL.md (use --force to replace)" in out
    assert skill.read_text() == "my own edits\n"
    assert main(["init", str(repo), "--force"]) == 0
    assert "replaced: .claude/skills/recholl/SKILL.md" in capsys.readouterr().out
    assert skill.read_bytes() == (skill_source() / "SKILL.md").read_bytes()


def test_existing_ignore_file_is_never_changed(repo: Path) -> None:
    (repo / ".recholl-ignore").write_text("private/\n")
    for force in (False, True):
        results = init_repo(repo, force=force)
        assert ("up-to-date", ".recholl-ignore") in results
        assert (repo / ".recholl-ignore").read_text() == "private/\n"


def test_refuses_a_missing_folder(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["init", str(tmp_path / "nope")]) == 2
    assert "not a folder" in capsys.readouterr().err
    (tmp_path / "file.md").write_text("x")
    with pytest.raises(InitError):
        init_repo(tmp_path / "file.md", force=False)


def test_refuses_to_write_through_a_symlink(repo: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (repo / ".claude").symlink_to(outside)
    with pytest.raises(InitError, match="symlink"):
        init_repo(repo, force=True)
    assert list(outside.iterdir()) == []
    assert not (repo / ".recholl").exists()  # checked before anything was written


def test_wrong_kind_in_the_way_is_refused_before_any_write(repo: Path) -> None:
    (repo / ".recholl" / "skill" / "SKILL.md").mkdir(parents=True)
    with pytest.raises(InitError, match="not a file"):
        init_repo(repo, force=False)
    assert not (repo / ".recholl" / "version").exists()
    assert not (repo / ".claude").exists()


def test_skill_examples_are_valid_questions() -> None:
    assert (skill_source() / "SKILL.md").read_text().startswith("---\nname: recholl\n")
    text = (skill_source() / "question-examples.md").read_text()
    examples = re.findall(r"^```json\n(.*?)^```$", text, flags=re.S | re.M)
    types = {ChoiceQuestion: "choice", OpenQuestion: "open"}
    found = set()
    for raw in examples:
        data = json.loads(raw)
        model = ChoiceQuestion if data["type"] == "choice" else OpenQuestion
        model.model_validate(data)
        found.add(types[model])
    assert found == {"choice", "open"}


def test_wheel_contains_the_skill(tmp_path: Path) -> None:
    uv = shutil.which("uv")
    if uv is None:
        pytest.skip("uv not on PATH: can't build the wheel")
    run = subprocess.run(
        [uv, "build", "--wheel", "-o", str(tmp_path), str(ROOT)],
        capture_output=True,
        text=True,
    )
    assert run.returncode == 0, run.stderr
    [wheel] = tmp_path.glob("*.whl")
    names = set(zipfile.ZipFile(wheel).namelist())
    for f in SKILL_FILES:
        assert f"recholl/_skill/{f}" in names

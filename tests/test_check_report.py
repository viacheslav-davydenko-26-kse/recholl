"""The note-issues report: `recholl issues`, its Markdown and the `validate` rules."""

import json
from pathlib import Path

import pytest
from gitrepo import commit_all, git, init

from recholl.check.report import blocked_cards, render, text_hash, tidy
from recholl.cli import main
from recholl.format.layout import NOTE_ISSUES, NOTE_ISSUES_MD
from recholl.format.models import NoteIssuesFile
from recholl.format.validate import validate_repo, write_cards

BODY = "word " * 100
NOTE = f"# One\n{BODY}\nthe cat sat\n\n# Two\n{BODY}\nthe cat ran `x`\n"


def issue(quote: str, line: int = 1, **more: str) -> dict:
    return dict(line=line, quote=quote, kind="typo", suggestion="fix") | more


def save(root: Path, *issues: dict, text: str = NOTE) -> None:
    note = dict(note_path="a.md", content_hash=text_hash(text), issues=list(issues))
    data = dict(checked_commit="0" * 40, generated_by="agent", notes=[note])
    path = root / NOTE_ISSUES
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def saved(root: Path) -> list[dict]:
    return json.loads((root / NOTE_ISSUES).read_text(encoding="utf-8"))["notes"][0]["issues"]


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "vault"
    (root / ".recholl").mkdir(parents=True)
    (root / ".recholl" / "version").write_text("1\n")
    (root / "a.md").write_text(NOTE, encoding="utf-8")
    write_cards(root)
    init(root)
    commit_all(root)
    return root


def problems(root: Path) -> list[str]:
    return [str(p) for p in validate_repo(root).problems]


def test_write_sets_lines_and_quotes_and_touches_only_the_report(repo: Path) -> None:
    save(repo, issue("cat sat", 99), issue("cat", 8))
    assert len(problems(repo)) == 3  # wrong line, repeated quote, no Markdown
    assert main(["issues", str(repo), "--write"]) == 0
    assert [(i["line"], i["quote"]) for i in saved(repo)] == [(3, "cat sat"), (7, "the cat ran")]
    assert problems(repo) == []
    changed = git(repo, "status", "--porcelain", "-uall").split()[1::2]
    assert changed == [NOTE_ISSUES, NOTE_ISSUES_MD]
    commit_all(repo)
    assert main(["validate", str(repo), "--commit", "HEAD"]) == 0


def test_a_quote_that_is_not_there_stops_the_write(repo: Path, capsys) -> None:
    save(repo, issue("zebra"))
    before = (repo / NOTE_ISSUES).read_bytes()
    assert main(["issues", str(repo), "--write"]) == 1
    assert "zebra" in capsys.readouterr().err
    assert (repo / NOTE_ISSUES).read_bytes() == before and not (repo / NOTE_ISSUES_MD).exists()


def test_write_adds_broken_characters_and_keeps_dismissals(repo: Path) -> None:
    text = NOTE + "\nbad \ue088 one\n"
    (repo / "a.md").write_text(text, encoding="utf-8")
    save(repo, issue("cat sat", status="dismissed"), text=text)
    for _ in range(2):  # the second run changes nothing
        assert main(["issues", str(repo), "--write"]) == 0
        found = [(i["quote"], i["kind"], i["status"]) for i in saved(repo)]
        assert found == [
            ("cat sat", "typo", "dismissed"),
            ("bad \ue088 one", "broken_char", "open"),
        ]


def test_changed_notes_are_due_again_and_are_not_a_problem(repo: Path) -> None:
    assert list(validate_repo(repo).to_check) == ["a.md"]
    save(repo, issue("cat sat", 3))
    main(["issues", str(repo), "--write"])
    assert validate_repo(repo).to_check == {}
    text = NOTE.replace("the cat sat", "the cat sits")
    (repo / "a.md").write_text(text, encoding="utf-8")
    write_cards(repo)
    report = validate_repo(repo)
    assert report.to_check == {"a.md": text_hash(text)}
    assert report.problems == [] and report.blocked == []  # the quote is gone: nothing blocked


def test_cards_with_an_open_issue_need_no_questions_until_dismissed(repo: Path) -> None:
    one, two = validate_repo(repo).todo
    save(repo, issue("cat sat", 3))
    report = validate_repo(repo)
    assert (report.blocked, report.todo) == ([one], [two])
    save(repo, issue("cat sat", 3, status="dismissed"))
    report = validate_repo(repo)
    assert (report.blocked, report.todo) == ([], [one, two])


def test_bad_reports_are_named(repo: Path) -> None:
    save(repo, issue("cat sat", 3, kind="style"))
    assert any("issues[0].kind" in p for p in problems(repo))
    save(repo, issue("two\nlines"))
    assert any("issues[0].quote" in p for p in problems(repo))
    (repo / ".recholl-ignore").write_text("a.md\n")
    save(repo)
    assert any("ignored" in p and "notes[0]" in p for p in problems(repo))


def test_markdown_lists_open_issues_only() -> None:
    issues = [issue("ran `x`", 7), issue("cat sat", 3, status="dismissed")]
    note = dict(note_path="a.md", content_hash="0" * 64, issues=issues)
    data = dict(checked_commit="a" * 40, generated_by="agent", notes=[note])
    text = render(NoteIssuesFile.model_validate(data))
    assert "1 open, 1 dismissed, 1 notes checked" in text and "cat sat" not in text
    assert "- **Line 7** (typo): `` ran `x` ``\n  - fix" in text


def test_tidy_leaves_a_changed_note_alone(repo: Path) -> None:
    save(repo, issue("gone", 5), text="older text")
    report = NoteIssuesFile.model_validate_json((repo / NOTE_ISSUES).read_text())
    assert tidy(repo, report) == (report, [])


def test_blocked_cards_falls_back_to_the_whole_note() -> None:
    cards = {"c1": "one", "c2": "two"}
    assert blocked_cards(["one"], cards) == {"c1"}
    assert blocked_cards(["one", "elsewhere"], cards) == {"c1", "c2"}
    assert blocked_cards([], cards) == set()


def test_the_skills_own_report_passes_validate(tmp_path: Path) -> None:
    """`tests/data/m7/` is what a fresh Claude Code session wrote by following
    `skill/recholl/check-notes.md` (run D in docs/milestones/m7.md)."""
    here = Path(__file__).parent
    for note in (here / "fixtures" / "notes-with-errors").glob("*.md"):
        (tmp_path / note.name).write_bytes(note.read_bytes())
    (tmp_path / NOTE_ISSUES).parent.mkdir(parents=True)
    data = (here / "data" / "m7" / "agent-note-issues.json").read_text(encoding="utf-8")
    (tmp_path / NOTE_ISSUES).write_text(data, encoding="utf-8")
    assert main(["issues", str(tmp_path), "--write"]) == 0
    assert (tmp_path / NOTE_ISSUES).read_text(encoding="utf-8") == data
    report = validate_repo(tmp_path)
    assert report.to_check == {} and report.blocked
    assert [p for p in report.problems if "/reports/" in p.file] == []

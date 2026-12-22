"""The note-issues report: `recholl issues`, its Markdown and the `validate` rules."""

import json
import unicodedata
from pathlib import Path

import pytest
from gitrepo import commit_all, git, init

from recholl.check.report import blocked_cards, render, text_hash, tidy
from recholl.cli import main
from recholl.format.layout import NOTE_ISSUES, NOTE_ISSUES_MD
from recholl.format.models import NoteIssuesFile
from recholl.format.validate import validate_repo, write_cards
from recholl.notes.model import Card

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


def test_tidy_leaves_a_committed_old_entry_alone(repo: Path) -> None:
    save(repo, issue("gone", 5), text="older text")
    report = NoteIssuesFile.model_validate_json((repo / NOTE_ISSUES).read_text())
    assert tidy(repo, report, report) == (report, [])


def test_blocked_cards_match_links_and_headings_or_fall_back_to_the_whole_note() -> None:
    def card(cid: str, heading: str, text: str) -> Card:
        return Card(cid, "a.md", (heading,), text, "", 1, (cid,))

    cards = [card("c1", "Fristh", "by Linus and `a[0]`"), card("c2", "Second", "two")]
    assert blocked_cards(["two"], cards) == {"c2"}
    for quote in ("[Linus]", "by [Linus][1.1]", "## Fristh", "![[x.png]] by Linus", "a[0]"):
        assert blocked_cards([quote], cards) == {"c1"}, quote
    assert blocked_cards(["two", "elsewhere"], cards) == {"c1", "c2"}
    half = [card("c1", "A", "see d and"), card("c2", "B", "step 1 and")]  # was: see [d][1] and
    assert blocked_cards(["1] and"], half) == {"c1", "c2"}
    assert blocked_cards(["[]"], cards) == {"c1", "c2"}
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


def test_two_errors_on_one_line_are_both_kept(repo: Path) -> None:
    text = NOTE + "\nteh cat adn dog\nteh end\nadn end\n"
    (repo / "a.md").write_text(text, encoding="utf-8")
    save(repo, issue("teh", 9), issue("adn", 9), issue("adn", 9), text=text)
    for _ in range(2):
        assert main(["issues", str(repo), "--write"]) == 0
        assert [i["quote"] for i in saved(repo)] == ["teh cat", "cat adn dog"]


def test_a_dismissal_the_agent_lost_is_put_back(repo: Path) -> None:
    save(repo, issue("cat sat", 3, status="dismissed"))
    main(["issues", str(repo), "--write"])
    commit_all(repo)
    save(repo)
    main(["issues", str(repo), "--write"])
    assert [(i["quote"], i["status"]) for i in saved(repo)] == [("cat sat", "dismissed")]
    empty = dict(checked_commit="0" * 40, generated_by="agent", notes=[])
    (repo / NOTE_ISSUES).write_text(json.dumps(empty), encoding="utf-8")
    main(["issues", str(repo), "--write"])
    assert [i["status"] for i in saved(repo)] == ["dismissed"]
    save(repo, issue("cat sat", 3))  # opened again on purpose: stays open
    main(["issues", str(repo), "--write"])
    assert [i["status"] for i in saved(repo)] == ["open"]


def test_a_wrong_hash_is_named_but_an_old_entry_is_not(repo: Path, capsys) -> None:
    save(repo, issue("cat sat", 3), text="something else")
    assert main(["issues", str(repo), "--write"]) == 1
    assert "content_hash" in capsys.readouterr().err
    save(repo, issue("cat sat", 3))
    main(["issues", str(repo), "--write"])
    (repo / "a.md").write_text(NOTE + "more\n", encoding="utf-8")
    commit_all(repo)
    assert main(["issues", str(repo), "--write"]) == 0


def test_a_decomposed_file_name_is_found(repo: Path) -> None:
    (repo / "a.md").rename(repo / unicodedata.normalize("NFD", "Й.md"))
    save(repo, issue("cat sat", 9))
    data = json.loads((repo / NOTE_ISSUES).read_text(encoding="utf-8"))
    data["notes"][0]["note_path"] = unicodedata.normalize("NFC", "Й.md")
    (repo / NOTE_ISSUES).write_text(json.dumps(data), encoding="utf-8")
    assert main(["issues", str(repo), "--write"]) == 0
    assert saved(repo)[0]["line"] == 3


def test_an_agents_own_text_for_a_broken_character_is_kept(repo: Path) -> None:
    text = NOTE + "\nbad \ue088 one\n"
    (repo / "a.md").write_text(text, encoding="utf-8")
    save(repo, issue("bad \ue088 one", kind="broken_char", suggestion="a dash"), text=text)
    main(["issues", str(repo), "--write"])
    assert [i["suggestion"] for i in saved(repo)] == ["a dash"]

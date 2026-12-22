"""M7c: the note-error report in a sync, and what a new check or commit does to an issue."""

import json
import sqlite3
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path

import pytest
from gitrepo import commit_all, git
from test_sync import Vault, words

from recholl.check.config import check_note_errors
from recholl.check.report import text_hash
from recholl.format.layout import NOTE_ISSUES
from recholl.format.models import ChoiceQuestion, question_id
from recholl.notes.cards import split_cards
from recholl.notes.parse import parse_note
from recholl.srs.day import build_day
from recholl.store.protocol import NoteIssueRow, QuestionRow
from recholl.store.sqlite import SqliteStore, _statements, migrations
from recholl.sync.run import fetch, sync

BAD = "print(fruits[1])  # 'banana"
NOTE = f"# One\n\n{words(100, 'alpha')}\n{BAD}\n\n# Two\n\n{words(100, 'beta')}\n"


class Checked(Vault):
    def report(self, *issues: tuple, path: str = "a.md", at: str | None = None) -> None:
        """Write the report the agent would: (quote, status) pairs for the note as it is now."""
        text = (self.up / path).read_text(encoding="utf-8")
        rows = []
        for quote, status in issues:
            line = next(n for n, row in enumerate(text.split("\n"), 1) if quote in row)
            kind = dict(kind="code", suggestion="fix", status=status)
            rows.append(dict(line=line, quote=quote) | kind)
        note = dict(note_path=path, content_hash=at or text_hash(text), issues=rows)
        data = dict(checked_commit="0" * 40, generated_by="agent", notes=[note])
        self.write(NOTE_ISSUES, json.dumps(data))

    def go(self, on: bool = True):
        if git(self.up, "status", "--porcelain").strip():
            commit_all(self.up)
        fetch(self.cfg)
        return sync(self.store, self.cfg.notes_dir, check_errors=on)

    def issues(self) -> list[tuple]:
        return [(i.note_path, i.line, i.quote, i.status) for i in self.store.note_issues()]

    def set(self, **fields) -> None:
        (issue,) = self.store.note_issues()
        self.store.save_note_issue(replace(issue, **fields))


@pytest.fixture
def vault(tmp_path: Path) -> Checked:
    v = Checked(tmp_path)
    v.write("a.md", NOTE)
    v.write("b.md", f"# Other\n\n{words(200, 'gamma')}\n")
    v.report((BAD, "open"))
    return v


def test_accept2_switch_off_imports_nothing_and_checks_nothing(vault: Checked) -> None:
    rep = vault.go(on=False)
    assert vault.issues() == [] and rep.issues == 0 and vault.store.note_checks() == []
    assert vault.store._rows("SELECT count(*) FROM ai_usage WHERE purpose = 'check'") == [(0,)]


def test_import_is_repeatable_and_records_the_checked_note(vault: Checked) -> None:
    for _ in range(2):
        rep = vault.go()
        assert vault.issues() == [("a.md", 4, BAD, "open")] and rep.issues == 1
    (check,) = vault.store.note_checks()
    assert (check.note_path, check.content_hash) == ("a.md", text_hash(NOTE))


def test_accept4_blocked_while_open_and_back_after_not_an_error(vault: Checked) -> None:
    (one, _two) = split_cards(parse_note(NOTE), "a.md")
    vault.go()
    note = vault.store.note_by_path("a.md")
    q = ChoiceQuestion(
        type="choice", card_ids=[one.id], prompt="Що тут?", options=["a", "b", "c"], correct="a",
        explanation="e", language="uk", generated_by="t", source_commit="0" * 40,
        card_hashes={one.id: one.content_hash},
    )  # fmt: skip
    row = QuestionRow(
        question_id(q), note.id, (one.id,), "choice", q.prompt, json.dumps(q.options), "a", "e",
        None, "uk", "t", "0" * 40, json.dumps(q.card_hashes), "active",
    )  # fmt: skip
    vault.store.save_question(row)

    def selected() -> bool:
        days = (build_day(vault.store, date(2026, 12, 22) + timedelta(days=n)) for n in range(8))
        return any(row.id == p.question.id for d in days for p in d.quiz)

    assert not selected()
    vault.set(status="dismissed")
    assert selected()


def test_an_issue_is_the_same_one_after_lines_move(vault: Checked) -> None:
    vault.go()
    vault.write("a.md", "# Zero\n\nnew words here\n\n" + NOTE)
    vault.go()  # not checked again yet
    assert vault.issues() == [("a.md", 8, BAD, "open")]
    vault.report(("# 'banana", "open"))  # the next check quotes less of the same line
    vault.go()
    assert vault.issues() == [("a.md", 8, "# 'banana", "open")]


def test_not_an_error_stays_dismissed_when_found_again(vault: Checked) -> None:
    vault.go()
    vault.set(status="dismissed")
    vault.write("a.md", NOTE.replace("# Two", "more\n\n# Two").replace("print(", "x = print("))
    vault.report((BAD, "open"))  # the same quote on an edited line
    vault.go()
    assert [i[3] for i in vault.issues()] == ["dismissed"]


def test_a_dismissal_in_the_report_is_imported(vault: Checked) -> None:
    vault.go()
    vault.report((BAD, "dismissed"))
    vault.go()
    assert [i[3] for i in vault.issues()] == ["dismissed"]


def test_fixing_the_note_closes_the_issue_though_the_old_quote_is_still_in_it(
    vault: Checked,
) -> None:
    vault.go()
    vault.write("a.md", NOTE.replace("'banana", "'banana'"))
    assert vault.go().issues == 0
    assert [i[3] for i in vault.issues()] == ["fixed"]


def test_fixed_but_still_there_opens_again_only_with_a_new_commit(vault: Checked) -> None:
    vault.go()
    vault.set(status="fixed", notified_at="2026-12-22T10:00:00+00:00")
    vault.go()  # nothing new was pushed: the owner may still be fixing it
    assert [i[3] for i in vault.issues()] == ["fixed"]
    vault.write("other.md", "# Other\n\nunrelated\n")
    vault.go()
    (issue,) = vault.store.note_issues()
    assert (issue.status, issue.notified_at, issue.reopened) == ("open", None, True)


def test_a_new_check_of_an_edited_line_opens_it_again(vault: Checked) -> None:
    vault.go()
    vault.write("a.md", NOTE.replace("print(fruits[1])", "print(fruits[2])"))
    vault.go()
    assert [i[3] for i in vault.issues()] == ["fixed"]
    vault.report(("# 'banana", "open"))
    vault.go()
    assert ("a.md", 4, "# 'banana", "open") in vault.issues()


def test_an_old_report_entry_is_not_applied_and_a_bad_quote_is_named(vault: Checked) -> None:
    vault.report((BAD, "open"), at="1" * 64)
    assert vault.go().problems == [] and vault.issues() == []
    vault.report((BAD, "open"), ("alpha alpha", "open"))  # the second quote isn't unique
    rep = vault.go()
    assert len(vault.issues()) == 1 and "issues[1]" in rep.problems[0]
    vault.write(NOTE_ISSUES, "{")
    assert "can't import" in vault.go().problems[0] and len(vault.issues()) == 1


def test_issues_follow_a_swap_of_two_notes(vault: Checked) -> None:
    vault.go()
    for old, new in (("a.md", "t.md"), ("b.md", "a.md"), ("t.md", "b.md")):
        git(vault.up, "mv", old, new)
    vault.go()
    assert vault.issues() == [("b.md", 4, BAD, "open")]
    assert [c.note_path for c in vault.store.note_checks()] == ["b.md"]


def test_an_ignored_note_leaves_no_quote_behind(vault: Checked) -> None:
    vault.go()
    vault.write(".recholl-ignore", "a.md\n")
    vault.go(on=False)  # also with the switch off
    assert vault.issues() == [] and vault.store.note_checks() == []


def test_a_deleted_note_keeps_its_dismissal_for_a_restore(vault: Checked) -> None:
    vault.go()
    vault.set(status="dismissed")
    (vault.up / "a.md").unlink()
    vault.go()
    vault.write("a.md", NOTE)
    vault.go()
    assert vault.issues() == [("a.md", 4, BAD, "dismissed")]


def test_the_switch_is_off_unless_turned_on() -> None:
    assert not check_note_errors({}) and not check_note_errors({"CHECK_NOTE_ERRORS": "off"})
    assert check_note_errors({"CHECK_NOTE_ERRORS": " On "})
    with pytest.raises(ValueError, match="on or off"):
        check_note_errors({"CHECK_NOTE_ERRORS": "maybe"})


def test_an_existing_database_is_upgraded_and_keeps_its_issues(tmp_path: Path) -> None:
    path = tmp_path / "old.sqlite3"
    db = sqlite3.connect(path, isolation_level=None)
    for number, text in migrations()[:2]:
        for statement in _statements(text):
            db.execute(statement)
        db.execute(f"PRAGMA user_version = {number}")
    db.execute(
        "INSERT INTO note_issue (note_path, quote, kind, status) VALUES ('a.md','q','typo','open')"
    )
    db.close()
    (issue,) = SqliteStore(path).note_issues()
    assert issue == NoteIssueRow(1, "a.md", None, "q", "typo", None, "open")


def test_a_fixed_issue_opens_again_without_a_new_check_but_not_with_the_switch_off(
    vault: Checked,
) -> None:
    vault.go()
    vault.set(status="fixed")
    (vault.up / NOTE_ISSUES).unlink()  # no report: only the line itself says it is still there
    vault.go(on=False)
    assert [i[3] for i in vault.issues()] == ["fixed"]
    vault.write("other.md", "# Other\n\nunrelated\n")
    vault.go()
    assert [i[3] for i in vault.issues()] == ["open"]


def test_a_dismissal_stays_with_its_own_quote(vault: Checked) -> None:
    vault.report(("'banana", "open"))
    vault.go()
    vault.set(status="dismissed")
    vault.report((BAD, "open"), ("'banana", "open"))  # a longer quote on the line comes first
    for _ in range(2):
        vault.go()
        assert [(i[2], i[3]) for i in vault.issues()] == [("'banana", "dismissed"), (BAD, "open")]


def test_a_finding_belongs_to_the_dismissed_issue_rather_than_a_fixed_one(vault: Checked) -> None:
    vault.go()
    vault.set(status="fixed", last_seen_commit=None)
    (old,) = vault.store.note_issues()
    vault.store.save_note_issue(replace(old, id=None, status="dismissed"))
    vault.write("other.md", "# Other\n")
    vault.go()
    assert [i[3] for i in vault.issues()] == ["fixed", "dismissed"]


def test_fixed_on_another_line_stays_fixed_once_a_check_agrees(vault: Checked) -> None:
    vault.go()
    vault.write("a.md", NOTE.replace("# Two", "fruits are defined here\n\n# Two"))
    vault.report()  # checked again: nothing found
    vault.go()
    assert [i[3] for i in vault.issues()] == ["open"]  # one check can miss it: the owner decides
    vault.set(status="fixed")
    for n in range(2):
        vault.write("other.md", f"# Other {n}\n")
        vault.go()
        assert [i[3] for i in vault.issues()] == ["fixed"]
    vault.report((BAD, "open"))
    vault.go()
    assert [i[3] for i in vault.issues()] == ["open"]


def test_an_indentation_fix_closes_the_issue(vault: Checked) -> None:
    vault.go()
    vault.write("a.md", NOTE.replace(BAD, "    " + BAD))
    assert vault.go().issues == 0


def test_of_two_equal_wrong_lines_fixing_one_closes_one(vault: Checked) -> None:
    vault.write("a.md", NOTE + BAD + "\n")
    vault.report((BAD, "open"), (BAD, "open"))
    data = json.loads((vault.up / NOTE_ISSUES).read_text(encoding="utf-8"))
    data["notes"][0]["issues"][1]["line"] = 9
    vault.write(NOTE_ISSUES, json.dumps(data))
    vault.go()
    assert [i[1] for i in vault.issues()] == [4, 9]
    vault.write("a.md", NOTE.replace(BAD, "fine") + BAD + "\n")
    vault.go()
    assert [(i[1], i[3]) for i in vault.issues()] == [(4, "fixed"), (9, "open")]


def test_a_dismissal_counts_even_if_the_note_changed_since(vault: Checked) -> None:
    vault.go()
    vault.report((BAD, "dismissed"))
    vault.write("a.md", NOTE + "more\n")
    vault.go()
    assert [i[3] for i in vault.issues()] == ["dismissed"]

"""The M7 scorer: hits, neutral lines and false positives against the answer key."""

import importlib.util
from pathlib import Path

from recholl.format.models import CheckedNote, NoteIssue, NoteIssuesFile

PATH = Path(__file__).resolve().parent.parent / "scripts" / "eval_note_errors.py"
spec = importlib.util.spec_from_file_location("eval_note_errors", PATH)
ev = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ev)


def report(file: str, *lines: int) -> NoteIssuesFile:
    issues = [NoteIssue(line=n, quote="x", kind="typo", suggestion="y") for n in lines]
    note = CheckedNote(note_path=f"dir/{file}", content_hash="0" * 64, issues=issues)
    return NoteIssuesFile(checked_commit="0" * 40, generated_by="t", notes=[note])


def test_every_known_error_is_on_a_changed_line() -> None:
    changed = ev.changed_lines()
    assert all(lines <= changed[file] for file, lines in ev.KEY.values())


def test_hits_neutral_and_false_positives() -> None:
    hits, false, rows = ev.score(report(ev.LISTS, 19, 50, 160, 12, 263, 1))
    assert (hits, false) == ({2, 6}, 1)  # 19 and 50 are one known error; 12 and 263 are neutral
    verdicts = ["hit #6", "hit #6", "hit #2", "neutral", "neutral", "FALSE POSITIVE"]
    assert [v for v, _ in rows] == verdicts
    assert ev.score(report(ev.VCS, 27, 23, 32, 39))[:2] == ({1}, 0)

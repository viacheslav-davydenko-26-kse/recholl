"""Note issues in the store: what a new check or a new commit does to each one.

An issue is the same one if it is in the same note and either its line reads the same and the
quotes overlap, or the quote is the same. Line numbers are never compared.
"""

import json
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from recholl.check.locate import Place, locate
from recholl.check.report import issue_problems, text_hash
from recholl.format import layout
from recholl.format.models import NoteIssue, NoteIssuesFile
from recholl.store.protocol import NoteCheckRow, NoteIssueRow, Store


def _flat(line: str) -> str:
    return " ".join(line.split())


def _row_text(text: str, line: int) -> str:
    return _flat(text.split("\n")[line - 1])


def _same(row: NoteIssueRow, issue: NoteIssue, line_text: str) -> bool:
    if row.quote == issue.quote:
        return True
    if row.line_text != line_text:
        return False
    # Both quotes are in this one line: compare their places in it.
    old, new = (line_text.find(_flat(q)) for q in (row.quote, issue.quote))
    if old < 0 or new < 0:
        return False
    return Place(1, old, _flat(row.quote)).overlaps(Place(1, new, _flat(issue.quote)))


def record_findings(
    store: Store, note_path: str, text: str, issues: list[NoteIssue], commit: str
) -> None:
    """Save the result of checking `text`, the note as it is at `commit` (the synced one).
    - dismissed: stays dismissed;
    - open: gets the new line and wording;
    - fixed: opens again, unless nothing was committed since the owner said so."""
    rows = [r for r in store.note_issues() if r.note_path == note_path]
    for issue in issues:
        line_text = _row_text(text, issue.line)
        row = next((r for r in rows if _same(r, issue, line_text)), None)
        seen = dict(line=issue.line, line_text=line_text, last_seen_commit=commit)
        if row is None:
            fields = (issue.quote, issue.kind, issue.suggestion, issue.status, commit)
            store.save_note_issue(
                NoteIssueRow(None, note_path, issue.line, *fields, line_text, commit)
            )
            continue
        rows.remove(row)
        words = dict(quote=issue.quote, kind=issue.kind, suggestion=issue.suggestion)
        if issue.status == "dismissed" or row.status == "dismissed":
            store.save_note_issue(replace(row, status="dismissed", **seen, **words))
        elif row.status == "open":
            store.save_note_issue(replace(row, **seen, **words))
        elif row.last_seen_commit != commit:
            store.save_note_issue(_reopen(replace(row, **seen, **words)))
    store.save_note_check(NoteCheckRow(note_path, text_hash(text), commit))


def _reopen(row: NoteIssueRow) -> NoteIssueRow:
    return replace(row, status="open", notified_at=None, reopened=True)


def follow_note(store: Store, note_path: str, text: str, commit: str, reopen: bool) -> None:
    """After a sync: an open issue whose line was changed or removed is fixed; a fixed one whose
    line is still there in a later commit opens again (only if `reopen`)."""
    lines = [_flat(line) for line in text.split("\n")]
    for row in store.note_issues():
        if row.note_path != note_path or row.status == "dismissed":
            continue
        if row.last_seen_commit == commit:
            continue
        there = row.line_text in lines if row.line_text else locate(text, row.quote, 1)
        if not there:
            if row.status == "open":
                store.save_note_issue(replace(row, status="fixed"))
            continue
        near = (n for n, line in enumerate(lines, 1) if line == row.line_text)
        line = min(near, key=lambda n: abs(n - (row.line or 1)), default=row.line)
        row = replace(row, line=line)
        if row.status == "open":
            store.save_note_issue(replace(row, last_seen_commit=commit))
        elif reopen:
            store.save_note_issue(_reopen(replace(row, last_seen_commit=commit)))


def rename_issues(store: Store, moves: dict[str, str]) -> None:
    """`moves`: old path → new path, all at once (so a↔b works)."""
    issues = [i for i in store.note_issues() if i.note_path in moves]
    checks = [c for c in store.note_checks() if c.note_path in moves]
    for issue in issues:
        store.save_note_issue(replace(issue, note_path=moves[issue.note_path]))
    for check in checks:
        store.delete_note_check(check.note_path)
    for check in checks:
        store.save_note_check(replace(check, note_path=moves[check.note_path]))


def forget_notes(store: Store, ignored: Callable[[str], bool]) -> None:
    """An ignored note's text must not stay in the store, and a quote is its text."""
    paths = {i.note_path for i in store.note_issues()} | {c.note_path for c in store.note_checks()}
    for path in filter(ignored, paths):
        store.delete_note_issues(path)
        store.delete_note_check(path)


def import_report(store: Store, root: Path, texts: Callable[[str], str | None], commit: str):
    """Read `.recholl/reports/note-issues.json`. `texts` gives an active note's text or None.
    Returns (issues imported, problems). An entry for an older version of its note is skipped:
    the note is due for a check, which `recholl validate` tells the agent."""
    rel = layout.NOTE_ISSUES
    path = root / rel
    if not path.is_file():
        return 0, []
    if not path.resolve().is_relative_to(root.resolve()):
        return 0, [f"{rel}: symlink out of the notes repo; not read"]
    try:
        report = NoteIssuesFile.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except (ValueError, OSError) as exc:  # JSON, UTF-8 and pydantic errors are ValueErrors
        return 0, [f"{rel}: can't import: {str(exc).splitlines()[0]}"]
    count, problems = 0, []
    for n, note in enumerate(report.notes):
        text = texts(note.note_path)
        if text is None or text_hash(text) != note.content_hash:
            continue
        bad = dict(issue_problems(note, text))
        problems += [f"{rel}: notes[{n}].issues[{i}]: {m}" for i, m in bad.items()]
        good = [issue for i, issue in enumerate(note.issues) if i not in bad]
        record_findings(store, note.note_path, text, good, commit)
        count += len(good)
    return count, problems

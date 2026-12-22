"""Note issues in the store: what a new check or a new commit does to each one.

An issue is the same one if it is in the same note and either its line reads the same and the
quotes overlap, or the quote is the same. Line numbers are never compared.
"""

import json
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from recholl.check.locate import Place
from recholl.check.report import issue_problems, text_hash
from recholl.format import layout
from recholl.format.models import CheckedNote, NoteIssue, NoteIssuesFile
from recholl.store.protocol import NoteCheckRow, NoteIssueRow, Store

# sync_state: [id]. "Not an error" was taken back here, but the agent's report may not know yet.
UNDONE = "issues_undone"
TOLD = "issues_told"  # sync_state: {id: the decision the agent's last pull got}
_FIRST = {"dismissed": 0, "open": 1, "fixed": 2}  # whose issue a finding is, if several fit


def _lines(text: str) -> list[str]:
    """Indentation counts: in code it can be the error."""
    return [line.rstrip() for line in text.split("\n")]


def _overlap(line: str, one: str, two: str) -> bool:
    a, b = line.find(one), line.find(two)
    return a >= 0 and b >= 0 and Place(1, a, one).overlaps(Place(1, b, two))


def _pair(
    rows: list[NoteIssueRow], issues: list[NoteIssue], lines: list[str]
) -> dict[int, NoteIssueRow]:
    """Which stored issue each finding is (by index): the best fit first, over all findings."""

    def line_of(issue: NoteIssue) -> str:
        return lines[issue.line - 1]

    rules: list[Callable[[NoteIssueRow, NoteIssue], bool]] = [
        lambda r, i: r.quote == i.quote and r.line_text == line_of(i),
        lambda r, i: r.quote == i.quote,
        lambda r, i: r.line_text == line_of(i) and _overlap(line_of(i), r.quote, i.quote),
    ]
    left, pairs = list(rows), {}
    for rule in rules:
        for n, issue in enumerate(issues):
            fits = [r for r in left if n not in pairs and rule(r, issue)]
            if fits:
                near = issue.line
                best = min(fits, key=lambda r: (_FIRST[r.status], abs((r.line or 1) - near)))  # noqa: B023
                pairs[n] = best
                left.remove(best)
    return pairs


def record_findings(
    store: Store, note_path: str, text: str, issues: list[NoteIssue], commit: str
) -> None:
    """Save the result of checking `text`, the note as it is at `commit` (the synced one).
    - dismissed: stays dismissed;
    - open: gets the new line and wording; if it isn't reported now, it waits for the owner;
    - fixed: opens again, unless nothing was committed since the owner said so. If it isn't
      reported now, the check agrees: `last_seen_commit` is cleared and it stays fixed."""
    rows = [r for r in store.note_issues() if r.note_path == note_path]
    lines = _lines(text)
    pairs = _pair(rows, issues, lines)
    undone = _undone(store)
    checked = next((c.content_hash for c in store.note_checks() if c.note_path == note_path), None)

    def settled(row: NoteIssueRow) -> bool:
        return row.reopened and row.last_seen_commit is None  # see `set_status`

    for n, issue in enumerate(issues):
        line_text = lines[issue.line - 1]
        if (row := pairs.get(n)) is None:
            words = (issue.quote, issue.kind, issue.suggestion, issue.status)
            new = NoteIssueRow(None, note_path, issue.line, *words, commit, line_text, commit)
            store.save_note_issue(new)
            continue
        now = replace(
            row,
            line=issue.line,
            line_text=line_text,
            last_seen_commit=commit,
            quote=issue.quote,
            kind=issue.kind,
            suggestion=issue.suggestion,
        )
        reported = "open" if row.id in undone else issue.status  # else an older decision wins
        if "dismissed" in (reported, row.status):
            store.save_note_issue(replace(now, status="dismissed"))
        elif row.status == "open":
            store.save_note_issue(now)
        elif row.last_seen_commit != commit and not (settled(row) and text_hash(text) == checked):
            store.save_note_issue(_reopen(now))
    for row in rows:
        if row.status == "fixed" and row not in pairs.values():
            store.save_note_issue(replace(row, last_seen_commit=None))
    store.save_note_check(NoteCheckRow(note_path, text_hash(text), commit))


def _reopen(row: NoteIssueRow) -> NoteIssueRow:
    return replace(row, status="open", notified_at=None, reopened=True)


def _places(rows: list[NoteIssueRow], lines: list[str], commit: str) -> dict[int | None, int]:
    """Issue ID → its line now. Issues with the same text each need a line of their own, so of
    two equal lines that were both wrong, fixing one closes one issue."""
    taken = {(r.quote, r.line) for r in rows if r.last_seen_commit == commit}
    options = [
        (abs(n - (r.line or 1)), r.id, r.quote, n)
        for r in rows
        if r.last_seen_commit != commit
        for n, line in enumerate(lines, 1)
        if (line == r.line_text if r.line_text is not None else r.quote in line)
    ]
    out: dict[int | None, int] = {}
    for _, rid, quote, n in sorted(options):
        if rid not in out and (quote, n) not in taken:
            out[rid] = n
            taken.add((quote, n))
    return out


def follow_note(store: Store, note_path: str, text: str, commit: str, reopen: bool) -> None:
    """After a sync: an open issue whose line was changed or removed is fixed; a fixed one whose
    line is still there in a later commit opens again (only if `reopen`)."""
    rows = [r for r in store.note_issues() if r.note_path == note_path and r.status != "dismissed"]
    # Open ones choose their lines first, so a fixed twin doesn't take one from them.
    is_open = [r for r in rows if r.status == "open"]
    fixed = [r for r in rows if r.status == "fixed" and r.last_seen_commit is not None]
    lines = _lines(text)
    places = _places(is_open, lines, commit)
    for row in is_open:
        if row.last_seen_commit == commit:
            continue
        if row.id in places:
            store.save_note_issue(replace(row, line=places[row.id], last_seen_commit=commit))
        else:
            store.save_note_issue(replace(row, status="fixed"))
    if not reopen:
        return
    held = [
        replace(r, line=places[r.id], last_seen_commit=commit) for r in is_open if r.id in places
    ]
    held += [r for r in is_open if r.last_seen_commit == commit]
    places = _places(held + fixed, lines, commit)
    for row in fixed:
        if row.id in places:
            now = replace(row, line=places[row.id], last_seen_commit=commit)
            store.save_note_issue(_reopen(now))


def set_status(store: Store, issue_id: int, status: str) -> bool:
    """The owner's decision in the bot. False if the issue is gone (its note is ignored now).
    An issue that came back once and is marked fixed again isn't asked about a third time: only
    a check of a changed note can open it. A dismissed one stays so until it is undone ("open"),
    whatever an older message still offers."""
    with store.transaction():
        row = next((r for r in store.note_issues() if r.id == issue_id), None)
        if row is None:
            return False
        if status == "fixed" and row.status == "dismissed":
            return True
        if status == "fixed" and row.status == "open" and row.reopened:
            row = replace(row, last_seen_commit=None)
        if status == "dismissed":
            _set_undone(store, _undone(store) - {row.id})
        elif status == "open" and row.status == "dismissed":
            _set_undone(store, _undone(store) | {row.id})
        store.save_note_issue(replace(row, status=status))
        return True


def _undone(store: Store) -> set[int]:
    return set(json.loads(store.sync_value(UNDONE) or "[]"))


def _set_undone(store: Store, ids: set[int]) -> None:
    store.set_sync_value(UNDONE, json.dumps(sorted(ids)))


def _told(store: Store) -> dict[str, str]:
    return json.loads(store.sync_value(TOLD) or "{}")


def tell_decisions(store: Store) -> list[NoteIssueRow]:
    """`decisions`, and remember that the agent has them now."""
    with store.transaction():
        rows = decisions(store)
        told = _told(store) | {str(r.id): r.status for r in rows}
        store.set_sync_value(TOLD, json.dumps(told))
        return rows


def decisions(store: Store) -> list[NoteIssueRow]:
    """For the agent's report: what is "not an error", and what was and no longer is ("open")."""
    active = {n.path for n in store.notes() if n.status == "active"}
    undone = _undone(store)
    return [
        r if r.status == "dismissed" else replace(r, status="open")
        for r in store.note_issues()
        if r.note_path in active and (r.status == "dismissed" or r.id in undone)
    ]


def open_issues(store: Store) -> list[NoteIssueRow]:
    """In notes that exist now, oldest first."""
    active = {n.path for n in store.notes() if n.status == "active"}
    return [r for r in store.note_issues() if r.status == "open" and r.note_path in active]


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
    left = {r.id for r in store.note_issues()}  # a deleted row's ID can be given to a new one
    if _undone(store) - left:
        _set_undone(store, _undone(store) & left)
    told = {i: status for i, status in _told(store).items() if int(i) in left}
    if told != _told(store):
        store.set_sync_value(TOLD, json.dumps(told))


def _dismiss_known(store: Store, note: CheckedNote, text: str) -> None:
    quotes = {i.quote for i in note.issues if i.status == "dismissed" and i.quote in text}
    undone = _undone(store)
    for row in store.note_issues():
        if row.id in undone:
            continue
        if row.note_path == note.note_path and row.quote in quotes and row.status == "open":
            store.save_note_issue(replace(row, status="dismissed"))


def _forget_undone(store: Store, note: CheckedNote) -> None:
    """The report shows an undone issue as open: from now on its word counts again. Not if the
    agent only heard of the dismissal: then this report is older and that one is on its way."""
    quotes = {i.quote for i in note.issues if i.status == "open"}
    told = _told(store)
    agreed = {
        r.id
        for r in store.note_issues()
        if r.note_path == note.note_path
        and r.quote in quotes
        and told.get(str(r.id)) != "dismissed"
    }
    if (undone := _undone(store)) & agreed:
        _set_undone(store, undone - agreed)


def import_report(store: Store, root: Path, texts: Callable[[str], str | None], commit: str):
    """Read `.recholl/reports/note-issues.json`. `texts` gives an active note's text or None.
    Returns (issues imported, problems). An entry for an older version of its note is skipped:
    the note is due for a check, which `recholl validate` tells the agent. Only its dismissals
    count, for issues that are still in the note."""
    rel = layout.NOTE_ISSUES
    path = root / rel
    if not path.is_file():
        return 0, []
    if not path.resolve().is_relative_to(root.resolve()):
        return 0, [f"{rel}: symlink out of the notes repo; not read"]
    try:
        report = NoteIssuesFile.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except (ValueError, OSError, RecursionError) as exc:  # JSON, UTF-8 and pydantic too
        return 0, [f"{rel}: can't import: {str(exc).splitlines()[0]}"]
    count, problems = 0, []
    for n, note in enumerate(report.notes):
        text = texts(note.note_path)
        if text is None:
            continue
        _forget_undone(store, note)
        if text_hash(text) != note.content_hash:
            _dismiss_known(store, note, text)
            continue
        bad = dict(issue_problems(note, text))
        problems += [f"{rel}: notes[{n}].issues[{i}]: {m}" for i, m in bad.items()]
        good = [issue for i, issue in enumerate(note.issues) if i not in bad]
        record_findings(store, note.note_path, text, good, commit)
        count += len(good)
    return count, problems

"""The server's own check: notes that changed since their last check go to the AI, and what it
finds goes to the store. The report files go to `DATA_DIR/reports/`, never into the checkout,
where a new file could make the next pull fail."""

import json
import logging
from collections.abc import Callable
from pathlib import Path

from recholl.ai.adapter import Adapter, Completion, Request
from recholl.ai.guard import utc_today
from recholl.ai.usage import Notice, month_of
from recholl.check.checker import CheckRun, Stopped, check_notes
from recholl.check.issues import record_findings
from recholl.check.report import write_files
from recholl.format.models import CheckedNote, NoteIssue, NoteIssuesFile
from recholl.store.protocol import NoteIssueRow, Store
from recholl.store.sqlite import data_dir
from recholl.sync import git
from recholl.sync.run import LAST_COMMIT

log = logging.getLogger(__name__)

# sync_state: {path: [hash of the text, days it failed, days when nothing got an answer]}
FAILED = "check_failed"
TRIES = 3  # days; then the note waits until it changes, so it can't cost money every day
SILENT_TRIES = 7  # the same for days without any answer: probably the key or the connection


def gave_up(days: int, silent: int = 0) -> bool:
    return days >= TRIES or silent >= SILENT_TRIES


class Stoppable:
    """Refuses the next call once `stop()` is true. A call already sent is waited for, so that
    what it cost is recorded."""

    def __init__(self, inner: Adapter, stop: Callable[[], bool]) -> None:
        self.inner, self.stop, self.model = inner, stop, inner.model

    def complete(self, request: Request) -> Completion:
        if self.stop():
            raise Stopped("the server is stopping or newer notes were synced")
        return self.inner.complete(request)


def check_changed_notes(
    store: Store, root: Path, adapter: Adapter, stopping: Callable[[], bool] = lambda: False
) -> CheckRun | None:
    """Slow: two AI calls per changed note. Each note is stored as soon as it is checked, so a
    stopped run goes on from there the next day. None: the checkout isn't the synced commit."""
    root = Path(root).absolute()
    commit = git.head(root)

    def outdated() -> bool:
        return store.sync_value(LAST_COMMIT) != commit

    if outdated():
        log.warning("note check skipped: the last sync did not finish")
        return None

    def on_note(note: CheckedNote, text: str) -> None:
        with store.transaction():
            if not outdated():  # else the next run checks the newer text
                record_findings(store, note.note_path, text, note.issues, commit)

    # Only the hashes: dismissals are the store's business, and may change during the run.
    failed = json.loads(store.sync_value(FAILED) or "{}")
    given_up = [
        CheckedNote(note_path=path, content_hash=text, issues=[])  # as if it had been checked
        for path, (text, *days) in failed.items()
        if gave_up(*days)
    ]
    known = {n.note_path: n for n in (*_checked(store, {}), *given_up)}
    old = NoteIssuesFile(checked_commit=commit, generated_by="recholl", notes=list(known.values()))
    calls = Stoppable(adapter, lambda: stopping() or outdated())
    run = check_notes(calls, root, old, on_note=on_note, try_last=failed)
    _remember_failures(store, run, failed)
    write_server_report(store)
    for problem in run.problems:
        log.warning("note check: %s", problem)
    counts = (run.checked, run.reused, len(run.dropped), run.cost)
    log.info("note check: checked=%d unchanged=%d dropped=%d cost=$%.4f", *counts)
    return run


def _remember_failures(store: Store, run: CheckRun, failed: dict[str, list]) -> None:
    """If no note at all was checked, the key or the connection is probably to blame: such days
    are counted apart, and more of them are needed."""
    checked = {c.note_path: c.content_hash for c in store.note_checks()}
    now = {path: row for path, row in failed.items() if checked.get(path) != row[0]}
    for path, text in run.failed.items():
        days, *silent = now[path][1:] if path in now and now[path][0] == text else [0]
        answered = run.checked > 0 or run.unpriced > 0 or run.tokens_in > 0
        now[path] = [text, days + answered, sum(silent) + (not answered)]
    store.set_sync_value(FAILED, json.dumps(now, ensure_ascii=False))
    given_up = [path for path in run.failed if gave_up(*now[path][1:])]
    if given_up:
        text = (
            f"The error check gave up on {len(given_up)} note(s) after several days: "
            f"{', '.join(given_up)[:500]}. It tries again when the note changes."
        )
        store.add_notice(Notice(f"check_failed:{utc_today()}", month_of(utc_today()), text))


def _checked(store: Store, issues: dict[str, list[NoteIssue]]) -> list[CheckedNote]:
    return [
        CheckedNote(
            note_path=c.note_path, content_hash=c.content_hash, issues=issues.get(c.note_path, [])
        )
        for c in store.note_checks()
    ]


def write_server_report(store: Store, only_update: bool = False) -> None:
    """The store's open and dismissed issues as files in `DATA_DIR/reports/`. `only_update`: just
    if they exist, so that a note ignored since then leaves no quote in them. Best effort."""
    try:
        with store.transaction():  # keeps a sync in another process from writing in between
            _write(store, only_update)
    except (OSError, ValueError) as exc:
        log.warning("could not write the note-error report: %s", exc)


def _write(store: Store, only_update: bool) -> None:
    folder = data_dir() / "reports"
    commit = store.sync_value(LAST_COMMIT)
    if commit is None or (only_update and not folder.is_dir()):
        return
    issues: dict[str, list[NoteIssue]] = {}
    for row in sorted(store.note_issues(), key=lambda r: r.line or 0):
        if row.status != "fixed" and (issue := _issue(row)):
            issues.setdefault(row.note_path, []).append(issue)
    notes = _checked(store, issues)
    write_files(folder, NoteIssuesFile(checked_commit=commit, generated_by="recholl", notes=notes))


def _issue(row: NoteIssueRow) -> NoteIssue | None:
    if not row.line or not row.suggestion:
        return None
    fields = dict(kind=row.kind, suggestion=row.suggestion, status=row.status)
    return NoteIssue(line=row.line, quote=row.quote, **fields)

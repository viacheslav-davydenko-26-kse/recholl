"""The server's own check: notes that changed since their last check go to the AI, and what it
finds goes to the store. The report files go to `DATA_DIR/reports/`, never into the checkout,
where a new file could make the next pull fail."""

import logging
from collections.abc import Callable
from pathlib import Path

from recholl.ai.adapter import Adapter, AiError, Completion, Request
from recholl.check.checker import CheckRun, check_notes
from recholl.check.issues import record_findings
from recholl.check.report import write_files
from recholl.format.models import CheckedNote, NoteIssue, NoteIssuesFile
from recholl.store.protocol import NoteIssueRow, Store
from recholl.store.sqlite import data_dir
from recholl.sync import git
from recholl.sync.run import LAST_COMMIT

log = logging.getLogger(__name__)


class _Stoppable:
    """Refuses the next call once `stop()` is true. A call already sent is waited for, so that
    what it cost is recorded."""

    def __init__(self, inner: Adapter, stop: Callable[[], bool]) -> None:
        self.inner, self.stop, self.model = inner, stop, inner.model

    def complete(self, request: Request) -> Completion:
        if self.stop():
            raise AiError("the server is stopping or newer notes were synced")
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
    old = NoteIssuesFile(checked_commit=commit, generated_by="recholl", notes=_checked(store, {}))
    calls = _Stoppable(adapter, lambda: stopping() or outdated())
    run = check_notes(calls, root, old, on_note=on_note)
    write_server_report(store)
    for problem in run.problems:
        log.warning("note check: %s", problem)
    counts = (run.checked, run.reused, len(run.dropped), run.cost)
    log.info("note check: checked=%d unchanged=%d dropped=%d cost=$%.4f", *counts)
    return run


def _checked(store: Store, issues: dict[str, list[NoteIssue]]) -> list[CheckedNote]:
    return [
        CheckedNote(
            note_path=c.note_path, content_hash=c.content_hash, issues=issues.get(c.note_path, [])
        )
        for c in store.note_checks()
    ]


def write_server_report(store: Store, only_update: bool = False) -> None:
    """The store's open and dismissed issues as files in `DATA_DIR/reports/`. `only_update`: just
    if they exist, so that a note ignored since then leaves no quote in them."""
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

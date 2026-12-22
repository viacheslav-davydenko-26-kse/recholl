"""M7 Accept 1: score a note-error report against the answer key in docs/design.md §M7.

    uv run --env-file .env python scripts/eval_note_errors.py --server [--no-thinking]
    uv run python scripts/eval_note_errors.py --report <note-issues.json>

`--server` checks tests/fixtures/notes-with-errors/ with the real AI (under a cent); the
checker gets only those files. `--report` scores a file the skill wrote. Prints every finding,
so a hit on the right line can be read, not only counted."""

import argparse
import json
import sys
from pathlib import Path, PurePosixPath
from unicodedata import normalize

from recholl.format.models import NoteIssuesFile

FIXTURES = Path(__file__).resolve().parent.parent / "tests" / "fixtures"
BROKEN, FIXED = FIXTURES / "notes-with-errors", FIXTURES / "notes"
VCS, LISTS = "Системи контролю версій.md", "Списки.md"
KEY = {  # known error → (file, lines; any one counts)
    1: (VCS, {27}),
    2: (LISTS, {160}),
    3: (LISTS, {194}),
    4: (LISTS, {87}),
    5: (LISTS, {90}),
    6: (LISTS, {19, 50, 111, 168}),
    7: (LISTS, {55}),
    8: (LISTS, {169}),
}
MIN_FOUND, MAX_FALSE = 7, 2


def changed_lines() -> dict[str, set[int]]:
    """Lines that differ from the fixed copy. A finding on any other line is a false positive."""
    fixed = {normalize("NFC", p.name): p for p in FIXED.rglob("*.md")}
    out = {}
    for path in BROKEN.glob("*.md"):
        name = normalize("NFC", path.name)
        pair = [p.read_text(encoding="utf-8").split("\n") for p in (path, fixed[name])]
        rows = enumerate(zip(*pair, strict=True), 1)  # the copies have equal line counts
        out[name] = {n for n, (a, b) in rows if a != b}
    return out


def score(report: NoteIssuesFile) -> tuple[set[int], int, list[tuple[str, str]]]:
    """Known errors found, false positives, and (verdict, finding) rows."""
    changed = changed_lines()
    hits, false, rows = set(), 0, []
    for note in report.notes:
        name = normalize("NFC", PurePosixPath(note.note_path).name)
        if name not in changed:
            raise SystemExit(f"not one of the two test notes: {note.note_path}")
        for i in note.issues:
            known = {k for k, (file, lines) in KEY.items() if file == name and i.line in lines}
            if known:
                verdict = "hit #" + ", #".join(map(str, sorted(known)))
                hits |= known
            elif i.line in changed[name]:
                verdict = "neutral"
            else:
                verdict = "FALSE POSITIVE"
                false += 1
            cells = (f"{name}:{i.line}", i.kind, f"`{i.quote}`", " ".join(i.suggestion.split()))
            rows.append((verdict, " | ".join(c.replace("|", "\\|") for c in cells)))
    return hits, false, rows


def server_report(thinking: bool) -> NoteIssuesFile | None:
    from recholl.ai.config import AiConfig
    from recholl.ai.factory import build_adapter
    from recholl.check.checker import check_notes
    from recholl.store.sqlite import SqliteStore

    config = AiConfig.from_env()
    store = SqliteStore.open_default()  # eval spending counts against the real month
    try:
        run = check_notes(build_adapter(config, store), BROKEN, thinking=thinking)
    finally:
        store.close()
    print(
        f"model: {config.model}, thinking: {'on' if thinking else 'off'}, "
        f"tokens in/out: {run.tokens_in}/{run.tokens_out}, cost: ${run.cost:.6f}, "
        f"dropped findings: {len(run.dropped)}"
    )
    for item in run.dropped:
        print(f"dropped: {item}")
    for problem in run.problems:
        print(f"problem: {problem}")
    return None if run.problems else run.report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--server", action="store_true")
    source.add_argument("--report", type=Path)
    parser.add_argument("--no-thinking", action="store_true")
    args = parser.parse_args()
    if args.server:
        report = server_report(not args.no_thinking)
        if report is None:
            print("not scored: a note was not checked")
            return 2
    else:
        report = NoteIssuesFile.model_validate(json.loads(args.report.read_text("utf-8")))
        print(f"report by: {report.generated_by}")
    hits, false, rows = score(report)
    print("\n| Verdict | Where | Kind | Quote | Suggestion |\n|---|---|---|---|---|")
    for verdict, finding in rows:
        print(f"| {verdict} | {finding} |")
    missed = sorted(set(KEY) - hits)
    print(f"\nfound: {len(hits)}/{len(KEY)} (need >= {MIN_FOUND}), missed: {missed or 'none'}")
    print(f"false positives: {false} (need <= {MAX_FALSE})")
    return 0 if len(hits) >= MIN_FOUND and false <= MAX_FALSE else 1


if __name__ == "__main__":
    sys.exit(main())

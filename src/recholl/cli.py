"""Command-line entry point: `recholl`."""

import argparse
import json
import statistics
import sys
import time
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path

from recholl import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="recholl", description=__doc__)
    parser.add_argument("--version", action="version", version=f"recholl {__version__}")
    sub = parser.add_subparsers(dest="command")
    cards = sub.add_parser("cards", help="split notes into cards; --write saves .recholl/cards/")
    cards.add_argument("dir", type=Path, help="notes folder (an Obsidian vault)")
    mode = cards.add_mutually_exclusive_group()
    mode.add_argument("--json", action="store_true", help="print the cards as a JSON array")
    mode.add_argument(
        "--write", action="store_true", help="write the snapshot to .recholl/cards/ instead"
    )
    check = sub.add_parser("validate", help="check .recholl/ against the notes (read-only)")
    check.add_argument("repo", type=Path, nargs="?", default=Path("."), help="notes repo")
    check.add_argument("--json", action="store_true", help="print the report as JSON")
    check.add_argument("--commit", metavar="REV", help="also check that REV only changes .recholl/")
    init = sub.add_parser("init", help="install the agent skill into a notes repo")
    init.add_argument("repo", type=Path, help="notes repo (git checkout)")
    init.add_argument("--force", action="store_true", help="replace changed skill files")
    return parser


def cmd_init(repo: Path, force: bool) -> int:
    from recholl.init import InitError, init_repo

    try:
        results = init_repo(repo, force)
    except (InitError, OSError) as exc:
        print(f"recholl: {exc}", file=sys.stderr)
        return 2
    for action, path in results:
        hint = " (use --force to replace)" if action == "changed-kept" else ""
        print(f"{action}: {path}{hint}")
    if any(action in ("created", "replaced") for action, _ in results):
        print(
            "next: commit these files (git add .claude/skills/recholl .recholl .recholl-ignore),"
            " then ask your agent to generate with recholl",
            file=sys.stderr,
        )
    return 1 if any(action == "changed-kept" for action, _ in results) else 0


def cmd_cards(root: Path, as_json: bool) -> int:
    from recholl.notes.cards import cards_for_dir

    if not root.is_dir():
        print(f"recholl: not a folder: {root}", file=sys.stderr)
        return 2
    start = time.perf_counter()
    try:
        cards = cards_for_dir(root)
    except (ValueError, OSError) as exc:
        print(f"recholl: {exc}", file=sys.stderr)
        return 2
    elapsed = time.perf_counter() - start
    if as_json:
        rows = [asdict(c) for c in cards]  # tuples become JSON arrays
        print(json.dumps(rows, ensure_ascii=False, indent=2))
    else:
        for c in cards:
            title = " › ".join((c.note_path, *c.heading))
            print(f"── {title}  [{c.id}, {c.words} words]\n{c.text}\n")
    words = [c.words for c in cards] or [0]
    notes = len({c.note_path for c in cards})
    print(
        f"notes_with_cards={notes} cards={len(cards)} "
        f"words min/median/max={min(words)}/{statistics.median(words):g}/{max(words)} "
        f"time={elapsed:.2f}s",
        file=sys.stderr,
    )
    return 0


def cmd_cards_write(root: Path) -> int:
    from recholl.format.validate import write_cards

    if not root.is_dir():
        print(f"recholl: not a folder: {root}", file=sys.stderr)
        return 2
    try:
        changed = write_cards(root)
    except (ValueError, OSError) as exc:
        print(f"recholl: {exc}", file=sys.stderr)
        return 2
    print(f"cards snapshot: {len(changed)} file(s) written or removed", file=sys.stderr)
    return 0


def cmd_validate(root: Path, as_json: bool, commit: str | None) -> int:
    from recholl.format.validate import check_commit, validate_repo

    if not root.is_dir():
        print(f"recholl: not a folder: {root}", file=sys.stderr)
        return 2
    try:
        report = validate_repo(root)
    except (ValueError, OSError) as exc:
        print(f"recholl: {exc}", file=sys.stderr)
        return 2
    problems = report.problems + (check_commit(root, commit) if commit else [])
    if as_json:
        out = {
            "problems": [asdict(p) for p in problems],
            "todo": report.todo,
            "questions": report.question_count,
            "cards": report.card_count,
            "languages": report.languages,
        }
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        for p in problems:
            print(p)
    print(
        f"questions={report.question_count} cards={report.card_count} "
        f"todo={len(report.todo)} problems={len(problems)}",
        file=sys.stderr,
    )
    return 1 if problems else 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "cards":
        return cmd_cards_write(args.dir) if args.write else cmd_cards(args.dir, args.json)
    if args.command == "validate":
        return cmd_validate(args.repo, args.json, args.commit)
    if args.command == "init":
        return cmd_init(args.repo, args.force)
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

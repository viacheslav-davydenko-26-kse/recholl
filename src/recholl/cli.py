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
    cards = sub.add_parser("cards", help="split a notes folder into cards (read-only)")
    cards.add_argument("dir", type=Path, help="notes folder (an Obsidian vault)")
    cards.add_argument("--json", action="store_true", help="print the cards as a JSON array")
    return parser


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
        rows = [asdict(c) | {"heading": list(c.heading)} for c in cards]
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


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "cards":
        return cmd_cards(args.dir, args.json)
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

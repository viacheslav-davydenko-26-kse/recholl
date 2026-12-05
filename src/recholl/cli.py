"""Command-line entry point: `recholl`."""

import argparse
from collections.abc import Sequence

from recholl import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="recholl", description=__doc__)
    parser.add_argument("--version", action="version", version=f"recholl {__version__}")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    parser.parse_args(argv)
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

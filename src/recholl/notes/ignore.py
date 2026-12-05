"""Which files in a notes folder are notes: `*.md`, minus defaults and `.recholl-ignore`."""

from collections.abc import Iterator
from pathlib import Path

ALWAYS_EXCLUDED = (".obsidian", ".trash", ".git", ".recholl")
IGNORE_FILE = ".recholl-ignore"


def iter_notes(root: Path) -> Iterator[Path]:
    """Yield the absolute path of every note under `root`, sorted by relative POSIX path.

    Folders in ALWAYS_EXCLUDED are skipped and can't be re-included. The root
    `.recholl-ignore` (gitignore syntax) applies on top; only `*.md` files are yielded.
    Folder symlinks are not followed. Never writes anything.
    """
    raise NotImplementedError

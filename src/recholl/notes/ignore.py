"""Which files in a notes folder are notes: `*.md`, minus defaults and `.recholl-ignore`."""

import os
import unicodedata
from collections.abc import Iterator
from pathlib import Path

from pathspec import GitIgnoreSpec

ALWAYS_EXCLUDED = (".obsidian", ".trash", ".git", ".recholl")
IGNORE_FILE = ".recholl-ignore"
NOTE_SUFFIX = ".md"  # case-sensitive: `x.MD` is not a note


def iter_notes(root: Path) -> Iterator[Path]:
    """Yield the absolute path of every note under `root`, sorted by relative POSIX path.

    Folders in ALWAYS_EXCLUDED are skipped and can't be re-included. The root
    `.recholl-ignore` (gitignore syntax) applies on top; only `*.md` files are yielded.
    Folder symlinks are not followed. Never writes anything.
    """
    root = Path(root).absolute()
    if not root.is_dir():
        raise NotADirectoryError(f"notes root is not a directory: {root}")
    spec = _load_spec(root / IGNORE_FILE)
    real_root = root.resolve()
    found: list[tuple[str, Path]] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        here = Path(dirpath)
        # Pruning in place: git never re-includes a file whose parent folder is excluded.
        dirnames[:] = sorted(
            d
            for d in dirnames
            if d not in ALWAYS_EXCLUDED and not spec.match_file(_rel(here / d, root) + "/")
        )
        for name in filenames:
            path = here / name
            rel = _rel(path, root)
            if not name.endswith(NOTE_SUFFIX) or spec.match_file(rel):
                continue
            if not path.is_file() or not path.resolve().is_relative_to(real_root):
                continue  # broken symlink, or a symlink pointing outside the notes
            found.append((rel, path))
    for _, path in sorted(found):
        yield path


def _rel(path: Path, root: Path) -> str:
    """POSIX path relative to root, NFC-normalised so NFC patterns match NFD names."""
    return unicodedata.normalize("NFC", path.relative_to(root).as_posix())


def _load_spec(path: Path) -> GitIgnoreSpec:
    if not path.is_file():
        return GitIgnoreSpec.from_lines([])
    try:
        text = path.read_bytes().decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        # Fail closed: dropping the patterns would expose notes the owner meant to keep out.
        raise ValueError(f"{path} is not valid UTF-8; fix it before reading notes") from exc
    return GitIgnoreSpec.from_lines(text.splitlines())

"""Which files in a notes folder are notes: `*.md`, minus defaults and `.recholl-ignore`."""

import os
import unicodedata
from collections.abc import Iterator
from pathlib import Path

from pathspec import GitIgnoreSpec

# `.claude` holds the agent skill (`recholl init`), whose SKILL.md must not become a note.
ALWAYS_EXCLUDED = (".obsidian", ".trash", ".git", ".recholl", ".claude")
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
            if not path.is_file():
                continue  # broken symlink
            if path.is_symlink() and not _target_allowed(path.resolve(), real_root, spec):
                continue  # points outside the notes, or at an ignored or excluded file
            found.append((rel, path))
    for _, path in sorted(found):
        yield path


def _target_allowed(target: Path, real_root: Path, spec: GitIgnoreSpec) -> bool:
    """A file symlink counts only if its target would itself be yielded (fail closed)."""
    if not target.is_relative_to(real_root):
        return False
    return not _excluded(_rel(target, real_root), spec)


def _excluded(rel: str, spec: GitIgnoreSpec) -> bool:
    parts = rel.split("/")
    if any(p in ALWAYS_EXCLUDED for p in parts) or not rel.endswith(NOTE_SUFFIX):
        return True
    folders = ("/".join(parts[:i]) + "/" for i in range(1, len(parts)))
    return spec.match_file(rel) or any(spec.match_file(f) for f in folders)


def is_excluded(root: Path, rel: str) -> bool:
    """True if the note path `rel` (POSIX, relative to `root`) is skipped by the default
    rules or the root `.recholl-ignore`, whether or not the file exists."""
    rel = unicodedata.normalize("NFC", rel)
    return _excluded(rel, _load_spec(Path(root) / IGNORE_FILE))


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

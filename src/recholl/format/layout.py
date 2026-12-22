"""Where things live in `.recholl/`. Paths are POSIX, relative to the notes repo root."""

import unicodedata

from recholl.notes.ignore import NOTE_SUFFIX

ROOT = ".recholl"
VERSION_FILE = f"{ROOT}/version"
CARDS = f"{ROOT}/cards"
QUESTIONS = f"{ROOT}/questions"
SKILL = f"{ROOT}/skill"
REPORTS = f"{ROOT}/reports"
NOTE_ISSUES = f"{REPORTS}/note-issues.json"
NOTE_ISSUES_MD = f"{REPORTS}/note-issues.md"


def data_path(folder: str, note_path: str) -> str:
    """`CARDS` or `QUESTIONS` file for a note: `a/b.md` → `.recholl/questions/a/b.json`."""
    note_path = unicodedata.normalize("NFC", note_path)
    if not note_path.endswith(NOTE_SUFFIX):
        raise ValueError(f"not a note path: {note_path}")
    return f"{folder}/{note_path[: -len(NOTE_SUFFIX)]}.json"


def note_path_for(folder: str, rel: str) -> str:
    """Inverse of `data_path`: `.recholl/questions/a/b.json` → `a/b.md`."""
    rel = unicodedata.normalize("NFC", rel)
    if not rel.startswith(folder + "/") or not rel.endswith(".json"):
        raise ValueError(f"not a {folder} file: {rel}")
    return rel[len(folder) + 1 : -len(".json")] + NOTE_SUFFIX

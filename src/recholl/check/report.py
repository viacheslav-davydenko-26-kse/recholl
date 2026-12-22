"""The note-error report: `.recholl/reports/note-issues.json` and the same as Markdown."""

import hashlib
import json
import os
import re
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Protocol
from unicodedata import normalize

from recholl.check.locate import Place, broken_lines, locate
from recholl.format import layout
from recholl.format.lang import note_language
from recholl.format.models import CheckedNote, NoteIssue, NoteIssuesFile
from recholl.notes.cards import read_note
from recholl.notes.ignore import iter_notes
from recholl.notes.parse import EMBEDS
from recholl.sync import git

BROKEN_TEXT = {
    "uk": "Пошкоджений символ ({codes}), ймовірно після копіювання з PDF. Впишіть правильний.",
    "en": "Broken character ({codes}), probably from copying a PDF. Type the right one.",
}


def text_hash(text: str) -> str:
    """The same hash the server stores as the note's `content_hash`."""
    return hashlib.sha256(text.encode()).hexdigest()


def broken_issues(text: str, language: str) -> list[tuple[Place, NoteIssue]]:
    out = []
    for place, codes in broken_lines(text):
        suggestion = BROKEN_TEXT[language].format(codes=codes)
        fields = dict(kind="broken_char", suggestion=suggestion)
        out.append((place, NoteIssue(line=place.line, quote=place.quote, **fields)))
    return out


def merge_findings(text: str, language: str, found: list[tuple[Place, NoteIssue]]):
    """Broken characters found by code first, then the AI's findings that don't overlap an
    earlier one; in line order."""
    kept = broken_issues(text, language)
    broken = list(kept)
    for place, issue in found:
        # A different error next to a broken character is still reported.
        rivals = broken if issue.kind == "broken_char" else kept[len(broken) :]
        if not any(place.overlaps(other) for other, _ in rivals):
            kept.append((place, issue))
    return [issue for _, issue in sorted(kept, key=lambda k: (k[0].line, k[0].start))]


def keep_dismissed(text: str, old: CheckedNote | None, issues: list[NoteIssue]) -> list[NoteIssue]:
    """What the owner dismissed stays dismissed while its text is in the note, whether or not
    this check reported it again."""
    kept: list[tuple[Place, NoteIssue]] = []
    for issue in old.issues if old else []:
        if issue.status == "dismissed" and (place := locate(text, issue.quote, issue.line)):
            fields = dict(line=place.line, quote=place.quote)
            kept.append((place, issue.model_copy(update=fields)))
    out = [issue for _, issue in kept]
    for issue in issues:
        place = locate(text, issue.quote, issue.line)
        if not any(place and place.overlaps(other) for other, _ in kept):
            out.append(issue)
    return sorted(out, key=lambda i: i.line)


def load_report(root: Path) -> NoteIssuesFile | None:
    path = Path(root) / layout.NOTE_ISSUES
    if not path.is_file():
        return None
    try:
        return NoteIssuesFile.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except (ValueError, OSError) as exc:
        # Stop: overwriting it would lose the owner's dismissals.
        raise ValueError(f"can't read {layout.NOTE_ISSUES}: {str(exc).splitlines()[0]}") from None


def render(report: NoteIssuesFile) -> str:
    """The report as Markdown, for reading. Always made from the JSON, never by hand."""
    dismissed = sum(i.status == "dismissed" for n in report.notes for i in n.issues)
    open_ = [(n.note_path, [i for i in n.issues if i.status == "open"]) for n in report.notes]
    count = sum(len(issues) for _, issues in open_)
    out = [
        "# Note issues",
        "",
        f"{count} open, {dismissed} dismissed, {len(report.notes)} notes checked at commit "
        f"`{report.checked_commit[:12]}` by {report.generated_by}.",
        "",
        "Made by `recholl` from `note-issues.json`; edits here are lost.",
    ]
    for path, issues in open_:
        if issues:
            out += ["", f"## {path}", ""]
        for i in issues:
            fence = "`" * (max(map(len, re.findall("`+", i.quote)), default=0) + 1)
            pad = " " if "`" in i.quote else ""
            suggestion = " ".join(i.suggestion.split())
            out.append(f"- **Line {i.line}** ({i.kind}): {fence}{pad}{i.quote}{pad}{fence}")
            out.append(f"  - {suggestion}")
    return "\n".join(out) + "\n"


def write_report(root: Path, report: NoteIssuesFile) -> Path:
    """Write both files in a notes repo; returns the JSON's path."""
    root = Path(root).resolve()
    for rel in (layout.NOTE_ISSUES, layout.NOTE_ISSUES_MD):
        if (root / rel).resolve() != root / rel:
            raise ValueError(f"refusing to write through a symlink: {rel}")
    write_files((root / layout.NOTE_ISSUES).parent, report)
    return root / layout.NOTE_ISSUES


def write_files(folder: Path, report: NoteIssuesFile) -> None:
    data = json.dumps(report.model_dump(mode="json"), ensure_ascii=False, indent=2) + "\n"
    files = {layout.NOTE_ISSUES: data, layout.NOTE_ISSUES_MD: render(report)}
    folder.mkdir(parents=True, exist_ok=True)
    for rel, text in files.items():
        path = folder / Path(rel).name
        new = path.with_name(f".{path.name}.tmp")
        new.unlink(missing_ok=True)  # left by a crash; never followed if it is a symlink
        new.write_text(text, encoding="utf-8")
        os.replace(new, path)  # a crash can't leave half a report


def committed_report(root: Path) -> NoteIssuesFile | None:
    """The report in the last commit, or None (no commit, no report or an unreadable one)."""
    try:
        text = git.run(Path(root), "show", f"HEAD:./{layout.NOTE_ISSUES}")
        return NoteIssuesFile.model_validate(json.loads(text))
    except (git.GitError, ValueError):
        return None


def tidy(
    root: Path, report: NoteIssuesFile, committed: NoteIssuesFile | None = None
) -> tuple[NoteIssuesFile, list[str]]:
    """What an agent wrote, with each line and quote set by code, broken characters added and
    any dismissal it lost since `committed` put back; and what the agent has to fix."""
    root = Path(root).absolute()
    paths = {normalize("NFC", p.relative_to(root).as_posix()): p for p in iter_notes(root)}
    before = {n.note_path: n for n in committed.notes} if committed else {}
    notes, problems = [], []
    for note in report.notes:
        text = read_note(paths[note.note_path]) if note.note_path in paths else None
        if text is None:
            notes.append(note)  # `validate` names it
        elif text_hash(text) == note.content_hash:
            tidied, bad = _tidy_note(note, text, before.get(note.note_path))
            notes.append(tidied)
            problems += bad
        else:
            notes.append(note)
            # An old entry may wait for its next check; the owner's decisions can still change.
            if _undecided(note) != _undecided(before.get(note.note_path)):
                problems.append(f"{note.note_path}: content_hash is not the one in `to_check`")
    listed = {n.note_path for n in report.notes}
    for path, old in before.items():
        if (
            path in paths
            and path not in listed
            and any(i.status == "dismissed" for i in old.issues)
        ):
            notes.append(old)
    return report.model_copy(update=dict(notes=notes)), problems


def _undecided(note: CheckedNote | None) -> CheckedNote | None:
    if note is None:
        return None
    issues = [i.model_copy(update=dict(status="open")) for i in note.issues]
    return note.model_copy(update=dict(issues=issues))


def _tidy_note(
    note: CheckedNote, text: str, before: CheckedNote | None
) -> tuple[CheckedNote, list[str]]:
    placed: dict[tuple[int, str], tuple[Place, NoteIssue]] = {}  # only exact repeats are dropped
    problems = []
    for i in note.issues:
        if (place := locate(text, i.quote, i.line)) is None:
            problems.append(f"{note.note_path}: quote not on any one line: {i.quote[:80]}")
            continue
        key = (place.line, place.quote)
        if key not in placed or i.status == "dismissed":
            fields = dict(line=place.line, quote=place.quote)
            placed[key] = (place, i.model_copy(update=fields))
    for i in before.issues if before else []:
        if i.status == "dismissed" and (place := locate(text, i.quote, i.line)):
            fields = dict(line=place.line, quote=place.quote)
            placed.setdefault((place.line, place.quote), (place, i.model_copy(update=fields)))
    known = [p for p, i in placed.values() if i.kind == "broken_char" or i.status == "dismissed"]
    for place, issue in broken_issues(text, note_language([text]) or "en"):
        if not any(place.overlaps(other) for other in known):
            placed[(place.line, place.quote)] = (place, issue)
    ordered = sorted(placed.values(), key=lambda k: (k[0].line, k[0].start))
    return note.model_copy(update=dict(issues=[i for _, i in ordered])), problems


def issue_problems(note: CheckedNote, text: str) -> list[tuple[int, str]]:
    """(issue index, message) for quotes that aren't where the report says."""
    out = []
    lines = text.split("\n")
    for n, i in enumerate(note.issues):
        if i.line > len(lines) or i.quote not in lines[i.line - 1]:
            out.append((n, f"quote is not on line {i.line}"))
        elif (place := locate(text, i.quote, i.line)) and place.quote != i.quote:
            out.append((n, "quote occurs more than once in the note; make it longer"))
    return out


class CardText(Protocol):
    @property
    def id(self) -> str: ...
    @property
    def heading(self) -> Sequence[str]: ...
    @property
    def text(self) -> str: ...


def _plain(text: str) -> str:
    """Without embeds, link targets, square brackets and heading marks. Cards lose some of these,
    and a quote may cut a link in half, so both sides are compared without them."""
    for pattern in EMBEDS:
        text = pattern.sub("", text)
    text = re.sub(r"\]\[[^\]\n]*\]?", "]", text)
    return " ".join(re.sub(r"^#+\s|[\[\]]", "", text).split())


def blocked_cards(quotes: Iterable[str], cards: Iterable[CardText]) -> set[str]:
    """IDs of the cards that open issues point at: the card whose text (or heading) holds the
    quote, or all of the note's cards if one quote is in none of them (can't tell which)."""
    cards = list(cards)
    blocked: set[str] = set()
    for quote in quotes:
        hit = {c.id for c in cards if quote and quote in c.text}
        # Half a bracket pair is ambiguous without its other half: leave it to the fallback.
        paired = quote.count("[") == quote.count("]")
        if not hit and paired and (plain := _plain(quote)):
            hit = {c.id for c in cards if any(plain in _plain(t) for t in (*c.heading, c.text))}
        if not hit:
            return {c.id for c in cards}
        blocked |= hit
    return blocked

"""Check a notes repo's `.recholl/` against its notes; write the cards snapshot.

Never writes note files: `write_cards` writes only under `.recholl/cards/`.
"""

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from unicodedata import normalize

from pydantic import ValidationError

from recholl.check.report import blocked_cards, issue_problems, render, text_hash
from recholl.format import layout
from recholl.format.lang import note_language, prompt_language
from recholl.format.models import (
    FORMAT_VERSION,
    ChoiceQuestion,
    NoteIssuesFile,
    OpenQuestion,
    QuestionsFile,
    question_id,
)
from recholl.notes.cards import cards_for_dir, read_note
from recholl.notes.ignore import is_excluded, iter_notes
from recholl.notes.model import Card
from recholl.sync import git

STALE_SNAPSHOT = "stale cards snapshot; run `recholl cards . --write`"
STALE = "stale: "
_BAD = object()


@dataclass(frozen=True)
class Problem:
    file: str
    where: str
    message: str

    def __str__(self) -> str:
        return ": ".join(p for p in (self.file, self.where, self.message) if p)


@dataclass
class Report:
    problems: list[Problem] = field(default_factory=list)
    todo: list[str] = field(default_factory=list)  # card IDs with no valid, fresh question
    question_count: int = 0
    card_count: int = 0
    languages: dict[str, str | None] = field(default_factory=dict)  # note path → uk / en
    to_check: dict[str, str] = field(default_factory=dict)  # note path → hash; not checked yet
    blocked: list[str] = field(default_factory=list)  # card IDs with an open issue; not in todo


def _by_note(cards: list[Card]) -> dict[str, list[Card]]:
    out: dict[str, list[Card]] = {}
    for c in cards:
        out.setdefault(c.note_path, []).append(c)
    return out


def _snapshots(cards: list[Card]) -> dict[str, str]:
    """`.recholl/cards/...json` path → the text `write_cards` writes there."""
    return {
        layout.data_path(layout.CARDS, note): json.dumps(
            {"note_path": note, "cards": [asdict(c) for c in cs]}, ensure_ascii=False, indent=2
        )
        + "\n"
        for note, cs in _by_note(cards).items()
    }


def _files(root: Path, folder: str) -> list[tuple[str, Path]]:
    base = root / folder
    paths = sorted(p for p in base.rglob("*") if p.is_file()) if base.is_dir() else []
    return [(normalize("NFC", p.relative_to(root).as_posix()), p) for p in paths]


def _load(path: Path, rel: str, problems: list[Problem]) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        problems.append(Problem(rel, f"line {exc.lineno} col {exc.colno}", f"bad JSON: {exc.msg}"))
    except (UnicodeDecodeError, OSError) as exc:
        problems.append(Problem(rel, "", f"can't read: {exc}"))
    return _BAD


def _schema_problems(rel: str, exc: ValidationError) -> list[Problem]:
    out = []
    for err in exc.errors():
        where, prev = "", None
        for part in err["loc"]:
            if isinstance(part, int):
                where += f"[{part}]"
            elif not (isinstance(prev, int) and part in ("choice", "open")):  # union tag
                where += f".{part}" if where else str(part)
            prev = part
        out.append(Problem(rel, where, err["msg"].removeprefix("Value error, ")))
    return out


def question_problems(
    q: ChoiceQuestion | OpenQuestion,
    current: dict[str, Card],
    lang: str | None,
    merged_into: dict[str, str],
    card_note: dict[str, str],
) -> list[str]:
    """What is wrong with one question against its note's current cards. Messages starting
    with STALE mean only that a card changed since it was written. Shared by `validate`
    and the server's sync, so both apply the same rules."""
    msgs = []
    for cid in q.card_ids:
        if cid not in current:
            if cid in merged_into:
                msgs.append(f"card {cid} was merged into {merged_into[cid]}; regenerate")
            elif cid in card_note:
                msgs.append(f"card {cid} is in {card_note[cid]}, not in this note")
            else:
                msgs.append(f"card {cid} no longer exists")
        elif q.card_hashes[cid] != current[cid].content_hash:
            msgs.append(f"{STALE}card {cid} changed since this question was written; regenerate")
    if lang and q.language != lang:
        msgs.append(f"language is {q.language!r} but the note is {lang!r}")
    if (reads := prompt_language(q.prompt, q.language)) is not None:
        msgs.append(f"prompt reads as {reads!r} but language is {q.language!r}")
    return msgs


def validate_repo(root: Path) -> Report:
    """Every problem in `.recholl/`, and the cards that still need a question. Read-only."""
    root = Path(root).absolute()
    rep = Report()
    version = root / layout.VERSION_FILE
    if not version.is_file():
        rep.problems.append(Problem(layout.VERSION_FILE, "", "missing; run `recholl init`"))
    elif (v := version.read_text("utf-8", errors="replace").strip()) != str(FORMAT_VERSION):
        msg = f"unsupported format version {v!r}; this recholl reads {FORMAT_VERSION}"
        rep.problems.append(Problem(layout.VERSION_FILE, "", msg))

    cards = cards_for_dir(root)
    rep.card_count = len(cards)
    notes = _by_note(cards)
    langs = {note: note_language(c.text for c in cs) for note, cs in notes.items()}
    rep.languages = langs
    merged_into = {s: c.id for c in cards for s in c.sections[1:]}
    card_note = {c.id: c.note_path for c in cards}

    expected = _snapshots(cards)
    on_disk = dict(_files(root, layout.CARDS))
    for rel in sorted(expected.keys() - on_disk.keys()):
        rep.problems.append(Problem(rel, "", f"missing; {STALE_SNAPSHOT}"))
    for rel, path in on_disk.items():
        if not rel.endswith(".json"):
            rep.problems.append(
                Problem(rel, "", "not a .json file; only card snapshots belong here")
            )
            continue
        data = _load(path, rel, rep.problems)
        if data is not _BAD and (rel not in expected or data != json.loads(expected[rel])):
            rep.problems.append(Problem(rel, "", STALE_SNAPSHOT))

    seen: dict[str, str] = {}
    covered: set[str] = set()
    for rel, path in _files(root, layout.QUESTIONS):
        if not rel.endswith(".json"):
            rep.problems.append(Problem(rel, "", "not a .json file; only questions belong here"))
            continue
        data = _load(path, rel, rep.problems)
        if data is _BAD:
            continue
        try:
            qf = QuestionsFile.model_validate(data)
        except ValidationError as exc:
            rep.problems.extend(_schema_problems(rel, exc))
            continue
        rep.question_count += len(qf.questions)
        note = layout.note_path_for(layout.QUESTIONS, rel)
        if qf.note_path != note:
            msg = f"is {qf.note_path!r} but this file is for {note!r}"
            rep.problems.append(Problem(rel, "note_path", msg))
        if note not in notes and not (root / note).is_file():  # NFD names still give cards
            rep.problems.append(Problem(rel, "", f"note missing: {note}"))
            continue
        if is_excluded(root, note):
            msg = f"note is ignored by .recholl-ignore (or always excluded): {note}"
            rep.problems.append(Problem(rel, "", msg))
            continue
        current = {c.id: c for c in notes.get(note, [])}
        for i, q in enumerate(qf.questions):
            msgs = question_problems(q, current, langs.get(note), merged_into, card_note)
            qid = question_id(q)
            if qid in seen:
                msgs.append(f"duplicate of {seen[qid]} (same cards, type and prompt)")
            seen.setdefault(qid, f"{rel} questions[{i}]")
            snippet = " ".join(q.prompt.split())[:60]
            rep.problems += [Problem(rel, f"questions[{i}]", f"{m} [{snippet}]") for m in msgs]
            if not msgs:
                covered.update(q.card_ids)
    _check_issues(root, notes, rep)
    rep.todo = [c.id for c in cards if c.id not in covered and c.id not in rep.blocked]
    return rep


def _check_issues(root: Path, notes: dict[str, list[Card]], rep: Report) -> None:
    """`note-issues.json`: its problems, the notes it doesn't cover, and the blocked cards. A
    note that changed since its check isn't a problem, it is only due again."""
    paths = {normalize("NFC", p.relative_to(root).as_posix()): p for p in iter_notes(root)}
    texts = {note: read_note(paths[note]) or "" for note in notes}
    rep.to_check = {note: text_hash(text) for note, text in texts.items()}
    rel, path = layout.NOTE_ISSUES, root / layout.NOTE_ISSUES
    if not path.is_file() or (data := _load(path, rel, rep.problems)) is _BAD:
        return
    try:
        report = NoteIssuesFile.model_validate(data)
    except ValidationError as exc:
        rep.problems.extend(_schema_problems(rel, exc))
        return
    for n, note in enumerate(report.notes):
        if note.note_path not in texts:
            message = f"note is missing, ignored or has no cards: {note.note_path}"
            rep.problems.append(Problem(rel, f"notes[{n}]", message))
            continue
        text = texts[note.note_path]
        if note.content_hash == rep.to_check[note.note_path]:
            del rep.to_check[note.note_path]
            for i, message in issue_problems(note, text):
                rep.problems.append(Problem(rel, f"notes[{n}].issues[{i}]", message))
        quotes = [i.quote for i in note.issues if i.status == "open" and i.quote in text]
        cards = {c.id: c.text for c in notes[note.note_path]}
        rep.blocked += sorted(blocked_cards(quotes, cards))
    summary = root / layout.NOTE_ISSUES_MD
    if not summary.is_file() or summary.read_text("utf-8", errors="replace") != render(report):
        message = "doesn't match note-issues.json; run `recholl issues . --write`"
        rep.problems.append(Problem(layout.NOTE_ISSUES_MD, "", message))


def check_commit(root: Path, rev: str) -> list[Problem]:
    """Problems if commit `rev` changes anything outside `.recholl/`."""
    try:
        paths = git.changed_paths(Path(root), rev)
    except git.GitError as exc:
        return [Problem(rev, "", str(exc))]
    outside = [p for p in paths if not p.startswith(layout.ROOT + "/")]
    return [Problem(rev, p, "commit changes a path outside .recholl/") for p in outside]


def write_cards(root: Path) -> list[str]:
    """Bring `.recholl/cards/` in line with the notes; returns the paths written or removed."""
    root = Path(root).absolute()
    base = root.resolve() / layout.CARDS
    if (root / layout.CARDS).resolve() != base:
        raise ValueError(f"refusing to write through a symlink: {layout.CARDS}")
    expected = _snapshots(cards_for_dir(root))
    changed = []
    for rel, text in expected.items():
        path = root / rel
        if not path.resolve().is_relative_to(base):
            raise ValueError(f"refusing to write through a symlink: {rel}")
        if not path.is_file() or path.read_text(encoding="utf-8") != text:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
            changed.append(rel)
    for rel, path in _files(root, layout.CARDS):
        if rel.endswith(".json") and rel not in expected:
            if not path.resolve().is_relative_to(base):
                raise ValueError(f"refusing to delete through a symlink: {rel}")
            path.unlink()
            changed.append(rel)
    dirs = sorted((p for p in base.rglob("*") if p.is_dir() and not p.is_symlink()), reverse=True)
    for d in dirs:
        if not any(d.iterdir()):
            d.rmdir()
    return changed

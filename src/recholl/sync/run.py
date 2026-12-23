"""`recholl sync`: mirror the notes repo into the store and keep progress through changes.

1. clone or fast-forward pull (read-only key)
2. git renames since the last synced commit → move the note row (its id is the identity)
3. scan the checkout with the ignore rules: active, ignored, deleted
4. cards of each active note, carrying ReviewState to new card IDs (renames, merges, splits)
5. import `.recholl/questions/` of active notes with the `validate` rules; mark stale ones;
   retire ones no longer in their file or whose note is gone. The server's own questions are in
   no file: they follow their card's text instead

All store writes happen in one transaction. Nothing here writes to the notes checkout
except git's own clone/pull. Ignored notes are never read: their stored text is blanked.
"""

import hashlib
import json
import os
import re
import sys
import time
import unicodedata
from dataclasses import dataclass, field, replace
from pathlib import Path

from pydantic import ValidationError

from recholl.check.issues import follow_note, forget_notes, import_report, rename_issues
from recholl.format import layout
from recholl.format.lang import note_language
from recholl.format.models import (
    ChoiceQuestion,
    OpenQuestion,
    QuestionsFile,
    derive_id,
    question_id,
)
from recholl.format.validate import STALE, question_problems
from recholl.notes.cards import read_note, split_cards
from recholl.notes.ignore import is_excluded, iter_notes
from recholl.notes.model import Card
from recholl.notes.parse import parse_note
from recholl.store.protocol import CardRow, NoteRow, QuestionRow, ReviewState, Store
from recholl.store.sqlite import data_dir
from recholl.sync import git

LAST_COMMIT = "last_commit"


@dataclass(frozen=True)
class SyncConfig:
    notes_dir: Path
    repo_url: str | None = None
    ssh: git.Ssh = git.Ssh()

    @classmethod
    def from_env(cls) -> "SyncConfig":
        """NOTES_REPO_URL, NOTES_DEPLOY_KEY_PATH, NOTES_DIR (default $DATA_DIR/notes)."""
        key = os.environ.get("NOTES_DEPLOY_KEY_PATH") or None
        notes = os.environ.get("NOTES_DIR") or data_dir() / "notes"
        return cls(
            notes_dir=Path(notes).absolute(),
            repo_url=os.environ.get("NOTES_REPO_URL") or None,
            ssh=git.Ssh(Path(key) if key else None, data_dir() / "known_hosts"),
        )


@dataclass
class SyncReport:
    commit: str = ""
    active: int = 0
    ignored: int = 0
    deleted: int = 0
    renamed: int = 0
    cards: int = 0
    questions: int = 0  # imported this sync (fresh + stale)
    stale: int = 0
    issues: int = 0  # note errors open after this sync
    seconds: float = 0.0
    problems: list[str] = field(default_factory=list)  # questions that were not imported

    def summary(self) -> str:
        return (
            f"commit={self.commit[:12]} notes: active={self.active} ignored={self.ignored} "
            f"deleted={self.deleted} renamed={self.renamed} cards={self.cards} "
            f"questions={self.questions} stale={self.stale} issues={self.issues} "
            f"problems={len(self.problems)} time={self.seconds:.2f}s"
        )


def fetch(cfg: SyncConfig) -> None:
    """Clone on first run, otherwise pull (fast-forward only)."""
    if not cfg.repo_url:
        raise git.GitError("NOTES_REPO_URL is not set")
    key = cfg.ssh.key
    if re.match(r"(?i)https?://[^/]*@", cfg.repo_url):  # never shown: it is a secret
        raise git.GitError("NOTES_REPO_URL can't hold a password or token; use the deploy key")
    ssh = _is_ssh(cfg.repo_url)  # https needs no key (compose always sets a key path)
    if ssh and key is not None and (not key.is_file() or key.stat().st_size == 0):
        raise git.GitError("the deploy key file (NOTES_DEPLOY_KEY_PATH) is missing or empty")
    if ssh and key is None:
        # Never fall back to the user's own ssh keys, which can usually push.
        raise git.GitError("NOTES_DEPLOY_KEY_PATH is not set; sync uses only the read-only key")
    if (cfg.notes_dir / ".git").exists():
        git.pull(cfg.notes_dir, cfg.ssh)
    else:
        cfg.notes_dir.parent.mkdir(parents=True, exist_ok=True)
        if cfg.ssh.known_hosts:
            cfg.ssh.known_hosts.parent.mkdir(parents=True, exist_ok=True)
        git.clone(cfg.repo_url, cfg.notes_dir, cfg.ssh)


def sync(store: Store, root: Path, check_errors: bool = False) -> SyncReport:
    """Bring the store in line with the checkout at `root` (a git repo's top folder).
    `check_errors` (CHECK_NOTE_ERRORS) also imports the note-error report."""
    start = time.perf_counter()
    root = Path(root).absolute()
    rep = SyncReport(commit=git.head(root))
    old = store.sync_value(LAST_COMMIT)
    moves = {}
    if old and old != rep.commit:
        if git.has_commit(root, old):
            moves = git.renames(root, old, rep.commit)
        else:  # history rewritten and re-cloned: renames since then can't be known
            print(
                f"warning: last synced commit {old[:12]} is gone; renames not followed",
                file=sys.stderr,
            )
    blobs = git.tracked_blobs(root)
    on_disk = {_nfc(p.relative_to(root).as_posix()): p for p in iter_notes(root)}
    ignored = {p for p in blobs if p.endswith(".md") and p not in on_disk}

    with store.transaction():
        before = _snapshot(store)
        moved_from = _apply_renames(store, moves, rep)
        notes = _mark_notes(store, root, on_disk, ignored, blobs, rep)
        all_cards: dict[int, list[Card]] = {}
        for note in notes:
            if note.status == "active":
                path = on_disk[note.path]
                all_cards[note.id] = _sync_cards(store, note, path, moved_from, before)
        _sync_questions(store, root, notes, all_cards, rep)
        _sync_issues(store, root, on_disk, ignored, rep, check_errors)
        store.set_sync_value(LAST_COMMIT, rep.commit)
    rep.cards = sum(map(len, all_cards.values()))
    rep.seconds = time.perf_counter() - start
    return rep


def _apply_renames(store: Store, moves: dict[str, str], rep: SyncReport) -> dict[int, str]:
    """Move live note rows to their new paths. Two passes, so swaps (a↔b) work."""
    rows = [(n, new) for old, new in moves.items() if (n := _live(store, old))]
    rename_issues(store, {n.path: new for n, new in rows})
    for n, _ in rows:  # free the old paths first: live paths are unique
        store.save_note(replace(n, path=f"\0moving\0{n.id}"))
    for n, new in rows:
        if (other := _live(store, new)) is not None:  # a live note already there: retire it
            _retire(store, other)
        store.save_note(replace(n, path=new))
    rep.renamed = len(rows)
    return {n.id: n.path for n, _ in rows}


def _live(store: Store, path: str) -> NoteRow | None:
    note = store.note_by_path(path)
    return note if note and note.status != "deleted" else None


def _mark_notes(
    store: Store,
    root: Path,
    on_disk: dict[str, Path],
    ignored: set[str],
    blobs: dict[str, str],
    rep: SyncReport,
) -> list[NoteRow]:
    """Set each note's status. A never-seen ignored note gets no row (not even its path)."""
    out = []
    for path in sorted(on_disk):
        note = store.note_by_path(path) or NoteRow(None, path, "active")
        out.append(store.save_note(replace(note, status="active", git_blob_hash=blobs.get(path))))
    for path in sorted(ignored):
        note = _live(store, path)
        if note and note.status != "ignored":
            _blank(store, note)
            out.append(store.save_note(replace(note, status="ignored", title=None, course=None)))
    seen = set(on_disk) | ignored
    for note in store.notes():
        if note.status != "deleted" and note.path not in seen:
            _retire(store, note)
    for note in store.notes():  # e.g. deleted earlier and its path ignored now: wipe it too
        if note.status != "active" and is_excluded(root, note.path):
            if note.title is not None or note.course is not None or _has_text(store, note):
                _blank(store, note)
                store.save_note(replace(note, title=None, course=None))
    live = {n.path for n in store.notes() if n.status != "deleted"}
    for note in store.notes():
        if note.status != "deleted":
            setattr(rep, note.status, getattr(rep, note.status) + 1)
    rep.deleted = len({n.path for n in store.notes() if n.status == "deleted"} - live)
    return out


def _retire(store: Store, note: NoteRow) -> None:
    """Deleted: its cards go away, their ReviewState stays (a restore brings it back)."""
    for card in store.cards(note.id):
        store.save_card(replace(card, status="gone"))
    for q in store.questions(note.id):  # imported again if the note comes back
        if q.status != "retired":
            store.save_question(replace(q, status="retired"))
    store.save_note(replace(note, status="deleted"))


def _has_text(store: Store, note: NoteRow) -> bool:
    return any(c.text for c in store.cards(note.id)) or any(
        q.prompt for q in store.questions(note.id)
    )


def _blank(store: Store, note: NoteRow) -> None:
    """An ignored note's text must not stay in the store: keep only IDs and progress."""
    for card in store.cards(note.id):
        store.save_card(replace(card, text="", heading=(), status="gone"))
    blank = dict(prompt="", options=None, correct="", explanation="", rubric=None)
    for q in store.questions(note.id):
        store.save_question(replace(q, **blank, status="retired"))


Snapshot = dict[int, list[tuple[CardRow, ReviewState | None]]]


def _snapshot(store: Store) -> Snapshot:
    """Each note's active cards and their progress before this sync writes anything. Card
    IDs come from the path, so after renames another note may reuse an ID: the carry reads
    from here, never from rows this sync has already rewritten."""
    return {
        note.id: [
            (c, store.review_state(c.id)) for c in store.cards(note.id) if c.status == "active"
        ]
        for note in store.notes()
    }


def _sync_cards(
    store: Store, note: NoteRow, path: Path, moved_from: dict[int, str], before: Snapshot
) -> list[Card]:
    text = read_note(path)  # None: not UTF-8 or unreadable (read_note warns)
    parsed = parse_note(text) if text is not None else None
    cards = split_cards(parsed, note.path) if parsed else []
    # Under the old path the same text gives the old section IDs, in the same order.
    old_path = moved_from.get(note.id)
    twins = split_cards(parsed, old_path) if parsed and old_path else cards
    for card, twin in zip(cards, twins, strict=True):
        _carry_progress(store, card.id, twin.sections, before.get(note.id, []), bool(old_path))
    for i, c in enumerate(cards):
        row = CardRow(c.id, note.id, c.heading, c.text, c.content_hash, c.words, c.sections, i)
        store.save_card(row)
    new_ids = {c.id for c in cards}
    for row in store.cards(note.id):  # read again: rows another note took are not ours
        if row.id not in new_ids and row.status != "gone":
            store.save_card(replace(row, status="gone"))
    if text is not None:
        digest = hashlib.sha256(text.encode()).hexdigest()
        meta = dict(content_hash=digest, title=parsed.title, course=parsed.course)
        store.save_note(replace(note, **meta))
    return cards


def _carry_progress(
    store: Store,
    card_id: str,
    sections: tuple[str, ...],
    previous: list[tuple[CardRow, ReviewState | None]],
    renamed: bool,
) -> None:
    """Progress comes from this note's cards as they were before the sync: the first of the
    card's sections (in order) that was in an old card with history gives a copy. So a
    merge keeps the first section's progress and a split gives each part a copy (owner,
    2026-12-06), and a renamed note brings its own progress over anything stored at its new
    IDs. With no such card, a card keeps what is stored under its ID (a restored note gets
    its history back), unless the note was renamed: then that state is someone else's."""
    for section in sections:
        for old, state in previous:
            if section in old.sections and state is not None:
                if store.review_state(card_id) != replace(state, card_id=card_id):
                    store.save_review_state(replace(state, card_id=card_id))
                return
    if renamed and store.review_state(card_id) is not None:
        store.save_review_state(ReviewState(card_id))  # start new, not with a stranger's


def _sync_questions(
    store: Store,
    root: Path,
    notes: list[NoteRow],
    all_cards: dict[int, list[Card]],
    rep: SyncReport,
) -> None:
    every = [c for cs in all_cards.values() for c in cs]
    merged_into = {s: c.id for c in every for s in c.sections[1:]}
    card_note = {c.id: c.note_path for c in every}
    server_rows = {i: [q for q in store.questions(i) if q.origin == "server"] for i in all_cards}
    own = {q.id for rows in server_rows.values() for q in rows}
    for note in notes:
        if note.status != "active":
            continue
        cards = {c.id: c for c in all_cards[note.id]}
        lang = note_language(c.text for c in cards.values()) if cards else None
        rel = layout.data_path(layout.QUESTIONS, note.path)
        kept: set[str] = set()
        for i, q in enumerate(_read_questions(root, rel, note.path, rep)):
            msgs = question_problems(q, cards, lang, merged_into, card_note)
            qid = question_id(q)
            if qid in kept:
                msgs.append("duplicate (same cards, type and prompt)")
            if bad := [m for m in msgs if not m.startswith(STALE)]:
                rep.problems += [f"{rel}: questions[{i}]: {m}" for m in bad]
                continue
            kept.add(qid)
            status = "stale" if msgs else "active"
            rep.questions += 1
            rep.stale += status == "stale"
            if status == "active" or qid not in own:  # else the server wrote it again since
                store.save_question(question_row(qid, note.id, q, status))
        for old in store.questions(note.id):
            if old.origin == "repo" and old.id not in kept and old.status != "retired":
                store.save_question(replace(old, status="retired"))
    _follow_cards(store, all_cards, server_rows)


def _follow_cards(
    store: Store, all_cards: dict[int, list[Card]], server_rows: dict[int, list[QuestionRow]]
) -> None:
    """The server's questions. One is in use while its card has the text it was written for, also
    under a new ID (a renamed note or parent heading) or when an old text comes back, so nothing
    is paid for twice. A card with a fresh question in the repo uses only those.
    `server_rows`: from before this sync wrote any question. After a swap of two notes one may
    move to an ID that the other still has, so all are worked out before any is saved."""
    result: dict[str, QuestionRow] = {}
    agents = {
        q.id: q
        for note_id in all_cards
        for q in store.questions(note_id)
        if q.origin == "repo" and q.status == "active"
    }
    from_repo = {c for q in agents.values() for c in q.card_ids}
    for note_id, cards in all_cards.items():
        by_id = {c.id: c for c in cards}
        rows = [q for q in server_rows[note_id] if q.prompt]  # blanked: the note was ignored
        homes = _new_homes(store, note_id, cards, rows)
        for q in rows:
            (card_id,) = q.card_ids
            card = by_id.get(card_id)
            if card is None or card.content_hash != _written_for(q):
                result.setdefault(q.id, replace(q, status="stale" if card else "retired"))
                if (card := homes.get((card_id, _written_for(q)))) is None:
                    continue
                q = _moved(q, card)
            result[q.id] = replace(q, status="retired" if card.id in from_repo else "active")
    for q in result.values():
        if q.id not in agents:  # else the agent wrote the same question
            store.save_question(q)


def _written_for(q: QuestionRow) -> str:
    """The hash of the text a server question (always one card) was written for."""
    return json.loads(q.card_hashes)[q.card_ids[0]]


def _new_homes(
    store: Store, note_id: int, cards: list[Card], rows: list[QuestionRow]
) -> dict[tuple[str, str], Card]:
    """(old card ID, hash) → the card that has this text now. Cards with equal texts are matched
    in their order in the note, so each keeps its own questions."""
    twins: dict[str, list[Card]] = {}
    for card in cards:
        twins.setdefault(card.content_hash, []).append(card)
    at_home = {(c.id, c.content_hash) for c in cards}
    written = {(q.card_ids[0], _written_for(q)) for q in rows}
    place = {c.id: c.position for c in store.cards(note_id)}
    homes = {}
    for text in {h for _, h in written - at_home if h in twins}:
        free = [c for c in twins[text] if (c.id, text) not in written] or twins[text]
        old = [card_id for card_id, h in written - at_home if h == text]
        order = sorted({place.get(card_id, 0) for card_id in old})
        for card_id in old:
            rank = order.index(place.get(card_id, 0))
            homes[card_id, text] = free[min(rank, len(free) - 1)]
    return homes


def _moved(q: QuestionRow, card: Card) -> QuestionRow:
    """The same question for a card with a new ID. Its own ID is derived from the card's."""
    hashes = json.dumps({card.id: card.content_hash})
    return replace(
        q, id=derive_id([card.id], q.type, q.prompt), card_ids=(card.id,), card_hashes=hashes
    )


def _sync_issues(
    store: Store,
    root: Path,
    on_disk: dict[str, Path],
    ignored: set[str],
    rep: SyncReport,
    check_errors: bool,
) -> None:
    """With the switch off nothing is imported or reopened, but issues found earlier still
    close when their line changes; otherwise they would block their cards for good."""
    forget_notes(store, lambda path: path in ignored or is_excluded(root, path))

    def text(path: str) -> str | None:
        return read_note(on_disk[path]) if path in on_disk else None

    if check_errors:  # first: a finding on an edited line keeps its issue open
        _, problems = import_report(store, root, text, rep.commit)
        rep.problems += problems
    for path in {i.note_path for i in store.note_issues()}:
        if (body := text(path)) is not None:
            follow_note(store, path, body, rep.commit, reopen=check_errors)
    active = [i for i in store.note_issues() if i.note_path in on_disk]
    rep.issues = sum(i.status == "open" for i in active)


def _read_questions(
    root: Path, rel: str, note_path: str, rep: SyncReport
) -> list[ChoiceQuestion | OpenQuestion]:
    path = root / rel
    if not path.is_file():
        return []
    if not path.resolve().is_relative_to(root.resolve()):
        rep.problems.append(f"{rel}: symlink out of the notes repo; not read")
        return []
    try:
        qf = QuestionsFile.model_validate(json.loads(path.read_text(encoding="utf-8")))
    except (ValueError, OSError, ValidationError) as exc:  # JSONDecodeError is a ValueError
        rep.problems.append(f"{rel}: can't import: {str(exc).splitlines()[0]}")
        return []
    if qf.note_path != note_path:  # as in `validate`: reported, the file's place decides
        rep.problems.append(
            f"{rel}: note_path is {qf.note_path!r} but this file is for {note_path!r}"
        )
    return list(qf.questions)


def question_row(
    qid: str, note_id: int, q: ChoiceQuestion | OpenQuestion, status: str, origin: str = "repo"
) -> QuestionRow:
    options = json.dumps(q.options, ensure_ascii=False) if q.type == "choice" else None
    rubric = (
        json.dumps([r.model_dump() for r in q.rubric], ensure_ascii=False)
        if q.type == "open"
        else None
    )
    return QuestionRow(
        qid,
        note_id,
        tuple(q.card_ids),
        q.type,
        q.prompt,
        options,
        q.correct,
        q.explanation,
        rubric,
        q.language,
        q.generated_by,
        q.source_commit,
        json.dumps(q.card_hashes, sort_keys=True),
        status,
        origin,
    )


def _is_ssh(url: str) -> bool:
    """Any URL but http(s) and file, or scp-like `user@host:path` (not a local path)."""
    if "://" in url:  # also git+ssh:// and the like
        return url.split("://", 1)[0].lower() not in ("https", "http", "file")
    return ":" in url.split("/", 1)[0]


def _nfc(path: str) -> str:
    return unicodedata.normalize("NFC", path)

"""`recholl sync`: mirror the notes repo into the store and keep progress through changes.

1. clone or fast-forward pull (read-only key)
2. git renames since the last synced commit → move the note row (its id is the identity)
3. scan the checkout with the ignore rules: active, ignored, deleted
4. cards of each active note, carrying ReviewState to new card IDs (renames, merges, splits)
(M4a-3 adds the import of `.recholl/questions/` and stale questions.)

All store writes happen in one transaction. Nothing here writes to the notes checkout
except git's own clone/pull. Ignored notes are never read: their stored text is blanked.
"""

import hashlib
import os
import sys
import time
import unicodedata
from dataclasses import dataclass, replace
from pathlib import Path

from recholl.notes.cards import read_note, split_cards
from recholl.notes.ignore import iter_notes
from recholl.notes.model import Card
from recholl.notes.parse import parse_note
from recholl.store.protocol import CardRow, NoteRow, ReviewState, Store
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
    seconds: float = 0.0

    def summary(self) -> str:
        return (
            f"commit={self.commit[:12]} notes: active={self.active} ignored={self.ignored} "
            f"deleted={self.deleted} renamed={self.renamed} cards={self.cards} "
            f"time={self.seconds:.2f}s"
        )


def fetch(cfg: SyncConfig) -> None:
    """Clone on first run, otherwise pull (fast-forward only)."""
    if not cfg.repo_url:
        raise git.GitError("NOTES_REPO_URL is not set")
    key = cfg.ssh.key
    if key is not None and (not key.is_file() or key.stat().st_size == 0):
        raise git.GitError("the deploy key file (NOTES_DEPLOY_KEY_PATH) is missing or empty")
    if key is None and _is_ssh(cfg.repo_url):
        # Never fall back to the user's own ssh keys, which can usually push.
        raise git.GitError("NOTES_DEPLOY_KEY_PATH is not set; sync uses only the read-only key")
    if (cfg.notes_dir / ".git").exists():
        git.pull(cfg.notes_dir, cfg.ssh)
    else:
        cfg.notes_dir.parent.mkdir(parents=True, exist_ok=True)
        if cfg.ssh.known_hosts:
            cfg.ssh.known_hosts.parent.mkdir(parents=True, exist_ok=True)
        git.clone(cfg.repo_url, cfg.notes_dir, cfg.ssh)


def sync(store: Store, root: Path) -> SyncReport:
    """Bring the store in line with the checkout at `root` (a git repo's top folder)."""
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
        notes = _mark_notes(store, on_disk, ignored, blobs, rep)
        all_cards: dict[int, list[Card]] = {}
        for note in notes:
            if note.status == "active":
                path = on_disk[note.path]
                all_cards[note.id] = _sync_cards(store, note, path, moved_from, before)
        store.set_sync_value(LAST_COMMIT, rep.commit)
    rep.cards = sum(map(len, all_cards.values()))
    rep.seconds = time.perf_counter() - start
    return rep


def _apply_renames(store: Store, moves: dict[str, str], rep: SyncReport) -> dict[int, str]:
    """Move live note rows to their new paths. Two passes, so swaps (a↔b) work."""
    rows = [(n, new) for old, new in moves.items() if (n := _live(store, old))]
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
    store.save_note(replace(note, status="deleted"))


def _blank(store: Store, note: NoteRow) -> None:
    """An ignored note's text must not stay in the store: keep only IDs and progress.
    (M4a-3 blanks its imported questions the same way.)"""
    for card in store.cards(note.id):
        store.save_card(replace(card, text="", heading=(), status="gone"))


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


def _is_ssh(url: str) -> bool:
    """`ssh://…` or scp-like `user@host:path` (not a local path or https)."""
    if url.startswith("ssh://"):
        return True
    head = url.split("/", 1)[0]
    return "://" not in url and ":" in head


def _nfc(path: str) -> str:
    return unicodedata.normalize("NFC", path)

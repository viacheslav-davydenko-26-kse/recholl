import sqlite3
import threading
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from recholl.ai.usage import Notice, UsageRow
from recholl.store.protocol import CardRow, NoteRow, ReviewState, Store
from recholl.store.sqlite import DB_FILE, SqliteStore, migrations

TABLES = {
    "note", "card", "review_state", "question", "quiz", "daily_session", "answer",
    "settings", "note_issue", "ai_usage", "notice", "web_token", "sync_state",
}  # fmt: skip


def row(day: str, cost: str) -> UsageRow:
    return UsageRow(date.fromisoformat(day), "grade", "claude-haiku-5-5", 10, 5, Decimal(cost))


def test_schema_has_every_design_table_and_migrating_twice_is_a_no_op(tmp_path: Path) -> None:
    path = tmp_path / DB_FILE
    store = SqliteStore(path)
    assert store.version == len(migrations()) == 1
    store.close()
    store = SqliteStore(path)  # reopening runs migrate() again
    names = {r[0] for r in store._rows("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert names == TABLES and store.version == 1


def test_spending_and_the_monthly_notice_survive_a_restart(tmp_path: Path) -> None:
    path = tmp_path / DB_FILE
    store = SqliteStore(path)
    store.add(row("2026-12-01", "0.000085"))
    store.add(row("2026-12-31", "0.1"))
    store.add(row("2027-01-01", "1"))
    assert store.add_notice(Notice("budget_exceeded", "2026-12", "limit"))
    store.close()

    store = SqliteStore(path)
    assert store.spent("2026-12") == Decimal("0.100085")  # exact: Decimal, not float
    assert store.spent("2027-01") == Decimal(1) and store.spent("2027-02") == 0
    assert not store.add_notice(Notice("budget_exceeded", "2026-12", "again"))
    assert store.add_notice(Notice("budget_exceeded", "2027-01", "next month"))
    assert [n.month for n in store.notices()] == ["2026-12", "2027-01"]


def test_notes_cards_and_progress_round_trip(tmp_path: Path) -> None:
    store: Store = SqliteStore(tmp_path / DB_FILE)
    note = store.save_note(NoteRow(None, "a/b.md", "active", title="B"))
    assert note.id is not None
    store.save_note(NoteRow(note.id, "c/b.md", "active", title="B"))  # rename keeps the id
    assert store.note_by_path("a/b.md") is None
    assert store.note_by_path("c/b.md") == NoteRow(note.id, "c/b.md", "active", title="B")
    card = CardRow("c_" + "0" * 16, note.id, ("H", "Ї"), "текст", "f" * 64, 1, ("c_" + "0" * 16,))
    store.save_card(card)
    assert store.cards(note.id) == [card]
    state = ReviewState(card.id, due="2026-12-10T00:00:00+00:00", stability=3.5, reps=2)
    store.save_review_state(state)
    assert store.review_state(card.id) == state and store.review_state("c_x") is None
    store.set_sync_value("last_commit", "abc")
    assert store.sync_value("last_commit") == "abc" and store.sync_value("nope") is None


def test_a_failed_transaction_changes_nothing(tmp_path: Path) -> None:
    store = SqliteStore(tmp_path / DB_FILE)
    with pytest.raises(sqlite3.IntegrityError), store.transaction():
        store.save_note(NoteRow(None, "a.md", "active"))
        with store.transaction():  # nested: part of the outer one
            store.set_sync_value("last_commit", "abc")
        store.save_note(NoteRow(None, "a.md", "active"))  # duplicate path
    assert store.notes() == [] and store.sync_value("last_commit") is None


def test_foreign_keys_are_enforced(tmp_path: Path) -> None:
    store = SqliteStore(tmp_path / DB_FILE)
    with pytest.raises(sqlite3.IntegrityError):
        store.save_card(CardRow("c_1", 999, (), "", "", 0, ("c_1",)))


def test_threads_can_share_the_store(tmp_path: Path) -> None:
    store = SqliteStore(tmp_path / DB_FILE)
    workers = [
        threading.Thread(target=lambda: [store.add(row("2026-12-06", "0.01")) for _ in range(50)])
        for _ in range(4)
    ]
    for w in workers:
        w.start()
    for w in workers:
        w.join()
    assert store.spent("2026-12") == Decimal("2.00")


def test_open_default_uses_data_dir(_data_dir: Path) -> None:
    SqliteStore.open_default().close()
    assert (_data_dir / DB_FILE).is_file()

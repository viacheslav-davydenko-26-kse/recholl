"""`recholl import`: put an archive's content and progress into this server's database."""

import io
import json
import sqlite3
import zipfile
import zlib
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

from recholl import daily
from recholl.api.agent import TOKEN as AGENT_TOKEN
from recholl.export.archive import (
    ARCHIVE_FORMAT,
    PROGRESS,
    TABLES,
    build_archive,
    without_tokens,
    write_private,
)
from recholl.store.protocol import Store, Tables
from recholl.store.sqlite import SqliteStore, migrations

MAX_BYTES = 100_000_000  # of progress.json, unpacked: the server has 512 MB
# What the code parses out of the rows. SQLite itself would take any text.
LISTS = ("heading", "sections", "card_ids", "options", "rubric", "question_ids", "shown_card_ids")
TIMES = ("due", "last_review", "read_at", "sent_at", "answered_at", "created_at", "notified_at")
NUMBERS = ("stability", "difficulty", "score", "reps", "lapses", "words", "position", "line")


class ArchiveError(Exception):
    """The archive can't be imported. Nothing was changed."""


@dataclass(frozen=True)
class Restored:
    counts: dict[str, int]
    backup: Path | None  # what was here before, as an archive


def has_progress(store: Store) -> bool:
    """Something the owner did here, which an import would replace."""
    reviewed = any(r["last_review"] for r in store.dump(("review_state",))["review_state"])
    return reviewed or bool(store.answers())


def restore(store: Store, data: bytes, now: datetime, backup_dir: Path, replace: bool) -> Restored:
    """All or nothing. This server's tokens stay as they are, and so does its AI spending: a
    restore must not give the month's budget back."""
    tables = read_archive(data)
    backup = None
    with store.transaction():
        if has_progress(store):
            if not replace:
                raise ArchiveError(
                    "this server already has progress. To replace it with the archive, add "
                    "--replace (a copy of what is here is saved first)"
                )
        if any(without_tokens(store.dump(TABLES)).values()):  # settings or a started quiz count
            backup = _save_backup(store, now, backup_dir)
        token = store.sync_value(AGENT_TOKEN)
        here = store.dump(("ai_usage",))["ai_usage"]
        tables["ai_usage"] = _all_spending(tables["ai_usage"], here)
        store.load({name: tables[name] for name in TABLES})
        if token is not None:
            store.set_sync_value(AGENT_TOKEN, token)
    return Restored({name: len(rows) for name, rows in tables.items()}, backup)


def _save_backup(store: Store, now: datetime, folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"before-import-{now:%Y-%m-%d-%H%M%S-%f}.zip"
    write_private(path, build_archive(store, now, content=False))
    return path


def _all_spending(archived: list[dict], here: list[dict]) -> list[dict]:
    """The archive's calls plus those only this server has. A call in both counts once."""

    def call(row: dict) -> tuple:
        return tuple(v for k, v in row.items() if k != "id")

    missing = Counter(map(call, here)) - Counter(map(call, archived))
    extra = []
    for row in here:
        if missing[call(row)] > 0:
            missing[call(row)] -= 1
            extra.append(row | {"id": None})  # a new id: the archive may use this one
    return archived + extra


def read_archive(data: bytes) -> Tables:
    """The archive's rows, brought to this version's tables by the usual migrations."""
    progress = _progress(data)
    if progress.get("format") != ARCHIVE_FORMAT:
        raise ArchiveError("unknown archive format: update Recholl on this server first")
    version, tables = progress.get("database_version"), progress.get("tables")
    if type(version) is not int or version < 1 or not isinstance(tables, dict):
        raise ArchiveError(f"{PROGRESS} is damaged")
    if version > len(migrations()):
        raise ArchiveError("the archive is from a newer Recholl: update this server first")
    old = SqliteStore(":memory:", up_to=version)
    try:
        expected = [name for name in TABLES if old.has_table(name)]
        if tables.keys() != set(expected):  # else a missing one would look like "no answers"
            raise ArchiveError(f"{PROGRESS} is damaged: tables are missing or unknown")
        old.load({name: tables[name] for name in expected})
        old.migrate()
        out = without_tokens(old.dump(TABLES))
        _check_values(out)
        build_archive(old, datetime.now(UTC))
        daily.stats(old, datetime.now(UTC))
        daily.read_settings(old)
        return out
    except (sqlite3.Error, ArithmeticError, *_BAD_VALUE) as exc:
        raise ArchiveError(f"{PROGRESS} is damaged: {exc}") from None
    finally:
        old.close()


_BAD_VALUE = (ValueError, TypeError, AttributeError, LookupError)


def _check_values(tables: Tables) -> None:
    """Anything the server couldn't read later stops the import now."""
    for name, rows in tables.items():
        for row in rows:
            for column, value in row.items():
                if value is not None and not _readable(column, value):
                    raise ValueError(f"{name}.{column}")


def _readable(column: str, value: object) -> bool:
    if column in LISTS:
        return isinstance(json.loads(value), list)
    if column == "card_hashes":
        return isinstance(json.loads(value), dict)
    if column in TIMES:
        return datetime.fromisoformat(value).tzinfo is not None
    if column == "date":
        return date.fromisoformat(value).isoformat() == value
    if column in NUMBERS:
        return isinstance(value, int | float)
    if column == "cost":  # below 0 or NaN would open the monthly limit
        return Decimal(value).is_finite() and Decimal(value) >= 0
    return True


def _progress(data: bytes) -> dict:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            with archive.open(PROGRESS) as file:  # the size in the header may be wrong
                text = file.read(MAX_BYTES + 1)
        if len(text) > MAX_BYTES:
            raise ArchiveError(f"{PROGRESS} is too big")
        progress = json.loads(text)
    except KeyError:
        raise ArchiveError(f"not a Recholl archive: no {PROGRESS} in it") from None
    except (zipfile.BadZipFile, zlib.error, ValueError, RuntimeError, EOFError, OSError) as exc:
        raise ArchiveError(f"not a Recholl archive: {exc}") from None
    if not isinstance(progress, dict):
        raise ArchiveError(f"{PROGRESS} is damaged")
    return progress

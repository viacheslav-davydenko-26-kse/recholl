"""`recholl import`: put an archive's content and progress into this server's database."""

import io
import json
import sqlite3
import zipfile
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from recholl.api.agent import TOKEN as AGENT_TOKEN
from recholl.export.archive import (
    ARCHIVE_FORMAT,
    PROGRESS,
    TABLES,
    build_archive,
    without_tokens,
)
from recholl.store.protocol import Store, Tables
from recholl.store.sqlite import SqliteStore, migrations

MAX_BYTES = 100_000_000  # of progress.json, unpacked: the server has 512 MB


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
    path.write_bytes(build_archive(store, now))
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
        old.load({name: tables[name] for name in TABLES if name in tables})
        old.migrate()
        return without_tokens(old.dump(TABLES))
    except (sqlite3.Error, ValueError, TypeError, AttributeError, OverflowError) as exc:
        raise ArchiveError(f"{PROGRESS} is damaged: {exc}") from None
    finally:
        old.close()


def _progress(data: bytes) -> dict:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            if archive.getinfo(PROGRESS).file_size > MAX_BYTES:
                raise ArchiveError(f"{PROGRESS} is too big")
            progress = json.loads(archive.read(PROGRESS))
    except KeyError:
        raise ArchiveError(f"not a Recholl archive: no {PROGRESS} in it") from None
    except (zipfile.BadZipFile, ValueError, RuntimeError, RecursionError, EOFError) as exc:
        raise ArchiveError(f"not a Recholl archive: {exc}") from None
    if not isinstance(progress, dict):
        raise ArchiveError(f"{PROGRESS} is damaged")
    return progress

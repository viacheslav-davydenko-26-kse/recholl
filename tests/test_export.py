"""M9a: export, import and `/export`."""

import io
import json
import shutil
import sqlite3
import zipfile
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from aiogram.methods import SendDocument, SendMessage
from test_bot import OWNER, STRANGER, Chatting, FakeSession
from test_quiz_grading import to_submit
from test_srs import DAY1, MORNING, live_day, seed_store
from test_sync import FIXTURES, NOTE, QUESTIONS, Vault

from recholl import daily
from recholl.ai.usage import Notice, UsageRow
from recholl.api.agent import TOKEN as AGENT_TOKEN
from recholl.api.agent import issue
from recholl.api.schemas import SettingsPatch
from recholl.cli import main
from recholl.export.archive import LEFT_OUT, PROGRESS, TABLES, build_archive, file_name
from recholl.export.restore import ArchiveError, read_archive, restore
from recholl.format import layout
from recholl.format.validate import validate_repo
from recholl.lock import data_lock
from recholl.serve import main as serve_main
from recholl.srs.day import build_day
from recholl.store.protocol import (
    NoteCheckRow,
    NoteIssueRow,
    NoteRow,
    WebTokenRow,
)
from recholl.store.sqlite import DB_FILE, SqliteStore, migrations

LATER = MORNING + timedelta(days=3)


def used_store(path: Path) -> SqliteStore:
    """A server after some days of use, with at least one row in every table."""
    store = seed_store(path)
    live_day(store, DAY1)
    chat = Chatting(store)
    _, data = to_submit(chat)
    chat.tap(data)
    daily.mark_session_read(store, daily.today(store, MORNING), MORNING)
    daily.mark_sent(store, daily.today(store, MORNING), MORNING)
    daily.update_settings(store, SettingsPatch(notify_time="08:00", language="uk"), MORNING)
    store.save_note(NoteRow(None, "старе.md", "deleted", title="Ї"))
    store.save_note_issue(NoteIssueRow(None, "n0.md", 1, "2+2=5", "fact", "4", "dismissed"))
    store.save_note_check(NoteCheckRow("n0.md", "h" * 64, "0" * 40))
    store.add(UsageRow(DAY1, "grade", "m", 10, 5, Decimal("0.000085")))
    store.add_notice(Notice("budget_exceeded", "2026-12", "limit"))
    store.save_web_token(WebTokenRow("webhash", "2026-12-01", "2027-01-01"))
    store.set_sync_value("last_commit", "0" * 40)
    issue(store)
    return store


@pytest.fixture
def store(tmp_path: Path) -> SqliteStore:
    return used_store(tmp_path / "old.sqlite3")


@pytest.fixture
def fresh(tmp_path: Path) -> SqliteStore:
    return SqliteStore(tmp_path / "new.sqlite3")


def progress(data: bytes) -> dict:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return json.loads(archive.read(PROGRESS))


def changed(data: bytes, **changes: object) -> bytes:
    """The archive with other values in progress.json."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        archive.writestr(PROGRESS, json.dumps(progress(data) | changes))
    return out.getvalue()


def test_accept1_a_fresh_server_gets_identical_stats_due_dates_and_content(
    store: SqliteStore, fresh: SqliteStore, tmp_path: Path
) -> None:
    data = build_archive(store, LATER)
    rows = progress(data)["tables"]
    assert all(rows[name] for name in TABLES), "the test must cover every table"
    done = restore(fresh, data, LATER, tmp_path / "exports", replace=False)

    assert build_archive(fresh, LATER) == data  # content, progress and order
    assert done.backup is None and done.counts["answer"] == len(store.answers()) > 0
    assert daily.stats(fresh, LATER) == daily.stats(store, LATER)
    due = [s["due"] for s in rows["review_state"]]
    assert any(due) and due == [s["due"] for s in fresh.dump(TABLES)["review_state"]]
    day = date(2027, 1, 5)
    assert build_day(fresh, day) == build_day(store, day)
    assert fresh.spent("2026-12") == store.spent("2026-12") > 0


def test_every_table_is_exported_or_left_out_on_purpose(fresh: SqliteStore) -> None:
    names = {r[0] for r in fresh._rows("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert names == {*TABLES, *LEFT_OUT}


def test_tokens_stay_on_their_own_server(
    store: SqliteStore, fresh: SqliteStore, tmp_path: Path
) -> None:
    data = build_archive(store, LATER)
    text = json.dumps(progress(data))
    assert "webhash" not in text and store.sync_value(AGENT_TOKEN) not in text
    assert AGENT_TOKEN not in text
    fresh.save_web_token(WebTokenRow("mine", "2026-12-01", "2027-01-01"))
    issue(fresh)
    mine = fresh.sync_value(AGENT_TOKEN)
    restore(fresh, data, LATER, tmp_path, replace=False)
    assert fresh.web_token("mine") and fresh.web_token("webhash") is None
    assert fresh.sync_value(AGENT_TOKEN) == mine


def test_progress_is_replaced_only_when_asked_and_a_copy_is_kept(
    store: SqliteStore, tmp_path: Path
) -> None:
    earlier = build_archive(seed_store(tmp_path / "other.sqlite3"), LATER)
    before = build_archive(store, LATER)
    with pytest.raises(ArchiveError, match="--replace"):
        restore(store, earlier, LATER, tmp_path / "exports", replace=False)
    assert build_archive(store, LATER) == before and not (tmp_path / "exports").exists()

    done = restore(store, earlier, LATER, tmp_path / "exports", replace=True)
    assert store.answers() == [] and progress(done.backup.read_bytes()) == progress(before)
    assert done.backup.stat().st_mode & 0o777 == 0o600
    restore(store, done.backup.read_bytes(), MORNING, tmp_path / "exports", replace=False)
    assert build_archive(store, LATER) == before  # undone


def test_a_restore_never_gives_the_budget_back(store: SqliteStore, tmp_path: Path) -> None:
    data = build_archive(store, LATER)
    call = UsageRow(DAY1, "grade", "m", 10, 5, Decimal("0.000085"))
    store.add(call)  # the same call twice: both count
    store.add(UsageRow(DAY1, "check", "m", 9, 9, Decimal("1.5")))
    spent = store.spent("2026-12")
    for day in range(2):
        restore(store, data, LATER + timedelta(days=day), tmp_path, replace=True)
        assert store.spent("2026-12") == spent


def test_a_damaged_or_foreign_archive_changes_nothing(
    store: SqliteStore, fresh: SqliteStore, tmp_path: Path
) -> None:
    good = build_archive(store, LATER)
    tables = progress(good)["tables"]
    empty_zip = io.BytesIO()
    zipfile.ZipFile(empty_zip, "w").close()
    orphan = [tables["card"][0] | {"note_id": 999}]
    bad = {
        "no zip": b"hello",
        "cut": good[: len(good) // 2],
        "no progress": empty_zip.getvalue(),
        "format": changed(good, format=2),
        "newer": changed(good, database_version=len(migrations()) + 1),
        "version": changed(good, database_version="4"),
        "negative": changed(good, database_version=-1),
        "tables": changed(good, tables=[]),
        "rows": changed(good, tables=tables | {"note": 5}),
        "row": changed(good, tables=tables | {"note": [1]}),
        "columns": changed(good, tables=tables | {"settings": [{"key": "a", "x": "b"}]}),
        "value": changed(good, tables=tables | {"settings": [{"key": "a", "value": []}]}),
        "orphan": changed(good, tables=tables | {"card": orphan}),
        "no tables": changed(good, tables={}),
        "a table less": changed(good, tables={k: v for k, v in tables.items() if k != "answer"}),
        "a table more": changed(good, tables=tables | {"web_token": []}),
    }
    for table, column, value in (
        ("card", "heading", "x{"), ("card", "sections", "{}"), ("question", "card_hashes", "[]"),
        ("question", "options", "x"), ("review_state", "due", "zz"),
        ("review_state", "due", "2026-12-20"), ("review_state", "stability", "x"),
        ("ai_usage", "cost", "NaN"), ("ai_usage", "cost", "abc"), ("ai_usage", "cost", "-100"),
        ("ai_usage", "date", "zz"), ("quiz", "question_ids", "x"), ("answer", "score", "x"),
    ):  # fmt: skip
        first, *rest = tables[table]
        rows = [first | {column: value}, *rest]
        bad[f"{column}={value}"] = changed(good, tables=tables | {table: rows})
    before = build_archive(fresh, LATER)
    for name, data in bad.items():
        with pytest.raises(ArchiveError):
            restore(fresh, data, LATER, tmp_path, replace=True)
            pytest.fail(name)
    assert build_archive(fresh, LATER) == before


def test_an_archive_of_an_older_database_goes_through_the_migrations(tmp_path: Path) -> None:
    old = SqliteStore(tmp_path / "v3.sqlite3", up_to=3)
    assert old.version == 3 and "origin" not in old._columns("question")
    old._run("INSERT INTO note (path, status) VALUES ('a.md', 'active')")
    old._run(
        "INSERT INTO question VALUES ('q_1', 1, '[]', 'open', 'p', NULL, 'c', 'e', '[]', 'uk',"
        " 'g', 's', '{}', 'active')"
    )
    tables = old.dump(TABLES)
    data = changed(build_archive(SqliteStore(":memory:"), LATER), database_version=3, tables=tables)
    assert read_archive(data)["question"][0]["origin"] == "repo"


def test_the_content_files_pass_validate_in_the_notes_repo(tmp_path: Path) -> None:
    vault = Vault(tmp_path)
    vault.write(NOTE, (FIXTURES / NOTE).read_text(encoding="utf-8"))
    shutil.copytree(QUESTIONS, vault.up / layout.QUESTIONS)
    vault.write(f"{layout.VERSION_FILE}", "1\n")
    vault.sync()
    note = vault.store.note_by_path(NOTE)
    expected = len(vault.store.questions(note.id))
    shutil.rmtree(vault.up / layout.ROOT)
    with zipfile.ZipFile(io.BytesIO(build_archive(vault.store, LATER))) as archive:
        archive.extractall(vault.up, [n for n in archive.namelist() if n != PROGRESS])
    report = validate_repo(vault.up)
    assert report.problems == [] and report.question_count == expected > 0


def test_cli_round_trip(tmp_path: Path, monkeypatch, capsys) -> None:
    target = tmp_path / "backup.zip"
    assert main(["export", str(target)]) == 2 and "no database" in capsys.readouterr().err
    assert not target.exists()

    used_store(tmp_path / "data" / DB_FILE).close()
    assert main(["export", str(target)]) == 0
    size = target.stat().st_size
    assert main(["export", str(target)]) == 2 and target.stat().st_size == size  # kept
    capsys.readouterr()
    assert main(["import", str(target)]) == 2 and "--replace" in capsys.readouterr().err
    assert main(["import", str(target), "--replace"]) == 0
    assert "before-import-" in capsys.readouterr().out

    monkeypatch.setenv("DATA_DIR", str(tmp_path / "second"))

    class Stdin:
        buffer = io.BytesIO(target.read_bytes())

    monkeypatch.setattr("sys.stdin", Stdin)
    assert main(["import", "-"]) == 0 and "answer=" in capsys.readouterr().out
    assert main(["import", str(tmp_path / "missing.zip")]) == 2


def test_cli_export_to_standard_output(tmp_path: Path, capfdbinary) -> None:
    used_store(tmp_path / "data" / DB_FILE).close()
    assert main(["export", "-"]) == 0
    assert progress(capfdbinary.readouterr().out)["format"] == 1


def test_bot_sends_the_archive_to_the_owner_only(store: SqliteStore, monkeypatch) -> None:
    chat = Chatting(store)
    assert chat.say("/export", user=STRANGER) == []
    [call] = chat.say("/export")
    assert isinstance(call, SendDocument) and call.chat_id == OWNER
    assert call.document.filename == file_name(daily.today(store, MORNING))
    assert call.document.data == build_archive(store, MORNING)

    monkeypatch.setattr("recholl.bot.export.MAX_BYTES", 10)
    [call] = chat.say("/export")
    assert isinstance(call, SendMessage) and "recholl export" in call.text


def test_bot_says_when_telegram_refuses_the_file(store: SqliteStore) -> None:
    chat = Chatting(store)
    session: FakeSession = chat.session
    session.refuse = lambda method: isinstance(method, SendDocument)
    calls = chat.say("/export")
    assert isinstance(calls[-1], SendMessage) and "recholl export" in calls[-1].text


def test_export_works_while_another_connection_writes(tmp_path: Path) -> None:
    store = used_store(tmp_path / "live.sqlite3")
    other = sqlite3.connect(tmp_path / "live.sqlite3")
    other.execute("INSERT INTO settings VALUES ('x', 'y')")
    other.commit()
    assert any(r["key"] == "x" for r in progress(build_archive(store, LATER))["tables"]["settings"])
    assert datetime.fromisoformat(progress(build_archive(store, LATER))["created_at"]).tzinfo == UTC


def test_a_corrupted_or_lying_zip_is_refused(store: SqliteStore, fresh, tmp_path, monkeypatch):
    good = build_archive(store, LATER)
    middle = good.index(PROGRESS.encode()) + 200
    for at in range(middle, middle + 2000, 50):
        data = bytearray(good)
        data[at] ^= 0xFF
        with pytest.raises(ArchiveError):
            read_archive(bytes(data))
    monkeypatch.setattr("recholl.export.restore.MAX_BYTES", 1000)
    with pytest.raises(ArchiveError, match="too big"):
        read_archive(good)


def test_replace_repairs_a_database_with_unreadable_rows(store: SqliteStore, tmp_path) -> None:
    good = build_archive(store, LATER)
    store._run("UPDATE card SET heading = 'x{'")
    done = restore(store, good, LATER, tmp_path, replace=True)
    assert build_archive(store, LATER) == good
    assert progress(done.backup.read_bytes())["tables"]["card"][0]["heading"] == "x{"


def test_settings_alone_are_saved_before_an_import(store, fresh: SqliteStore, tmp_path) -> None:
    fresh.set_setting("notify_time", "07:00")
    done = restore(fresh, build_archive(store, LATER), LATER, tmp_path, replace=False)
    saved = progress(done.backup.read_bytes())["tables"]["settings"]
    assert saved == [{"key": "notify_time", "value": "07:00"}]


def test_answers_about_an_ignored_note_are_blank_in_the_archive(store: SqliteStore) -> None:
    answer = store.answers()[0]
    question = store.question(answer.question_id)
    store.save_question(replace(question, prompt="", options=None, correct="", status="retired"))
    rows = progress(build_archive(store, LATER))["tables"]["answer"]
    [row] = [r for r in rows if r["question_id"] == answer.question_id]
    assert (row["given"], row["feedback"], row["score"]) == ("", None, answer.score)
    assert store.answers()[0] == answer  # the server keeps it


def test_no_import_and_no_second_server_while_one_runs(tmp_path, monkeypatch, capsys) -> None:
    used_store(tmp_path / "data" / DB_FILE).close()
    target = tmp_path / "backup.zip"
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    with data_lock(tmp_path / "data"):
        assert main(["export", str(target)]) == 0  # reading is fine
        assert main(["import", str(target), "--replace"]) == 2
        assert serve_main("127.0.0.1", 0) == 2
        assert capsys.readouterr().err.count("stop it first") == 2
    assert main(["import", str(target), "--replace"]) == 0

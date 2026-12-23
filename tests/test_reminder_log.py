"""The 7-day reminder check (M9) reads an export and judges each day."""

import importlib.util
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from recholl.export.archive import build_archive
from recholl.store.protocol import DailySessionRow
from recholl.store.sqlite import SqliteStore

PATH = Path(__file__).resolve().parent.parent / "scripts" / "reminder_log.py"
spec = importlib.util.spec_from_file_location("reminder_log", PATH)
log = importlib.util.module_from_spec(spec)
spec.loader.exec_module(log)

FIRST = date(2026, 10, 22)  # the clocks go back in Kyiv on 25 October


def archive(tmp_path: Path, late: dict[int, int | None]) -> Path:
    """Seven days at 08:00 in Kyiv, 3 s late; `late` changes a day's seconds, None: not sent."""
    store = SqliteStore(tmp_path / "db.sqlite3")
    store.set_setting("notify_time", "08:00")
    store.set_setting("timezone", "Europe/Kyiv")
    for n in range(7):
        day = FIRST + timedelta(days=n)
        due = datetime(day.year, day.month, day.day, 5 if n < 3 else 6, tzinfo=UTC)
        seconds = late.get(n, 3)
        sent = None if seconds is None else (due + timedelta(seconds=seconds)).isoformat()
        store.save_daily_session(DailySessionRow(day.isoformat(), (), sent_at=sent))
    path = tmp_path / "export.zip"
    path.write_bytes(build_archive(store, datetime.now(UTC)))
    store.close()
    return path


@pytest.mark.parametrize(
    ("late", "code", "says"),
    [
        ({}, 0, "PASS: 7 of the last 7"),
        ({2: 60, 4: -60}, 0, "PASS: 7 of the last 7"),
        ({4: 61}, 1, "NOT YET: 6 of the last 7"),
        ({3: None}, 1, "no reminder recorded"),
        ({0: None}, 1, "NOT YET: 6 of the last 7"),
    ],
)
def test_seven_days_in_a_row(tmp_path, monkeypatch, capsys, late, code, says) -> None:
    monkeypatch.setattr(sys, "argv", ["reminder_log.py", str(archive(tmp_path, late))])
    assert log.main() == code
    out = capsys.readouterr().out
    assert says in out and "set time 08:00 Europe/Kyiv" in out


def test_another_time_can_be_given(tmp_path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(sys, "argv", ["x", str(archive(tmp_path, {})), "--at", "09:00"])
    assert log.main() == 1
    assert "-3597 s" in capsys.readouterr().out

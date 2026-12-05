import json
import re
from pathlib import Path

import pytest

from recholl.cli import main
from recholl.format.models import CardEntry

FIXTURES = Path(__file__).parent / "fixtures" / "notes"
STATS = re.compile(
    r"notes_with_cards=\d+ cards=(\d+) words min/median/max=\d+/[\d.]+/\d+ time=[\d.]+s"
)


def test_cards_json(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["cards", str(FIXTURES), "--json"]) == 0
    out, err = capsys.readouterr()
    rows = json.loads(out)
    assert rows
    fields = {"id", "note_path", "heading", "text", "content_hash", "words", "sections"}
    assert set(rows[0]) == fields
    for row in rows:  # the agent reads this output: it must match the published card schema
        CardEntry.model_validate(row)
    stats = STATS.search(err)
    assert stats and int(stats.group(1)) == len(rows)


def test_cards_text(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["cards", str(FIXTURES)]) == 0
    out, err = capsys.readouterr()
    assert out.startswith("── ")
    assert STATS.search(err)


def test_cards_missing_dir(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["cards", str(tmp_path / "nope")]) == 2
    assert "not a folder" in capsys.readouterr().err


def test_cards_bad_ignore_file_exits_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / "n.md").write_text("# A\ntext\n", encoding="utf-8")
    (tmp_path / ".recholl-ignore").write_bytes(b"\xff\xfeprivate/\n")
    assert main(["cards", str(tmp_path)]) == 2
    err = capsys.readouterr().err
    assert err.startswith("recholl: ") and "not valid UTF-8" in err

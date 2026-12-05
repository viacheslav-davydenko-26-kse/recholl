import json
import re
from pathlib import Path

import pytest

from recholl.cli import main

FIXTURES = Path(__file__).parent / "fixtures" / "notes"
STATS = re.compile(
    r"notes_with_cards=\d+ cards=(\d+) words min/median/max=\d+/[\d.]+/\d+ time=[\d.]+s"
)


def test_cards_json(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["cards", str(FIXTURES), "--json"]) == 0
    out, err = capsys.readouterr()
    rows = json.loads(out)
    assert rows
    assert set(rows[0]) == {"id", "note_path", "heading", "text", "content_hash", "words"}
    assert isinstance(rows[0]["heading"], list)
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

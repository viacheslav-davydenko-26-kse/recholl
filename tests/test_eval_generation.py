"""Which cards a paid run of scripts/eval_generation.py asks about. No calls are made here."""

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
NOTES = ROOT / "tests" / "fixtures" / "notes"
spec = importlib.util.spec_from_file_location(
    "eval_generation", ROOT / "scripts" / "eval_generation.py"
)
script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(script)


def test_pick_takes_one_card_of_each_note_first() -> None:
    cards = script.cards_for_dir(NOTES)
    notes = {c.note_path for c in cards}
    chosen = script.pick(cards, len(notes), seed=1)
    assert {c.note_path for c in chosen} == notes
    assert chosen == script.pick(cards, len(notes), seed=1)


def test_skip_leaves_out_only_cards_that_got_a_reply(tmp_path) -> None:
    (tmp_path / "replies.json").write_text(json.dumps({"asked": ["{}"], "over-limit": []}))
    assert script.asked_before([tmp_path]) == {"asked"}


@pytest.mark.parametrize("known", [None, "all"])
def test_a_skip_that_makes_no_sense_stops_before_any_spending(tmp_path, monkeypatch, known) -> None:
    monkeypatch.setattr(script, "build_adapter", lambda *_: pytest.fail("would spend money"))
    if known:
        replies = {c.id: ["{}"] for c in script.cards_for_dir(NOTES)}
        (tmp_path / "replies.json").write_text(json.dumps(replies))
    argv = ["x", str(NOTES), "--out", str(tmp_path / "out"), "--skip", str(tmp_path)]
    monkeypatch.setattr("sys.argv", argv)
    with pytest.raises(SystemExit) as stopped:
        script.main()
    assert stopped.value.code == 2

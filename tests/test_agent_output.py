"""M2b Accept: the skill's own output for tests/fixtures/notes passes `recholl validate`.

`tests/data/m2/agent-output/` is what a Claude Code agent wrote by following
`skill/recholl/SKILL.md` on a copy of the fixture notes (see docs/milestones/m2b.md).
"""

import json
import shutil
from pathlib import Path

from recholl.format.validate import validate_repo

HERE = Path(__file__).parent
OUTPUT = HERE / "data" / "m2" / "agent-output" / ".recholl"


def test_agent_output_passes_validate(tmp_path: Path) -> None:
    shutil.copytree(HERE / "fixtures" / "notes", tmp_path, dirs_exist_ok=True)
    shutil.copytree(OUTPUT, tmp_path / ".recholl")
    report = validate_repo(tmp_path)
    assert [str(p) for p in report.problems] == []
    assert report.todo == [] and report.card_count == 12


def test_agent_output_follows_the_supply_rule() -> None:
    cards = {}
    for path in (OUTPUT / "cards").rglob("*.json"):
        cards |= {c["id"]: c["words"] for c in json.loads(path.read_text("utf-8"))["cards"]}
    per_card: dict[str, list[str]] = {cid: [] for cid in cards}
    for path in (OUTPUT / "questions").rglob("*.json"):
        for q in json.loads(path.read_text("utf-8"))["questions"]:
            per_card[q["card_ids"][0]].append(q["type"])
    for cid, types in per_card.items():
        choice = 2 if cards[cid] < 120 else 3
        assert sorted(types) == ["choice"] * choice + ["open"], cid

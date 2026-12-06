"""M3 Accept 1 and 4: grade the 10 fixture answers with the real AI and compare with the owner.

    uv run --env-file .env python scripts/grade_eval.py

Reads tests/fixtures/grading/{cases,owner-grades}.json. Refuses to run until every owner grade
is filled in. Prints a Markdown table, the agreement, average tokens and cost, and the
projection for 60 gradings a month. Spends real money (cents)."""

import json
import sys
from decimal import Decimal
from pathlib import Path

from recholl.ai.adapter import AiError
from recholl.ai.config import AiConfig
from recholl.ai.factory import build_adapter
from recholl.grading import GradingInput, bucket, grade
from recholl.store.sqlite import SqliteStore

DIR = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "grading"
PER_MONTH = 60
MAX_PROJECTION = Decimal("0.50")


def main() -> int:
    cases = json.loads((DIR / "cases.json").read_text(encoding="utf-8"))
    owner = json.loads((DIR / "owner-grades.json").read_text(encoding="utf-8"))
    missing = [c["id"] for c in cases if owner.get(c["id"]) not in (0, 0.5, 1)]
    if missing:
        print(f"owner grades missing or not 0/0.5/1: {', '.join(missing)}", file=sys.stderr)
        return 2
    config = AiConfig.from_env()
    store = SqliteStore.open_default()  # eval spending counts against the real month
    adapter = build_adapter(config, store)
    rows, agree = [], 0
    try:
        for c in cases:
            result = grade(adapter, GradingInput.from_dict(c), c["answer"])
            ai, mine = bucket(result.score), float(owner[c["id"]])
            agree += ai == mine
            rows.append((c["id"], mine, result.score, ai, result))
    except AiError as exc:
        print(f"stopped: {exc}", file=sys.stderr)
        return 1
    print(f"model: {config.model}\n")
    print("| Case | Owner | AI score | AI bucket | Agree | tokens in/out | cost |")
    print("|---|---|---|---|---|---|---|")
    for cid, mine, score, ai, r in rows:
        print(
            f"| {cid} | {mine:g} | {score:g} | {ai:g} | {'yes' if ai == mine else 'NO'} "
            f"| {r.tokens_in}/{r.tokens_out} | ${r.cost:.6f} |"
        )
    n = len(rows)
    total = sum(r.cost for *_, r in rows)
    avg_cost = total / n
    print(f"\nagreement: {agree}/{n} (need >= 8)")
    print(
        f"average per grading: in={sum(r.tokens_in for *_, r in rows) / n:.0f} "
        f"out={sum(r.tokens_out for *_, r in rows) / n:.0f} tokens, cost ${avg_cost:.6f}"
    )
    projection = avg_cost * PER_MONTH
    print(f"projection for {PER_MONTH} a month: ${projection:.4f} (limit ${MAX_PROJECTION})")
    print(f"spent in this run: ${total:.6f}")
    return 0 if agree >= 8 and projection <= MAX_PROJECTION else 1


if __name__ == "__main__":
    raise SystemExit(main())

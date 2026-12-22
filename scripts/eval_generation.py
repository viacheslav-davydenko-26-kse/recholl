"""M8a: generate questions with the real AI and print them for reading. Costs money.

    uv run --env-file .env python scripts/eval_generation.py tests/fixtures/notes --out DIR
        [--cards N] [--no-thinking] [--seed S] [--limit USD]

Never writes to the notes. `--out` gets `sheet.md` (each question next to its card), `run.json`
(tokens and cost) and `replies.json` (raw replies, for a recorded test). For your own notes use a
folder under `.local/`: the sheet holds their text. `--cards N` picks N cards, each from another
note while there are enough. Spending counts against the real month."""

import argparse
import json
import random
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path

from recholl.ai.adapter import AiError
from recholl.ai.config import AiConfig
from recholl.ai.factory import build_adapter
from recholl.format.lang import note_language
from recholl.generate.generator import Generated, generate, wanted
from recholl.notes.cards import cards_for_dir
from recholl.notes.model import Card
from recholl.store.sqlite import SqliteStore

WORKERS = 4
COMMIT = "0" * 40  # a sample is never imported


def pick(cards: list[Card], count: int, seed: int) -> list[Card]:
    """One card of each note in random order, then a second of each, and so on."""
    rng = random.Random(seed)
    by_note: dict[str, list[Card]] = {}
    for card in cards:
        by_note.setdefault(card.note_path, []).append(card)
    groups = list(by_note.values())
    rng.shuffle(groups)
    for group in groups:
        rng.shuffle(group)
    longest = max(map(len, groups), default=0)
    return [g[i] for i in range(longest) for g in groups if i < len(g)][:count]


def sheet(card: Card, result: Generated) -> str:
    rows = [f"## {card.note_path} › {' › '.join(card.heading)}\n"]
    quoted = "\n".join(f"> {line}" for line in card.text.split("\n"))
    rows.append(f"<details><summary>Card text</summary>\n\n{quoted}\n\n</details>\n")
    for q in result.questions:
        rows.append(f"### {q.type}\n\n{q.prompt}\n")
        if q.type == "choice":
            rows += [f"- {'✅ ' if o == q.correct else ''}{o}" for o in q.options]
        else:
            rows.append(f"**Reference:** {q.correct}\n")
            rows += [f"- {r.points:g}: {r.criterion}" for r in q.rubric]
        rows.append(f"\n**Explanation:** {q.explanation}\n")
    rows += [f"dropped: {d}" for d in result.dropped]
    return "\n".join(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("notes", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--cards", type=int)
    parser.add_argument("--no-thinking", action="store_true")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--limit", type=Decimal, default=Decimal("0.10"), help="USD, this run")
    args = parser.parse_args()
    cards = cards_for_dir(args.notes)
    languages = {
        note: note_language(c.text for c in cards if c.note_path == note) or "en"
        for note in {c.note_path for c in cards}
    }
    chosen = pick(cards, args.cards, args.seed) if args.cards else cards
    config = AiConfig.from_env()
    store = SqliteStore.open_default()
    total, lock = Generated(), threading.Lock()
    sheets, replies, failed, nothing, got, asked = [], {}, 0, 0, 0, 0
    try:
        adapter = build_adapter(config, store)

        def run(card: Card) -> Generated:
            result = Generated()
            with lock:
                if total.cost >= args.limit:
                    result.dropped.append(f"not asked: this run reached ${args.limit}")
                    return result
            try:
                language = languages[card.note_path]
                generate(adapter, card, language, COMMIT, result, not args.no_thinking)
            except AiError as exc:
                result.dropped.append(f"no answer: {exc}")
            with lock:
                for name in ("calls", "tokens_in", "tokens_out", "cost", "unpriced"):
                    setattr(total, name, getattr(total, name) + getattr(result, name))
            return result

        with ThreadPoolExecutor(WORKERS) as pool:  # the server asks one card at a time
            for card, result in zip(chosen, pool.map(run, chosen), strict=True):
                asked += sum(wanted(card))
                got += len(result.questions)
                failed += not result.questions and not result.nothing
                nothing += result.nothing
                total.dropped += result.dropped
                sheets.append(sheet(card, result))
                replies[card.id] = result.replies
    finally:
        store.close()
    summary = {
        k: v for k, v in asdict(total).items() if k not in ("questions", "replies", "nothing")
    }
    summary |= dict(model=config.model, thinking=not args.no_thinking, cost=str(total.cost))
    summary |= dict(
        cards=len(sheets), failed=failed, nothing_to_ask=nothing, questions=got, asked=asked
    )
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "sheet.md").write_text("\n".join(sheets), encoding="utf-8")
    for name, data in (("run", summary), ("replies", replies)):
        text = json.dumps(data, ensure_ascii=False, indent=1) + "\n"
        (args.out / f"{name}.json").write_text(text, encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

"""M8a: generate questions with the real AI and print them for reading. Costs money.

    uv run --env-file .env python scripts/eval_generation.py tests/fixtures/notes --out DIR
        [--cards N] [--no-thinking] [--seed S] [--skip DIR ...] [--limit USD]

Never writes to the notes. `--out` gets `sheet.md` (each question next to its card), `run.json`
(tokens and cost) and `replies.json` (raw replies, for a recorded test). For your own notes use a
folder under `.local/`: the sheet holds their text. `--cards N` picks N cards, each from another
note while there are enough. Spending counts against the real month. After `--limit` no new card
is started; the up to 4 in progress still finish (a few cents at most)."""

import argparse
import json
import random
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path

from recholl.ai.adapter import AiError
from recholl.ai.config import AiConfig
from recholl.ai.factory import build_adapter
from recholl.ai.pricing import cost, price_for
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


def asked_before(runs: list[Path]) -> set[str]:
    """Cards with a reply in these runs. A card refused by `--limit` has none and may be asked."""
    replies = [json.loads((run / "replies.json").read_text(encoding="utf-8")) for run in runs]
    return {card_id for run in replies for card_id, texts in run.items() if texts}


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
    parser.add_argument("--skip", type=Path, nargs="*", default=[], help="runs with known cards")
    parser.add_argument("--limit", type=Decimal, default=Decimal("0.10"), help="USD, this run")
    args = parser.parse_args()
    if args.cards is not None and args.cards < 1:
        parser.error("--cards must be at least 1")
    if args.out.resolve().is_relative_to(args.notes.resolve()):
        parser.error("--out must not be inside the notes")
    for run_dir in args.skip:
        if not (run_dir / "replies.json").is_file():
            parser.error(f"--skip: {run_dir} holds no run")
    if (args.out / "run.json").exists():
        parser.error(f"{args.out} already holds a run; every paid run is kept")
    cards = cards_for_dir(args.notes)
    languages = {
        note: note_language(c.text for c in cards if c.note_path == note) or "en"
        for note in {c.note_path for c in cards}
    }
    known = asked_before(args.skip)
    cards = [c for c in cards if c.id not in known]
    if not cards:
        parser.error("no cards left to ask about")
    chosen = cards if args.cards is None else pick(cards, args.cards, args.seed)
    config = AiConfig.from_env()
    store = SqliteStore.open_default()
    adapter = build_adapter(config, store)
    price = price_for(adapter.model, adapter.prices)
    args.out.mkdir(parents=True, exist_ok=True)  # before any money is spent
    total, lock = Generated(), threading.Lock()
    results: dict[str, Generated] = {}

    def spent() -> Decimal:  # from tokens, so refused calls count too
        return cost(price, total.tokens_in, total.tokens_out)

    def run(card: Card) -> None:
        result = results[card.id] = Generated()
        with lock:
            if spent() >= args.limit:
                result.dropped.append(f"not asked: this run reached ${args.limit}")
                return
        try:
            language = languages[card.note_path]
            generate(adapter, card, language, COMMIT, result, not args.no_thinking)
        except AiError as exc:
            result.dropped.append(f"no answer: {exc}")
        finally:
            with lock:
                for name in ("calls", "tokens_in", "tokens_out", "cost", "unpriced"):
                    setattr(total, name, getattr(total, name) + getattr(result, name))

    pool = ThreadPoolExecutor(WORKERS)  # the server asks one card at a time
    try:
        for job in [pool.submit(run, card) for card in chosen]:
            job.result()
    finally:  # what was paid for is saved, also after an error or Ctrl-C
        pool.shutdown(cancel_futures=True)
        store.close()
        done = [c for c in chosen if c.id in results]
        failed = sum(not r.questions and not r.nothing for r in results.values())
        summary = dict(
            model=config.model,
            thinking=not args.no_thinking,
            cards=len(done),
            failed=failed,
            nothing_to_ask=sum(r.nothing for r in results.values()),
            questions=sum(len(r.questions) for r in results.values()),
            asked=sum(sum(wanted(c)) for c in done),
            calls=total.calls,
            unpriced=total.unpriced,
            tokens_in=total.tokens_in,
            tokens_out=total.tokens_out,
            cost=str(spent()),
            dropped=[d for c in done for d in results[c.id].dropped],
        )
        replies = {c.id: results[c.id].replies for c in done}
        sheets = "\n".join(sheet(c, results[c.id]) for c in done)
        (args.out / "sheet.md").write_text(sheets, encoding="utf-8")
        for name, data in (("run", summary), ("replies", replies)):
            text = json.dumps(data, ensure_ascii=False, indent=1) + "\n"
            (args.out / f"{name}.json").write_text(text, encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

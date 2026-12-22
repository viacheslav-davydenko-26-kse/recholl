"""Command-line entry point: `recholl`."""

import argparse
import json
import sqlite3
import statistics
import sys
import time
from collections.abc import Sequence
from dataclasses import asdict
from datetime import UTC, date, datetime
from pathlib import Path

from recholl import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="recholl", description=__doc__)
    parser.add_argument("--version", action="version", version=f"recholl {__version__}")
    sub = parser.add_subparsers(dest="command")
    cards = sub.add_parser("cards", help="split notes into cards; --write saves .recholl/cards/")
    cards.add_argument("dir", type=Path, help="notes folder (an Obsidian vault)")
    mode = cards.add_mutually_exclusive_group()
    mode.add_argument("--json", action="store_true", help="print the cards as a JSON array")
    mode.add_argument(
        "--write", action="store_true", help="write the snapshot to .recholl/cards/ instead"
    )
    check = sub.add_parser("validate", help="check .recholl/ against the notes (read-only)")
    check.add_argument("repo", type=Path, nargs="?", default=Path("."), help="notes repo")
    check.add_argument("--json", action="store_true", help="print the report as JSON")
    check.add_argument("--commit", metavar="REV", help="also check that REV only changes .recholl/")
    init = sub.add_parser("init", help="install the agent skill into a notes repo")
    init.add_argument("repo", type=Path, help="notes repo (git checkout)")
    init.add_argument("--force", action="store_true", help="replace changed skill files")
    grade = sub.add_parser("grade", help="grade one open answer with the AI; prints score and cost")
    grade.add_argument("--question", type=Path, required=True, help="questions file or case JSON")
    grade.add_argument("--id", help="which question or case (q_… or case id) if the file has many")
    grade.add_argument("--answer", required=True, help="the answer to grade")
    sync = sub.add_parser("sync", help="pull the notes repo and import it (uses NOTES_* env)")
    sync.add_argument(
        "--no-pull", action="store_true", help="import the checkout in NOTES_DIR as it is"
    )
    today = sub.add_parser("today", help="show the cards and quiz for a day (read-only preview)")
    today.add_argument("--date", type=date.fromisoformat, help="YYYY-MM-DD (default: today)")
    today.add_argument("--seed", type=int, default=0, help="same date and seed → same day")
    today.add_argument("--json", action="store_true", help="print the day as JSON")
    errors = sub.add_parser("check", help="find errors in notes with the AI (paid); edits no note")
    errors.add_argument("dir", type=Path, help="notes repo; writes .recholl/reports/ there")
    issues = sub.add_parser("issues", help="list the open issues in .recholl/reports/")
    issues.add_argument("dir", type=Path, nargs="?", default=Path("."), help="notes repo")
    issues.add_argument(
        "--write", action="store_true", help="first set the lines and rewrite the report files"
    )
    agent = sub.add_parser("agent", help="exchange answers and decisions with your server")
    what = agent.add_subparsers(dest="what", required=True)
    what.add_parser("login", help="save the server's address and the token from /agent")
    pull = what.add_parser("pull", help="print what waits for the agent; copy issue decisions")
    pull.add_argument("dir", type=Path, nargs="?", default=Path("."), help="notes repo")
    pull.add_argument(
        "--answers-only", action="store_true", help="only the answers; change no file"
    )
    post = what.add_parser("grade", help="send grades: a JSON array")
    post.add_argument(
        "file", type=Path, nargs="?", help="deleted once sent (default: standard input)"
    )
    post.add_argument("--by", required=True, help="who graded, like claude-code/<model id>")
    export = sub.add_parser("export", help="save content and progress to a .zip")
    export.add_argument("file", help="the new file, or - for standard output")
    restore = sub.add_parser("import", help="restore an export on this server")
    restore.add_argument("file", help="the .zip, or - for standard input")
    restore.add_argument(
        "--replace", action="store_true", help="also over existing progress (a copy is saved)"
    )
    serve = sub.add_parser("serve", help="run the API, the bot and the daily reminder")
    serve.add_argument("--host", default="127.0.0.1", help="address for the API")
    serve.add_argument("--port", type=int, default=8000, help="port for the API")
    return parser


def cmd_today(day: "date | None", seed: int, as_json: bool) -> int:
    from zoneinfo import ZoneInfo

    from recholl.srs.day import build_day, setting
    from recholl.store.sqlite import SqliteStore

    try:
        store = SqliteStore.open_default()
    except (OSError, sqlite3.Error) as exc:
        print(f"recholl: can't open the database under DATA_DIR: {exc}", file=sys.stderr)
        return 2
    try:
        if day is None:
            day = datetime.now(ZoneInfo(setting(store, "timezone"))).date()
        result = build_day(store, day, seed)
    finally:
        store.close()
    if as_json:
        out = {
            "date": result.date.isoformat(),
            "cards": [
                {"id": c.id, "heading": list(c.heading), "words": c.words} for c in result.cards
            ],
            "quiz": [
                {
                    "id": p.question.id,
                    "type": p.question.type,
                    "pool": p.pool,
                    "card_ids": list(p.question.card_ids),
                    "prompt": p.question.prompt,
                }
                for p in result.quiz
            ],
        }
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0
    print(
        f"{result.date}: read {len(result.cards)} card(s), "
        f"{sum(c.words for c in result.cards)} words"
    )
    for c in result.cards:
        print(f"  {' › '.join(c.heading) or '(top)'}  [{c.id}, {c.words} words]")
    print(f"quiz: {len(result.quiz)} question(s)")
    for i, p in enumerate(result.quiz, 1):
        prompt = " ".join(p.question.prompt.split())[:70]
        print(f"  {i:2}. [{p.question.type}, {p.pool}] {prompt}")
    print(f"due cards={result.due_cards} new cards={result.new_cards}", file=sys.stderr)
    return 0


def cmd_sync(no_pull: bool) -> int:
    from recholl.check.config import check_note_errors
    from recholl.check.server import write_server_report
    from recholl.store.sqlite import SqliteStore
    from recholl.sync import git
    from recholl.sync.run import SyncConfig, fetch, sync

    cfg = SyncConfig.from_env()
    try:
        check_errors = check_note_errors()
    except ValueError as exc:
        print(f"recholl: {exc}", file=sys.stderr)
        return 2
    try:
        if not no_pull:
            fetch(cfg)
        store = SqliteStore.open_default()
    except (git.GitError, OSError, sqlite3.Error) as exc:
        print(f"recholl: {exc}", file=sys.stderr)
        return 2
    try:
        report = sync(store, cfg.notes_dir, check_errors)
        write_server_report(store, only_update=True)
    except (git.GitError, ValueError, OSError, sqlite3.Error) as exc:
        print(f"recholl: sync failed, nothing was changed: {exc}", file=sys.stderr)
        return 1
    finally:
        store.close()
    for problem in report.problems:
        print(f"problem: {problem}", file=sys.stderr)
    print(report.summary())
    return 0


def _load_grading_input(path: Path, wanted: str | None):
    from recholl.format.models import QuestionsFile, question_id
    from recholl.grading import GradingInput

    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict) and "questions" in data:  # .recholl/questions/*.json
        found = {
            question_id(q): q
            for q in QuestionsFile.model_validate(data).questions
            if q.type == "open"
        }
        if wanted not in found:
            raise ValueError(
                "pass --id with one of: " + (", ".join(found) or "(no open questions)")
            )
        return GradingInput.from_question(found[wanted])
    if isinstance(data, list):  # tests/fixtures/grading/cases.json
        cases = {c.get("id"): c for c in data if isinstance(c, dict)}
        if wanted not in cases:
            raise ValueError("pass --id with one of: " + ", ".join(map(str, cases)))
        data = cases[wanted]
    return GradingInput.from_dict(data)


def cmd_grade(question: Path, wanted: str | None, answer: str) -> int:
    from recholl.ai.adapter import AiError
    from recholl.ai.config import AiConfig
    from recholl.ai.factory import build_adapter
    from recholl.grading import grade
    from recholl.store.sqlite import SqliteStore

    try:
        item = _load_grading_input(question, wanted)
    except (ValueError, OSError) as exc:  # json.JSONDecodeError is a ValueError
        print(f"recholl: {exc}", file=sys.stderr)
        return 2
    try:
        config = AiConfig.from_env()
        if not config.api_key and (config.provider == "anthropic" or not config.base_url):
            raise AiError("AI_API_KEY is not set (try: uv run --env-file .env recholl grade ...)")
    except AiError as exc:
        print(f"recholl: {exc}", file=sys.stderr)
        return 1
    try:
        store = SqliteStore.open_default()  # spending is kept across runs (DATA_DIR)
    except (OSError, sqlite3.Error) as exc:
        print(f"recholl: can't open the database under DATA_DIR: {exc}", file=sys.stderr)
        return 2
    try:
        result = grade(build_adapter(config, store), item, answer)
    except AiError as exc:
        print(f"recholl: {exc}", file=sys.stderr)
        return 1
    except sqlite3.Error as exc:  # the call may have been paid for
        print(f"recholl: database error, spending may not be recorded: {exc}", file=sys.stderr)
        return 1
    finally:
        store.close()
    print(f"score: {result.score:g}\nfeedback: {result.feedback}")
    print(
        f"tokens: in={result.tokens_in} out={result.tokens_out}  cost: ${result.cost:.6f} "
        f"({config.model})"
    )
    return 0


def cmd_check(root: Path) -> int:
    from recholl.ai.adapter import AiError
    from recholl.ai.config import AiConfig
    from recholl.ai.factory import build_adapter
    from recholl.check.checker import check_notes
    from recholl.check.report import load_report, write_report
    from recholl.store.sqlite import SqliteStore
    from recholl.sync import git

    if not root.is_dir():
        print(f"recholl: not a folder: {root}", file=sys.stderr)
        return 2
    try:
        config = AiConfig.from_env()
        if not config.enabled:
            raise AiError("AI_API_KEY is not set (try: uv run --env-file .env recholl check ...)")
        old = load_report(root)
        store = SqliteStore.open_default()  # spending is kept across runs (DATA_DIR)
    except (AiError, ValueError, OSError, sqlite3.Error) as exc:
        print(f"recholl: {exc}", file=sys.stderr)
        return 2
    try:
        adapter = build_adapter(config, store)
        run = check_notes(adapter, root, old, save=lambda report: write_report(root, report))
        path = write_report(root, run.report)
    except (git.GitError, ValueError, OSError, sqlite3.Error) as exc:
        print(f"recholl: {exc}", file=sys.stderr)
        return 2
    finally:
        store.close()
    if run.unpriced:
        text = f"{run.unpriced} failed call(s) were billed too; their cost is not in the total"
        print(f"note: {text}", file=sys.stderr)
    count = _print_issues(run.report)
    for problem in run.problems:
        print(f"problem: {problem}", file=sys.stderr)
    print(
        f"issues={count} notes checked={run.checked} unchanged={run.reused} "
        f"dropped={len(run.dropped)} tokens in={run.tokens_in} out={run.tokens_out} "
        f"cost=${run.cost:.6f} ({config.model})\nreport: {path}",
        file=sys.stderr,
    )
    return 1 if run.problems else 0


def _print_issues(report) -> int:
    issues = [(n.note_path, i) for n in report.notes for i in n.issues if i.status == "open"]
    for note, i in issues:
        print(f"{note}:{i.line}: [{i.kind}] {i.quote}\n    {i.suggestion}")
    return len(issues)


def cmd_issues(root: Path, write: bool) -> int:
    from recholl.check.report import committed_report, load_report, tidy, write_report

    problems: list[str] = []
    try:
        report = load_report(root)
        if report is None:
            print("no report yet: ask your agent to check your notes, or run recholl check")
            return 0
        if write:
            report, problems = tidy(root, report, committed_report(root))
            if not problems:
                write_report(root, report)
    except (ValueError, OSError) as exc:
        print(f"recholl: {exc}", file=sys.stderr)
        return 2
    if problems:
        for problem in problems:
            print(f"problem: {problem}", file=sys.stderr)
        print("nothing was written: fix note-issues.json and run it again", file=sys.stderr)
        return 1
    print(f"open issues={_print_issues(report)}", file=sys.stderr)
    return 0


def cmd_agent(args: argparse.Namespace) -> int:
    from recholl.agent import AgentError

    try:
        if args.what == "login":
            return _agent_login()
        if args.what == "pull":
            return _agent_pull(args.dir, args.answers_only)
        return _agent_grade(args.by, args.file)
    except (AgentError, ValueError, OSError) as exc:
        print(f"recholl: {exc}", file=sys.stderr)
        return 2


def _agent_login() -> int:
    from getpass import getpass

    from recholl.agent import AgentError, call, is_private, make_login, save_login
    from recholl.api.agent import PendingOut

    if not sys.stdin.isatty():
        raise AgentError("the owner runs this in their own terminal, so the agent sees no token")
    url = input("Address of your Recholl server (http://127.0.0.1:8000): ")
    login = make_login(url or "http://127.0.0.1:8000", getpass("Token from /agent (hidden): "))
    if not is_private(login):
        print("note: http is not encrypted; use it only inside a VPN such as Tailscale")
    call(
        login, "GET", "/pending?answers_only=true", PendingOut
    )  # refuses a wrong address or token before it is saved
    print(f"logged in; saved in {save_login(login)}")
    return 0


def _agent_pull(root: Path, answers_only: bool) -> int:
    from recholl.agent import AgentError, apply_decisions, call, load_login
    from recholl.api.agent import PendingOut

    if not root.is_dir():
        raise AgentError(f"not a folder: {root}")
    path = "/pending?answers_only=true" if answers_only else "/pending"
    data = call(load_login(), "GET", path, PendingOut)
    out = data.model_dump(mode="json", exclude={"decisions"})
    if answers_only:
        del out["cards"]
    else:
        out["issues_changed"] = apply_decisions(root, data.decisions)
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


def _agent_grade(by: str, file: Path | None) -> int:
    from recholl.agent import call, load_login, read_grades
    from recholl.api.agent import GradesOut

    login = load_login()
    grades = read_grades(file.read_text(encoding="utf-8") if file else sys.stdin.read(), by)
    done = call(login, "POST", "/grades", GradesOut, grades)
    if file:
        file.unlink(missing_ok=True)
    for question_id in done.skipped:
        print(f"skipped (not waiting for a grade): {question_id}", file=sys.stderr)
    print(f"graded={done.graded} skipped={len(done.skipped)}")
    return 0


def cmd_export(file: str) -> int:
    from recholl.export.archive import build_archive, write_private
    from recholl.store.sqlite import DB_FILE, SqliteStore, data_dir

    path = data_dir() / DB_FILE
    try:
        if not path.is_file():  # opening it would make an empty one
            raise FileNotFoundError(f"no database at {path}")
        if file == "-" and sys.stdout.isatty():
            raise OSError("this would print a .zip to the terminal: add > file.zip")
        store = SqliteStore(path)
        try:
            data = build_archive(store, datetime.now(UTC))
        finally:
            store.close()
        if file == "-":
            sys.stdout.buffer.write(data)
            sys.stdout.buffer.flush()
        else:
            write_private(Path(file), data)  # never over an older backup
    except (OSError, sqlite3.Error) as exc:
        print(f"recholl: can't export: {exc}", file=sys.stderr)
        return 2
    print(f"exported {len(data)} bytes; it holds the text of your notes", file=sys.stderr)
    return 0


def cmd_import(file: str, replace: bool) -> int:
    from recholl.export.restore import ArchiveError, restore
    from recholl.lock import Busy, data_lock
    from recholl.store.sqlite import SqliteStore, data_dir

    try:
        data = sys.stdin.buffer.read() if file == "-" else Path(file).read_bytes()
        with data_lock(data_dir()):  # a running server would go on with what it read before
            store = SqliteStore.open_default()
            try:
                done = restore(store, data, datetime.now(UTC), data_dir() / "exports", replace)
            finally:
                store.close()
    except (ArchiveError, Busy, OSError, sqlite3.Error) as exc:
        print(f"recholl: can't import: {exc}", file=sys.stderr)
        return 2
    if done.backup:
        print(f"what was here before is in {done.backup}")
    print("imported: " + " ".join(f"{name}={n}" for name, n in done.counts.items()))
    print("next: start the server, then send /web and /agent to the bot for new links and tokens")
    return 0


def cmd_init(repo: Path, force: bool) -> int:
    from recholl.init import InitError, init_repo

    try:
        results = init_repo(repo, force)
    except (InitError, OSError) as exc:
        print(f"recholl: {exc}", file=sys.stderr)
        return 2
    for action, path in results:
        hint = " (use --force to replace)" if action == "changed-kept" else ""
        print(f"{action}: {path}{hint}")
    if any(action in ("created", "replaced") for action, _ in results):
        print(
            "next: commit these files (git add .claude/skills/recholl .recholl .recholl-ignore),"
            " then ask your agent to generate with recholl",
            file=sys.stderr,
        )
    return 1 if any(action == "changed-kept" for action, _ in results) else 0


def cmd_cards(root: Path, as_json: bool) -> int:
    from recholl.notes.cards import cards_for_dir

    if not root.is_dir():
        print(f"recholl: not a folder: {root}", file=sys.stderr)
        return 2
    start = time.perf_counter()
    try:
        cards = cards_for_dir(root)
    except (ValueError, OSError) as exc:
        print(f"recholl: {exc}", file=sys.stderr)
        return 2
    elapsed = time.perf_counter() - start
    if as_json:
        rows = [asdict(c) for c in cards]  # tuples become JSON arrays
        print(json.dumps(rows, ensure_ascii=False, indent=2))
    else:
        for c in cards:
            title = " › ".join((c.note_path, *c.heading))
            print(f"── {title}  [{c.id}, {c.words} words]\n{c.text}\n")
    words = [c.words for c in cards] or [0]
    notes = len({c.note_path for c in cards})
    print(
        f"notes_with_cards={notes} cards={len(cards)} "
        f"words min/median/max={min(words)}/{statistics.median(words):g}/{max(words)} "
        f"time={elapsed:.2f}s",
        file=sys.stderr,
    )
    return 0


def cmd_cards_write(root: Path) -> int:
    from recholl.format.validate import write_cards

    if not root.is_dir():
        print(f"recholl: not a folder: {root}", file=sys.stderr)
        return 2
    try:
        changed = write_cards(root)
    except (ValueError, OSError) as exc:
        print(f"recholl: {exc}", file=sys.stderr)
        return 2
    print(f"cards snapshot: {len(changed)} file(s) written or removed", file=sys.stderr)
    return 0


def cmd_validate(root: Path, as_json: bool, commit: str | None) -> int:
    from recholl.format.validate import check_commit, validate_repo

    if not root.is_dir():
        print(f"recholl: not a folder: {root}", file=sys.stderr)
        return 2
    try:
        report = validate_repo(root)
    except (ValueError, OSError) as exc:
        print(f"recholl: {exc}", file=sys.stderr)
        return 2
    problems = report.problems + (check_commit(root, commit) if commit else [])
    if as_json:
        out = {
            "problems": [asdict(p) for p in problems],
            "todo": report.todo,
            "questions": report.question_count,
            "cards": report.card_count,
            "languages": report.languages,
            "to_check": report.to_check,
            "blocked": report.blocked,
        }
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        for p in problems:
            print(p)
    print(
        f"questions={report.question_count} cards={report.card_count} "
        f"todo={len(report.todo)} problems={len(problems)}",
        file=sys.stderr,
    )
    return 1 if problems else 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "cards":
        return cmd_cards_write(args.dir) if args.write else cmd_cards(args.dir, args.json)
    if args.command == "validate":
        return cmd_validate(args.repo, args.json, args.commit)
    if args.command == "grade":
        return cmd_grade(args.question, args.id, args.answer)
    if args.command == "check":
        return cmd_check(args.dir)
    if args.command == "issues":
        return cmd_issues(args.dir, args.write)
    if args.command == "agent":
        return cmd_agent(args)
    if args.command == "today":
        return cmd_today(args.date, args.seed, args.json)
    if args.command == "sync":
        return cmd_sync(args.no_pull)
    if args.command == "export":
        return cmd_export(args.file)
    if args.command == "import":
        return cmd_import(args.file, args.replace)
    if args.command == "serve":
        from recholl.serve import main as serve_main

        return serve_main(args.host, args.port)
    if args.command == "init":
        return cmd_init(args.repo, args.force)
    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""M8a: the server's own questions in the store: what is asked for, kept, reused and paid for."""

import asyncio
import hashlib
import json
import shutil
import sqlite3
import threading
import time
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from gitrepo import commit_all, git
from test_check_bot import Server, serving  # noqa: F401  (a fixture)
from test_check_import import Checked
from test_sync import words

from recholl import serve
from recholl.ai.adapter import AiError, BudgetExceeded, Completion, Request
from recholl.ai.guard import GuardedAdapter
from recholl.ai.usage import UsageRow
from recholl.check.server import SILENT_TRIES, TRIES
from recholl.format import layout
from recholl.generate import server
from recholl.generate.config import generation_mode, generation_timing
from recholl.generate.server import generate_missing
from recholl.notes.cards import cards_for_dir
from recholl.srs.day import build_day
from recholl.store.protocol import NoteCheckRow, NoteIssueRow, ReviewState
from recholl.store.sqlite import SqliteStore, _statements, migrations

FIXTURES = Path(__file__).parent / "fixtures" / "notes"
RECORDED = Path(__file__).parent / "data" / "m8" / "replies.json"
GRADE = Request("Grade.", "An answer.", max_tokens=400)


def note(*names: str) -> str:
    """A note with one card for each name."""
    return "".join(f"# {name.title()}\n\n{words(160, name)}\n\n" for name in names)


class Writer:
    """Writes one question for a card, finds no errors in notes and gives every answer 1."""

    model = "claude-haiku-5-5"

    def __init__(self) -> None:
        self.asked: list[str] = []  # the word each card is made of, one for each call
        self.replies: dict[str, Exception | str] = {}  # for cards with this word
        self.during = lambda: None  # runs inside a call

    def complete(self, request: Request) -> Completion:
        if request.purpose == "check":
            return Completion('{"issues": []}', 100, 10)
        if request.purpose == "grade":
            return Completion('{"score": 1}', 100, 10)
        text = request.user.split("<card>")[1].split("</card>")[0]
        word = text.split()[2]
        self.asked.append(word)
        self.during()
        answer = self.replies.get(word, self.replies.get("*"))
        if isinstance(answer, Exception):
            raise answer
        key = hashlib.sha256(text.encode()).hexdigest()[:6]
        q = dict(type="choice", prompt=f"What does the text {key} say about it?", correct="yes")
        q |= dict(wrong=["no", "maybe", "never"], explanation="It says so.", heading=1)
        return Completion(answer or json.dumps({"questions": [q]}), 1000, 2000)


class Vault(Checked):
    def __init__(self, tmp: Path) -> None:
        super().__init__(tmp)
        self.model = Writer()

    def day(self, budget: str = "2", **kwargs) -> list[str]:
        """A sync and a generation run; the cards that were paid for."""
        self.go(on=False)
        before = len(self.model.asked)
        adapter = GuardedAdapter(self.model, self.store, Decimal(budget))
        self.run = generate_missing(self.store, adapter, **kwargs)
        return self.model.asked[before:]

    def questions(self, path: str = "a.md", status: str = "active") -> list:
        rows = self.store.questions(self.store.note_by_path(path).id)
        return [q for q in rows if q.status == status]

    def agent_writes(self, path: str, card, prompt: str = "What did the agent ask here?") -> None:
        q = dict(card_ids=[card.id], type="choice", prompt=prompt, options=["a", "b", "c"])
        q |= dict(correct="a", explanation="Because.", language="en", generated_by="agent")
        q |= dict(source_commit="0" * 40, card_hashes={card.id: card.content_hash})
        data = dict(note_path=path, questions=[q])
        self.write(layout.data_path(layout.QUESTIONS, path), json.dumps(data))


@pytest.fixture
def vault(tmp_path: Path) -> Vault:
    v = Vault(tmp_path)
    v.write("a.md", note("alpha", "beta"))
    v.write("b.md", note("gamma"))
    return v


def test_questions_go_to_the_store_and_are_asked(vault: Vault) -> None:
    assert vault.day() == ["alpha", "beta", "gamma"]
    (first, _) = vault.questions()
    assert (first.origin, first.generated_by) == ("server", "recholl/claude-haiku-5-5")
    assert first.source_commit == git(vault.up, "rev-parse", "HEAD").strip()
    assert len(build_day(vault.store, date(2026, 12, 23)).quiz) == 3
    assert git(vault.cfg.notes_dir, "status", "--porcelain").strip() == ""


def test_accept4_unchanged_renamed_restored_and_reverted_cards_cost_nothing(vault: Vault) -> None:
    vault.day()
    vault.write("other.txt", "x")
    assert vault.day() == []  # the next pull

    git(vault.up, "mv", "a.md", "moved.md")
    assert vault.day() == [] and len(vault.questions("moved.md")) == 2
    ids = {c.id for c in vault.cards("moved.md")}
    assert {c for q in vault.questions("moved.md") for c in q.card_ids} == ids

    git(vault.up, "rm", "-q", "b.md")
    assert vault.day() == [] and vault.questions("b.md") == []
    vault.write("b.md", note("gamma"))
    assert vault.day() == [] and len(vault.questions("b.md")) == 1

    vault.write("moved.md", note("alpha", "delta"))
    assert vault.day() == ["delta"]
    vault.write("moved.md", note("alpha", "beta"))
    assert vault.day() == [] and len(vault.questions("moved.md")) == 2


def test_the_fixtures_with_real_replies_from_sync_to_quiz(tmp_path: Path) -> None:
    """Accept 1 and 4 in the server: run 6's replies (docs/milestones/m8a.md), then a free day."""
    vault = Vault(tmp_path)
    shutil.copytree(FIXTURES, vault.up, dirs_exist_ok=True)
    recorded = json.loads(RECORDED.read_text(encoding="utf-8"))
    texts = {c.text: recorded[c.id][-1] for c in cards_for_dir(FIXTURES)}

    def complete(request: Request) -> Completion:
        vault.model.asked.append("card")
        reply = next(r for text, r in texts.items() if f"\n{text}\n</card>" in request.user)
        return Completion(reply, 1600, 2100)

    vault.model.complete = complete
    assert len(vault.day()) == len(texts) == 12
    assert (vault.run.questions, vault.run.failed, vault.run.left) == (41, [], 0)
    assert vault.day() == []
    quiz = build_day(vault.store, date(2026, 12, 23)).quiz
    assert len(quiz) == 10 and {p.question.origin for p in quiz} == {"server"}


def test_swapped_notes_and_equal_texts_cost_nothing(vault: Vault) -> None:
    """Moved questions may take IDs that other questions still have."""
    same = dict(type="choice", prompt="What does this text say about it?", correct="yes")
    same |= dict(wrong=["no", "maybe", "never"], explanation="It says so.", heading=1)
    vault.model.replies["*"] = json.dumps({"questions": [same]})
    for name, word in (("a", "alpha"), ("b", "beta"), ("c", "gamma")):
        vault.write(f"{name}.md", f"# Same\n\n{words(160, word)}\n")
    twin = f"## Ex\n\n{words(160, 'twin')}\n\n"
    vault.write("twins.md", f"# One\n\n{twin}# Two\n\n{twin}")
    assert len(vault.day()) == 5

    def answers() -> dict[str, int]:
        return {n.path: len(vault.questions(n.path)) for n in vault.store.notes()}

    before = answers()
    for old, new in (("a.md", "x.md"), ("b.md", "a.md"), ("x.md", "b.md"), ("c.md", "d.md")):
        git(vault.up, "mv", old, new)
    assert vault.day() == []
    git(vault.up, "mv", "a.md", "c.md")
    git(vault.up, "mv", "twins.md", "moved.md")
    assert vault.day() == []
    assert sorted(answers().values()) == sorted(before.values())
    vault.write("moved.md", f"# New\n\n{twin}# Two\n\n{twin}")
    assert vault.day() == [] and len(vault.questions("moved.md")) == 2


def test_an_edited_card_waits_for_new_questions(vault: Vault) -> None:
    vault.day()
    vault.write("b.md", note("gamma") + "one more line\n")
    vault.go(on=False)
    assert vault.questions("b.md") == [] and len(vault.questions("b.md", "stale")) == 1
    assert vault.day() == ["gamma"] and len(vault.questions("b.md")) == 1


def test_an_ignored_note_leaves_no_text_and_is_paid_for_again(vault: Vault) -> None:
    vault.day()
    vault.write(".recholl-ignore", "b.md\n")
    assert vault.day() == []
    assert [q.prompt for q in vault.questions("b.md", "retired")] == [""]
    vault.write(".recholl-ignore", "")
    assert vault.day() == ["gamma"]


def test_accept3_at_the_limit_one_notice_and_no_more_calls_that_month(vault: Vault) -> None:
    # One card costs $0.0011 and is estimated at about $0.0084.
    vault.store.add(UsageRow(datetime.now(UTC).date(), "check", "m", 0, 0, Decimal("1.7900")))
    first = vault.day()
    assert first and len(first) < 3
    for _ in range(3):
        assert vault.day() == []
    vault.write("b.md", note("tiny"))
    assert vault.day() == []
    (notice,) = vault.store.notices()
    assert notice.kind == "background_paused:2"
    guard = GuardedAdapter(vault.model, vault.store, Decimal(2))
    assert guard.complete(GRADE).text  # the last 10 % is for grading
    assert len(vault.store.notices()) == 1
    vault.store._run("DELETE FROM ai_usage")  # even if a call would fit now
    assert vault.day() == []
    assert len(vault.day(budget="3")) == 3 - len(first)  # the owner raised the limit


def test_the_owner_hears_about_a_raised_limit_too(vault: Vault) -> None:
    for budget in ("0", "0", "0.001"):
        assert vault.day(budget=budget) == []
    assert ["$0.00" in n.text for n in vault.store.notices()] == [True, True]


def test_a_new_month_ends_the_pause(vault: Vault, monkeypatch: pytest.MonkeyPatch) -> None:
    assert vault.day(budget="0") == [] and len(vault.store.notices()) == 1
    later = datetime.now(UTC).date() + timedelta(days=40)
    monkeypatch.setattr(server, "utc_today", lambda: later)
    monkeypatch.setattr("recholl.ai.guard.utc_today", lambda: later)
    vault.store.set_sync_value(server.PAUSED, f"{datetime.now(UTC):%Y-%m} 2")
    assert len(vault.day()) == 3


def test_grading_stops_at_the_whole_budget_and_the_rest_at_90_percent() -> None:
    store, model = SqliteStore(":memory:"), Writer()
    store.add(UsageRow(datetime.now(UTC).date(), "check", "m", 0, 0, Decimal("0.95")))
    guard = GuardedAdapter(model, store, Decimal(1))
    for purpose in ("generate", "check"):
        with pytest.raises(BudgetExceeded):
            guard.complete(Request("s", "u", 400, purpose=purpose))
    guard.complete(GRADE)
    store.add(UsageRow(datetime.now(UTC).date(), "grade", "m", 0, 0, Decimal("0.05")))
    with pytest.raises(BudgetExceeded):
        guard.complete(GRADE)
    assert [n.kind for n in store.notices()] == ["background_paused:1", "budget_exceeded"]


@pytest.mark.parametrize("failure", ["not JSON", AiError("ReadTimeout"), AiError("no", (9, 9))])
def test_a_failing_card_blocks_no_one_and_is_given_up(vault: Vault, failure) -> None:
    vault.model.replies["alpha"] = failure
    tries = 2 if isinstance(failure, str) else 1
    assert vault.day() == ["alpha"] * tries + ["beta", "gamma"]
    for i, name in enumerate(["new", "newer", "newest"]):
        vault.write(f"{name}.md", note(name))
        assert vault.day() == [name] + ["alpha"] * (tries if i < 2 else 0)
    (notice,) = vault.store.notices()
    assert notice.kind.startswith("generate_failed") and "a.md › Alpha" in notice.text
    git(vault.up, "mv", "a.md", "c.md")
    assert vault.day() == []  # a rename doesn't start it again
    vault.model.replies.clear()
    vault.write("c.md", note("alpha", "beta").replace("alpha", "alpha new", 1))
    assert vault.day() == ["alpha"]


def test_an_outage_stops_after_two_cards_and_counts_against_none(vault: Vault) -> None:
    vault.model.replies["*"] = AiError("no connection")
    for _ in range(4):
        assert len(vault.day()) == 2 and vault.run.stopped
    assert vault.store.notices() == []


def test_the_only_card_left_is_given_up_too(vault: Vault, monkeypatch) -> None:
    """Nothing else answers, so it can't be told from an outage: it gets more days."""
    vault.model.replies["alpha"] = AiError("ReadTimeout")
    vault.day()
    assert [len(vault.day()) for _ in range(9)] == [1] * SILENT_TRIES + [0, 0]
    assert "a.md › Alpha" in vault.store.notices()[0].text
    vault.write("c.md", note("omega"))
    vault.model.replies["omega"] = "not JSON"
    later = datetime.now(UTC).date()
    for i in range(3):  # a second one in the same month is announced as well
        monkeypatch.setattr(server, "utc_today", lambda i=i: later.replace(day=i + 1))
        vault.day()
    assert len(vault.store.notices()) == 2


def test_only_failures_in_a_row_end_the_run(vault: Vault) -> None:
    vault.write("a.md", note("bad1", "good1", "bad2", "good2", "bad3"))
    for name in ("bad1", "bad2", "bad3"):
        vault.model.replies[name] = AiError("ReadTimeout")
    assert len(vault.day()) == 6 and not vault.run.stopped
    names = [f"word{i}" for i in range(9)]
    vault.write("a.md", note(*names))
    vault.model.replies |= {n: "not JSON" for n in names if n != "word4"}
    assert set(names) <= set(vault.day()) and not vault.run.stopped


def test_five_unusable_cards_in_a_row_end_the_run(vault: Vault) -> None:
    vault.write("c.md", note(*(f"word{i}" for i in range(6))))
    vault.model.replies["*"] = "not JSON"
    assert len(set(vault.day())) == 5 and vault.run.stopped


def test_a_card_that_teaches_nothing_is_asked_about_once(vault: Vault) -> None:
    vault.model.replies["gamma"] = '{"questions": []}'
    assert "gamma" in vault.day()
    git(vault.up, "mv", "b.md", "c.md")
    assert vault.day() == [] and vault.store.notices() == []


def test_a_card_with_an_open_issue_gets_no_questions(vault: Vault) -> None:
    vault.go(on=False)
    row = NoteIssueRow(None, "a.md", 3, words(160, "alpha"), "fact", "x", "open")
    row = vault.store.save_note_issue(row)
    assert vault.day() == ["beta", "gamma"]


def test_a_card_waits_for_the_check_of_its_note(vault: Vault) -> None:
    vault.go(on=False)
    a, b = (vault.store.note_by_path(p) for p in ("a.md", "b.md"))
    assert vault.day(wait_for_check=True) == []
    vault.store.save_note_check(NoteCheckRow("a.md", "0" * 64, "0" * 40))  # an older text
    assert vault.day(wait_for_check=True) == []
    vault.store.save_note_check(NoteCheckRow("a.md", a.content_hash, "0" * 40))
    assert vault.day(wait_for_check=True) == ["alpha", "beta"]
    gave_up = {"b.md": [b.content_hash, TRIES]}
    vault.store.set_sync_value(server.CHECK_FAILED, json.dumps(gave_up))
    assert vault.day(wait_for_check=True) == ["gamma"]


def test_the_agents_fresh_questions_win_and_their_cards_are_not_paid_for(vault: Vault) -> None:
    vault.go(on=False)
    alpha, _ = vault.cards("a.md")
    vault.agent_writes("a.md", alpha)
    assert vault.day() == ["beta", "gamma"]
    (gamma,) = vault.cards("b.md")
    vault.agent_writes("b.md", gamma)
    assert vault.day() == []
    assert [q.origin for q in vault.questions("b.md")] == ["repo"]
    (vault.up / layout.data_path(layout.QUESTIONS, "b.md")).unlink()
    assert vault.day() == []  # the server's question is used again
    assert [q.origin for q in vault.questions("b.md")] == ["server"]


def test_the_same_question_from_both_is_kept_apart(vault: Vault) -> None:
    """The agent's version is for an older text, the server's for the current one."""
    vault.day()
    (gamma,), (mine,) = vault.cards("b.md"), vault.questions("b.md")
    old = type(gamma)(**{**vars(gamma), "content_hash": "0" * 64})
    vault.agent_writes("b.md", old, prompt=mine.prompt)
    for _ in range(2):
        assert vault.day() == [] and vault.questions("b.md") == [mine]


def test_daily_timing_writes_the_soonest_needed_first(vault: Vault) -> None:
    vault.store.set_setting("questions_per_day", "1")
    vault.go(on=False)
    now = datetime.now(UTC)
    for path, days in (("a.md", 30), ("b.md", 0)):
        card, due = vault.cards(path)[-1], (now + timedelta(days=days)).isoformat()
        vault.store.save_review_state(
            ReviewState(card.id, due, 1.0, 5.0, 1, 0, last_review=now.isoformat())
        )
    assert [vault.day(timing="daily") for _ in range(4)] == [["gamma"], ["alpha"], ["beta"], []]


def test_a_card_changed_during_its_call(vault: Vault) -> None:
    vault.go(on=False)

    def edit() -> None:
        vault.model.during = lambda: None
        vault.write("a.md", note("delta", "beta"))
        vault.go(on=False)

    vault.model.during = edit
    assert vault.day() == ["alpha", "beta", "gamma"]
    assert len(vault.questions()) == 1  # nothing asked about the old text
    assert vault.day() == ["delta"]
    vault.write("a.md", note("alpha", "beta"))
    assert vault.day() == []  # it was paid for, so it was kept


def test_a_note_ignored_during_its_call_keeps_nothing(vault: Vault) -> None:
    vault.go(on=False)

    def ignore() -> None:
        vault.write(".recholl-ignore", "*.md\n")
        vault.go(on=False)

    vault.model.during = ignore
    assert vault.day() == ["alpha"] and vault.store.questions(1) == []


def test_a_stopping_server_makes_no_calls(vault: Vault) -> None:
    assert vault.day(stopping=lambda: True) == [] and vault.run.stopped


# --- the switch and `serve` ---


def test_the_switch() -> None:
    assert (generation_mode({}), generation_timing({})) == ("local_agent", "batch_on_pull")
    assert generation_mode({"GENERATION_MODE": " Server_API "}) == "server_api"
    for read, name in ((generation_mode, "GENERATION_MODE"), (generation_timing, "GENERATION_T")):
        with pytest.raises(ValueError, match=name):
            read({"GENERATION_MODE": "both", "GENERATION_TIMING": "hourly"})


@pytest.mark.parametrize(
    "env", [{"GENERATION_MODE": "server_api"}, {"GENERATION_MODE": "x"}, {"GENERATION_TIMING": "x"}]
)
def test_serve_refuses_a_bad_switch_or_a_missing_key(monkeypatch, capsys, env) -> None:
    for name in ("TELEGRAM_BOT_TOKEN", "AI_API_KEY", "AI_PROVIDER", "GENERATION_MODE"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    assert serve.main("127.0.0.1", 0) == 2
    assert next(iter(env)) in capsys.readouterr().err


def test_generation_comes_after_the_reminder_and_the_check(serving, monkeypatch) -> None:  # noqa: F811
    monkeypatch.setenv("GENERATION_MODE", "server_api")
    s: Server = serving(on=True, model=Writer())
    sent = []
    s.model.during = lambda: sent.append((len(s.session.calls), s.rows("check")))
    s.day()
    assert sent and all(messages > 0 and checks == 2 for messages, checks in sent)
    monkeypatch.setenv("GENERATION_MODE", "local_agent")
    s.vault.write("new.md", note("omega"))
    s.start()
    before = s.rows("generate")
    s.day()
    assert s.rows("generate") == before and s.rows("check") == 4
    assert len(s.store.questions(s.store.note_by_path("a.md").id)) == before  # still in use


def test_the_job_follows_the_settings_and_the_check(serving, monkeypatch) -> None:  # noqa: F811
    monkeypatch.setenv("GENERATION_MODE", "server_api")
    monkeypatch.setenv("GENERATION_TIMING", "daily")
    s: Server = serving(on=True, model=Writer())
    s.store.set_setting("questions_per_day", "1")
    real = s.model.complete

    def no_check(request: Request) -> Completion:
        if request.purpose == "check":
            raise AiError("ReadTimeout")
        return real(request)

    s.model.complete = no_check
    s.day()
    assert s.model.asked == []  # not checked yet
    s.model.complete = real
    s.day()
    assert len(s.model.asked) == 1  # one card a day
    s.stopping.set()
    s.day()
    assert len(s.model.asked) == 1


def test_generation_holds_up_neither_the_ticks_nor_the_issue_message(serving, monkeypatch) -> None:  # noqa: F811
    monkeypatch.setenv("GENERATION_MODE", "server_api")
    s: Server = serving(on=True, model=Writer())
    commit_all(s.vault.up)
    in_call, go_on = threading.Event(), threading.Event()
    s.model.during = lambda: (in_call.set(), go_on.wait(20))

    async def go() -> int:
        await asyncio.wait_for(s.job.tick(), 15)
        assert await asyncio.to_thread(in_call.wait, 15)
        row = NoteIssueRow(None, "a.md", 1, "quote", "typo", "better", "open")
        s.store.save_note_issue(row)
        before = len(s.session.calls)
        await asyncio.wait_for(s.job.tick(), 15)
        assert s.job.working()
        go_on.set()
        await s.job._background
        return len(s.session.calls) - before

    try:
        assert asyncio.run(go()) == 1
    finally:
        go_on.set()


def test_generation_waits_for_a_slow_sync(serving, monkeypatch) -> None:  # noqa: F811
    monkeypatch.setattr("recholl.bot.reminder.SYNC_WAIT", 0.01)
    s: Server = serving(on=False, model=Writer())
    order = []
    s.job.sync = lambda: (time.sleep(0.3), order.append("sync"))
    s.job.generate = lambda: order.append("generate")
    s.day()
    assert order == ["sync", "generate"]


def test_a_failed_check_does_not_stop_generation(serving, monkeypatch) -> None:  # noqa: F811
    monkeypatch.setenv("GENERATION_MODE", "server_api")
    s: Server = serving(on=False, model=Writer())
    s.job.check = lambda: 1 / 0
    s.day()
    assert s.rows("generate") > 0


def test_questions_from_before_version_4_belong_to_the_repo(tmp_path: Path) -> None:
    db = sqlite3.connect(tmp_path / "old.sqlite3")
    for number, sql in migrations()[:3]:
        for statement in _statements(sql):
            db.execute(statement)
        db.execute(f"PRAGMA user_version = {number}")
    db.execute("INSERT INTO note (id, path, status) VALUES (1, 'a.md', 'active')")
    values = ("q", 1, "[]", "choice", "p", "a", "e", "en", "agent", "c", "{}", "active")
    db.execute(
        "INSERT INTO question (id, note_id, card_ids, type, prompt, correct, explanation,"
        f" language, generated_by, source_commit, card_hashes, status) VALUES ({'?,' * 11}?)",
        values,
    )
    db.commit()
    db.close()
    (row,) = SqliteStore(tmp_path / "old.sqlite3").questions(1)
    assert (row.prompt, row.origin) == ("p", "repo")

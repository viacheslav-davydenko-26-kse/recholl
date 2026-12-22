"""M7d: `/issues` and its buttons, the message about new issues, and the check in `serve`."""

import asyncio
import json
import signal
import threading
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from aiogram import Bot
from aiogram.exceptions import TelegramNetworkError
from aiogram.methods import AnswerCallbackQuery, EditMessageReplyMarkup, SendMessage
from gitrepo import commit_all, git
from test_bot import OWNER, STRANGER, TOKEN, Chatting, FakeSession
from test_check_import import BAD, NOTE, Checked
from test_reminder import Clock, set_up
from test_serve import PollingSession
from test_srs import seed_store

from recholl import serve
from recholl.ai.adapter import AiError, Completion, Request
from recholl.ai.guard import GuardedAdapter
from recholl.bot.issues import PAGE
from recholl.bot.reminder import Reminder
from recholl.check import server
from recholl.check.config import check_note_errors
from recholl.serve import check_job, generate_job, sync_job
from recholl.srs.day import build_day
from recholl.store.protocol import NoteIssueRow
from recholl.store.sqlite import SqliteStore, data_dir


class Finds:
    """A model that quotes `quote` whenever the note has it."""

    model = "claude-haiku-5-5"

    def __init__(self, quote: str = BAD) -> None:
        self.quote, self.calls = quote, 0

    def complete(self, request: Request) -> Completion:
        self.calls += 1
        found = [dict(line=1, quote=self.quote, kind="code", suggestion="close the quote")]
        issues = found if self.quote in request.user else []
        return Completion(json.dumps({"issues": issues}), 100, 10)


@pytest.fixture
def store(tmp_path: Path) -> SqliteStore:
    return seed_store(tmp_path / "db.sqlite3")


def add(store: SqliteStore, n: int = 1, path: str = "n0.md", **fields) -> None:
    for i in range(n):
        row = NoteIssueRow(None, path, i + 1, f"text {i}", "typo", f"better {i}", "open")
        store.save_note_issue(replace(row, **fields))


def statuses(store: SqliteStore) -> list[str]:
    return [i.status for i in store.note_issues()]


def data(markup) -> list[list[str]]:
    return [[b.callback_data for b in row] for row in markup.inline_keyboard] if markup else []


def press(chat: Chatting, message: SendMessage, wanted: str, **kwargs) -> list:
    """Tap a button of a message the bot sent, with that message's own buttons in the update."""
    build = chat._message

    def with_buttons(*args) -> dict:
        return build(*args) | {"reply_markup": message.reply_markup.model_dump(exclude_none=True)}

    chat._message = with_buttons
    try:
        return chat.tap(wanted, **kwargs)
    finally:
        chat._message = build


@pytest.mark.parametrize("lang", ["en", "uk"])
def test_issues_lists_them_in_pages_with_two_buttons_each(store: SqliteStore, lang: str) -> None:
    add(store, PAGE + 2)
    add(store, path="gone.md")  # not a note now
    chat = Chatting(store)
    (first,) = chat.say("/issues", lang=lang)
    assert str(PAGE + 2) in first.text and "n0.md" in first.text and "better 0" in first.text
    rows = data(first.reply_markup)
    assert rows[0] == ["in:1:1", "if:1:1"] and rows[-1] == [f"il:{PAGE}"] and len(rows) == PAGE + 1
    second = press(chat, first, f"il:{PAGE}")[-1]
    assert data(second.reply_markup) == [["in:6:1", "if:6:1"], ["in:7:2", "if:7:2"]]


def test_a_full_page_of_long_issues_fits_in_a_message(store: SqliteStore) -> None:
    long = "😀" * 3000
    add(store, PAGE + 1, quote=long, suggestion=long, reopened=True)
    (message,) = Chatting(store).say("/issues", lang="uk")
    assert len(message.text.encode("utf-16-le")) // 2 <= 4096


def test_each_button_changes_one_issue_and_can_be_undone(store: SqliteStore) -> None:
    add(store, 2)
    chat = Chatting(store)
    (message,) = chat.say("/issues")
    calls = press(chat, message, "in:1:1")
    assert statuses(store) == ["dismissed", "open"]
    (edit,) = [c for c in calls if isinstance(c, EditMessageReplyMarkup)]
    assert data(edit.reply_markup) == [["iu:1:1"], ["in:2:2", "if:2:2"]]
    calls = press(chat, message.model_copy(update={"reply_markup": edit.reply_markup}), "iu:1:1")
    assert statuses(store) == ["open", "open"]
    assert data(calls[-1].reply_markup) == data(message.reply_markup)
    press(chat, message, "in:1:1")
    calls = press(chat, message, "if:2:2")  # a quick second tap: still the old buttons
    assert statuses(store) == ["dismissed", "fixed"]
    assert data(calls[-1].reply_markup) == [["iu:1:1"], ["iu:2:2"]]
    press(chat, message, "if:1:1")  # from another message
    assert statuses(store) == ["dismissed", "fixed"]


def test_show_more_after_the_rest_was_decided(store: SqliteStore) -> None:
    add(store, PAGE + 1)
    chat = Chatting(store)
    (message,) = chat.say("/issues")
    chat.tap(f"in:{PAGE + 1}:1")
    assert "No more after these" in press(chat, message, f"il:{PAGE}")[-1].text


def test_a_stranger_can_do_nothing_and_an_old_button_says_so(store: SqliteStore) -> None:
    add(store)
    chat = Chatting(store)
    (message,) = chat.say("/issues")
    assert chat.say("/issues", user=STRANGER) == []
    press(chat, message, "in:1:1", user=STRANGER)
    assert statuses(store) == ["open"]
    store.delete_note_issues("n0.md")
    calls = press(chat, message, "in:1:1")
    assert "no longer" in next(c for c in calls if isinstance(c, AnswerCallbackQuery)).text


def test_the_empty_list_says_when_checking_is_off(store: SqliteStore) -> None:
    assert "CHECK_NOTE_ERRORS" in Chatting(store).say("/issues")[0].text


def test_accept4_a_card_is_back_after_the_not_an_error_button(store: SqliteStore) -> None:
    chat = Chatting(store)

    def picked() -> set[str]:
        days = (build_day(store, date(2026, 12, 22) + timedelta(days=n)) for n in range(8))
        return {c for d in days for p in d.quiz for c in p.question.card_ids}

    card = store.cards(store.note_by_path("n0.md").id)[0]
    assert card.id in picked()
    add(store, quote=card.text)
    assert card.id not in picked()
    (message,) = chat.say("/issues")
    press(chat, message, "in:1:1")
    assert card.id in picked()


# --- the check in `serve` ---


class Server:
    """Upstream repo, clone, store and bot; the jobs are built as `serve` builds them."""

    def __init__(self, vault: Checked, model: Finds) -> None:
        self.vault, self.store, self.model = vault, vault.store, model
        self.session, self.clock = FakeSession(), Clock()
        self.stopping = threading.Event()
        set_up(self.store, "09:00")
        self.start()

    def start(self) -> None:
        guard = GuardedAdapter(self.model, self.store, Decimal(2))
        on = check_note_errors()
        self.job = Reminder(
            self.store, Bot(TOKEN, session=self.session), OWNER, self.clock,
            sync_job(self.store), check_job(self.store, guard, self.stopping), tell_issues=on,
            generate=generate_job(self.store, guard, self.stopping),
        )  # fmt: skip

    def day(self) -> list[str]:
        """One due reminder, the check after it and the next tick; the texts sent."""
        if git(self.vault.up, "status", "--porcelain").strip():
            commit_all(self.vault.up)
        before = len(self.session.calls)

        async def go() -> None:
            await self.job.tick()
            if self.job._background:
                await self.job._background
            self.clock.now += timedelta(minutes=1)
            await self.job.tick()

        asyncio.run(go())
        self.clock.now += timedelta(days=1)
        return [c.text for c in self.session.calls[before:] if isinstance(c, SendMessage)]

    def rows(self, purpose: str = "check") -> int:
        return sum(row.purpose == purpose for row in self.store.usage_rows())


@pytest.fixture
def serving(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    vault = Checked(tmp_path)
    vault.write("a.md", NOTE)
    monkeypatch.setenv("NOTES_REPO_URL", str(vault.up))
    monkeypatch.setenv("NOTES_DIR", str(vault.cfg.notes_dir))

    def make(on: bool, model: Finds | None = None) -> Server:
        monkeypatch.setenv("CHECK_NOTE_ERRORS", "on" if on else "")
        return Server(vault, model or Finds())

    return make


@pytest.mark.parametrize("mode", ["", "server_api"])
def test_accept2_switch_off_means_no_check_no_import_no_message(serving, monkeypatch, mode) -> None:
    """Also with generation on (M8a): only `generate` calls, and none in the default mode."""
    monkeypatch.setenv("GENERATION_MODE", mode)
    s = serving(on=False)
    s.vault.report((BAD, "open"))
    texts = s.day()
    assert (s.rows(), s.store.note_issues()) == (0, [])
    assert (s.rows("generate") > 0) is (mode == "server_api")
    assert s.model.calls == s.rows("generate")
    assert texts and not any("a.md, line" in text for text in texts)
    assert not (data_dir() / "reports").exists()


def test_the_check_runs_after_the_reminder_and_tells_once(serving) -> None:
    s = serving(on=True)
    texts = s.day()
    assert (s.model.calls, s.rows()) == (2, 2)
    assert "1 new" in texts[-1] and "a.md, line 4" in texts[-1] and "1 new" not in texts[0]
    assert "Line 4" in (data_dir() / "reports" / "note-issues.md").read_text(encoding="utf-8")
    assert git(s.vault.cfg.notes_dir, "status", "--porcelain").strip() == ""
    s.start()  # a restart, and nothing changed in the notes
    assert not any("new" in text and "a.md, line" in text for text in s.day())
    assert s.model.calls == 2


def test_a_failed_message_is_sent_on_the_next_tick(serving) -> None:
    s = serving(on=True)
    s.day()
    row = s.store.note_issues()[0]
    s.store.save_note_issue(replace(row, notified_at=None))
    s.clock.now -= timedelta(days=1)  # today was sent already: only the issues are left
    s.session.fail = TelegramNetworkError(method=None, message="down")
    asyncio.run(s.job.tick())
    assert s.store.note_issues()[0].notified_at is None
    s.session.fail = None
    asyncio.run(s.job.tick())
    assert s.store.note_issues()[0].notified_at


def test_fixed_twice_is_not_asked_about_again(serving) -> None:
    s = serving(on=True)
    s.day()
    chat = Chatting(s.store)
    for commit, expected in enumerate(["open", "fixed", "fixed"]):
        chat.tap("if:1:1")
        assert statuses(s.store) == ["fixed"]
        s.vault.write("other.md", f"# Other {commit}\n\nunrelated\n")
        texts = s.day()
        assert statuses(s.store) == [expected]
        assert any("still there" in text for text in texts) is (expected == "open")


def test_the_second_fixed_holds_though_the_agents_report_still_lists_it(serving) -> None:
    s = serving(on=True)
    s.vault.report((BAD, "open"))
    s.day()
    assert s.model.calls == 0  # the agent checked this version
    for commit, expected in enumerate(["open", "fixed", "fixed"]):
        Chatting(s.store).tap("if:1:1")
        s.vault.write("other.txt", str(commit))
        s.day()
        assert statuses(s.store) == [expected]


def test_a_stopping_server_makes_no_more_calls(serving) -> None:
    s = serving(on=True)
    s.stopping.set()
    s.day()
    assert s.model.calls == 0 and s.store.note_checks() == []


def test_a_sync_during_the_check_stops_it_and_stores_nothing_old(serving) -> None:
    s = serving(on=True)
    s.vault.write("b.md", NOTE.replace("fruits", "nuts"))
    s.vault.go()
    inner = s.model.complete

    def complete(request: Request) -> Completion:
        s.store.set_sync_value(server.LAST_COMMIT, "f" * 40)
        return inner(request)

    s.model.complete = complete
    run = server.check_changed_notes(s.store, s.vault.cfg.notes_dir, s.model)
    assert s.model.calls == 1 and run.problems and s.store.note_issues() == []
    assert server.check_changed_notes(s.store, s.vault.cfg.notes_dir, s.model) is None
    assert s.model.calls == 1  # not the synced commit: nothing is paid for


def test_a_dismissal_during_the_check_is_kept(serving) -> None:
    s = serving(on=True)
    s.day()
    s.vault.write("a.md", NOTE + "more\n")
    s.vault.go()
    inner = s.model.complete

    def complete(request: Request) -> Completion:
        Chatting(s.store).tap("in:1:1")
        return inner(request)

    s.model.complete = complete
    server.check_changed_notes(s.store, s.vault.cfg.notes_dir, s.model)
    assert statuses(s.store) == ["dismissed"]


def test_an_ignored_note_leaves_the_server_report_too(serving) -> None:
    s = serving(on=True)
    s.day()
    report = data_dir() / "reports" / "note-issues.json"
    assert "banana" in report.read_text(encoding="utf-8")
    s.vault.write(".recholl-ignore", "a.md\n")
    commit_all(s.vault.up)
    sync_job(s.store)()
    assert "banana" not in report.read_text(encoding="utf-8")


class Fails(Finds):
    """Raises or answers nonsense for the notes with `word` in them."""

    def __init__(self, word: str, reply: Exception | str) -> None:
        super().__init__()
        self.word, self.reply = word, reply

    def complete(self, request: Request) -> Completion:
        if self.word not in request.user:
            return super().complete(request)
        self.calls += 1
        if isinstance(self.reply, Exception):
            raise self.reply
        return Completion(self.reply, 100, 10)


@pytest.mark.parametrize("failure", [AiError("ReadTimeout"), "not JSON"], ids=["none", "bad"])
def test_one_bad_note_does_not_stop_the_others_and_is_given_up(serving, failure) -> None:
    s = serving(on=True, model=Fails("fruits", failure))
    for name in "bcde":  # a new note every day, so that something else is checked too
        s.vault.write(f"{name}.md", NOTE.replace("fruits", f"nuts{name}"))
        s.day()
    assert [c.note_path for c in s.store.note_checks()] == ["b.md", "c.md", "d.md", "e.md"]
    per_day = 1 if isinstance(failure, AiError) else 2
    assert s.model.calls == 4 * 2 + 3 * per_day  # not on the fourth day
    (notice,) = s.store.notices()
    assert "a.md" in notice.text
    s.vault.write("a.md", NOTE.replace("fruits", "plums"))
    s.day()
    assert "a.md" in [c.note_path for c in s.store.note_checks()]


def test_an_outage_stops_after_two_notes_and_counts_against_none(serving) -> None:
    s = serving(on=True, model=Fails("", AiError("no connection")))
    for name in "bc":
        s.vault.write(f"{name}.md", NOTE.replace("fruits", name))
    for day in range(1, 5):
        s.day()
        assert s.model.calls == 2 * day
    assert s.store.notices() == []


def test_the_only_changed_note_is_given_up_too(serving) -> None:
    s = serving(on=True, model=Fails("fruits", AiError("ReadTimeout")))
    for _ in range(server.SILENT_TRIES + 2):
        s.day()
    assert s.model.calls == server.SILENT_TRIES
    assert "a.md" in s.store.notices()[0].text


def test_serve_runs_the_check_and_stops_it_on_a_signal(serving) -> None:
    s = serving(on=True)
    set_up(s.store, f"{datetime.now(UTC):%H:%M}", "UTC")
    in_call, go_on = threading.Event(), threading.Event()
    inner = s.model.complete

    def complete(request: Request) -> Completion:
        in_call.set()
        go_on.wait(20)
        return inner(request)

    s.model.complete = complete
    commit_all(s.vault.up)

    async def go() -> int:
        api = serve.build_server(s.store, "127.0.0.1", 0)
        bot, guard = (
            Bot(TOKEN, session=PollingSession()),
            GuardedAdapter(s.model, s.store, Decimal(2)),
        )
        real = serve.build_scheduler

        def now_and_every_minute(reminder: Reminder):
            asyncio.get_running_loop().create_task(reminder.tick())
            assert reminder.tell_issues
            return real(reminder)

        serve.build_scheduler = now_and_every_minute
        try:
            task = asyncio.create_task(
                serve.run(api, s.store, bot, OWNER, sync_job(s.store), guard)
            )
            assert await asyncio.to_thread(in_call.wait, 20)
            signal.raise_signal(signal.SIGTERM)
            code = await asyncio.wait_for(task, timeout=20)
        finally:
            serve.build_scheduler = real
            go_on.set()
        return code

    assert asyncio.run(go()) == 0
    assert (s.model.calls, s.rows()) == (1, 1)  # the call was recorded, and no second one made

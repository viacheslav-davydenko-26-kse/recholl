"""M5b: AI grading of open answers, with a fake provider behind the real budget guard."""

import asyncio
import json
import re
import threading
from dataclasses import replace
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from aiogram.methods import AnswerCallbackQuery, EditMessageReplyMarkup
from aiogram.types import Update
from test_api import AUTH, add_token, client
from test_bot import Chatting, texts
from test_bot_quiz import begin, buttons, finish
from test_reminder import Clock, reminder, sent, set_up
from test_srs import DAY1, MORNING, seed_store

from recholl import daily, quiz, serve
from recholl.ai.adapter import AiError, BudgetExceeded, Completion, Request
from recholl.ai.guard import GuardedAdapter
from recholl.ai.pricing import DEFAULT_MODEL
from recholl.i18n import MESSAGES
from recholl.store.sqlite import SqliteStore

EN = MESSAGES["en"]
LOCAL = {
    "AI_PROVIDER": "openai_compat",
    "AI_BASE_URL": "http://localhost:11434/v1",
    "AI_MODEL": "llama",
}


class FakeProvider:
    """Counts the calls that would be paid."""

    model = DEFAULT_MODEL

    def __init__(self, score: float = 0.5) -> None:
        self.score = score
        self.requests: list[Request] = []
        self.fail = 0  # how many of the next calls fail
        self.gate: threading.Event | None = None
        self.called = threading.Event()
        self.during = lambda: None  # what else happens while the first call runs

    def complete(self, request: Request) -> Completion:
        self.requests.append(request)
        self.called.set()
        if len(self.requests) == 1:
            self.during()
        if self.gate:
            assert self.gate.wait(10)
        if self.fail:
            self.fail -= 1
            raise AiError("HTTP 503")
        return Completion(json.dumps({"score": self.score, "feedback": "Half <right>."}), 100, 20)


@pytest.fixture
def store(tmp_path: Path) -> SqliteStore:
    return seed_store(tmp_path / "db.sqlite3")


@pytest.fixture
def provider() -> FakeProvider:
    return FakeProvider()


def chatting(store: SqliteStore, provider: FakeProvider, budget: str = "2") -> Chatting:
    return Chatting(store, adapter=GuardedAdapter(provider, store, Decimal(budget)))


def to_submit(chat: Chatting) -> tuple[int, str]:
    quiz_id, calls = begin(chat)
    calls, _ = finish(chat, calls)
    return quiz_id, buttons(calls)[0].callback_data


def open_rows(store: SqliteStore, quiz_id: int) -> list:
    return [a for a in store.answers(quiz_id) if a.graded_by != "choice"]


def reps(store: SqliteStore) -> int:
    return sum(r[0] for r in store._rows("SELECT reps FROM review_state"))


def test_submit_grades_the_open_answers_once(store: SqliteStore, provider: FakeProvider) -> None:
    chat = chatting(store, provider)
    quiz_id, submit = to_submit(chat)
    assert provider.requests == []  # nothing is paid for before the submit
    read = {c for c, n in store._rows("SELECT card_id, reps FROM review_state") if n}
    graded = [store.question(a.question_id) for a in open_rows(store, quiz_id)]
    before, expected = reps(store), sum(q.card_ids[0] in read for q in graded)
    said = texts(chat.tap(submit))
    assert EN["quiz_grading"] in said and said[-1].count("Score: 50%") == 2
    assert "Half &lt;right&gt;." in said[-1]
    rows = open_rows(store, quiz_id)
    assert [(a.score, a.feedback, a.graded_by) for a in rows] == [
        (0.5, "Half <right>.", DEFAULT_MODEL)
    ] * 2
    assert reps(store) == before + expected
    for data in (submit, f"qg:{quiz_id}", f"qs:{quiz_id}"):
        chat.tap(data)
    assert len(provider.requests) == len(store.usage_rows()) == 2
    assert reps(store) == before + expected and open_rows(store, quiz_id) == rows


def test_two_gradings_at_once_pay_once(store: SqliteStore, provider: FakeProvider) -> None:
    quiz_id, _ = to_submit(Chatting(store))
    quiz.submit(store, quiz_id)
    provider.gate, got = threading.Event(), []
    args = (store, provider, quiz_id, lambda: MORNING)
    first = threading.Thread(target=lambda: got.append(quiz.grade_pending(*args)))
    first.start()
    assert provider.called.wait(5)
    assert quiz.grade_pending(*args) == quiz.Grading(failure="busy")
    provider.gate.set()
    first.join()
    assert len(got[0].graded) == 2 and len(provider.requests) == 2
    assert quiz.grade_pending(*args) == quiz.Grading()


def test_budget_used_up_keeps_the_answers_and_says_so(
    store: SqliteStore, provider: FakeProvider
) -> None:
    chat = chatting(store, provider, budget="0")
    quiz_id, submit = to_submit(chat)
    calls = chat.tap(submit)
    assert texts(calls)[-1] == EN["quiz_grade_budget"]
    assert buttons(calls)[0].callback_data == f"qg:{quiz_id}"
    assert provider.requests == [] and len(store.unsent_notices()) == 1
    assert [a.score for a in open_rows(store, quiz_id)] == [None, None]
    richer = chatting(store, provider)  # next month, or a higher limit
    assert "Score: 50%" in texts(richer.tap(f"qg:{quiz_id}"))[-1]
    assert [a.score for a in open_rows(store, quiz_id)] == [0.5, 0.5]


def test_a_failed_call_can_be_repeated_for_what_is_missing(
    store: SqliteStore, provider: FakeProvider
) -> None:
    chat = chatting(store, provider)
    quiz_id, submit = to_submit(chat)
    provider.fail = 1
    calls = chat.tap(submit)
    assert texts(calls)[-1] == EN["quiz_grade_error"]
    assert sorted(a.score or 0 for a in open_rows(store, quiz_id)) == [0, 0.5]
    again = chat.tap(f"qs:{quiz_id}")  # the results offer it too
    assert buttons(again)[0].callback_data == f"qg:{quiz_id}"
    chat.tap(f"qg:{quiz_id}")
    assert len(provider.requests) == 3
    assert [a.score for a in open_rows(store, quiz_id)] == [0.5, 0.5]


def test_an_unexpected_error_is_told_too(store: SqliteStore, provider: FakeProvider) -> None:
    chat = chatting(store, provider)
    quiz_id, submit = to_submit(chat)
    question = store.question(open_rows(store, quiz_id)[0].question_id)
    store.save_question(replace(question, rubric='[{"broken": 1}]'))
    said = texts(chat.tap(submit))
    assert said[-1] == EN["quiz_grade_error"] and said[-2].count("Score: 50%") == 1


def test_an_ignored_notes_question_is_not_sent_to_the_ai(
    store: SqliteStore, provider: FakeProvider
) -> None:
    chat = chatting(store, provider)
    quiz_id, submit = to_submit(chat)
    wiped = store.question(open_rows(store, quiz_id)[0].question_id)
    store.save_question(replace(wiped, prompt="", correct="", rubric=None, status="retired"))
    chat.tap(submit)
    assert len(provider.requests) == 1
    assert [a.score for a in open_rows(store, quiz_id)] == [None, 0.5]


def test_the_older_quiz_is_graded_after_the_new_one_has_begun(
    store: SqliteStore, provider: FakeProvider
) -> None:
    chat = chatting(store, provider)
    old, _ = to_submit(chat)  # all answered, never submitted
    _, calls = begin(chat, DAY1 + timedelta(days=1))
    said = texts(calls)
    question = next(i for i, s in enumerate(said) if "Question 1 of 10" in s)
    assert said[0] == EN["quiz_old_closed"] and said.index(EN["quiz_grading"]) > question
    assert "Grades for 07.12.2026" in said[-1]
    assert [a.score for a in open_rows(store, old)] == [0.5, 0.5]


def test_grading_does_not_freeze_the_bot_or_the_reminder(
    store: SqliteStore, provider: FakeProvider
) -> None:
    chat = chatting(store, provider)
    quiz_id, submit = to_submit(chat)
    provider.gate = threading.Event()
    set_up(store, "09:00")
    job, session = reminder(store, Clock(MORNING + timedelta(days=1)))

    def update(payload: dict) -> Update:
        return Update.model_validate({"update_id": 1} | payload)

    user = {"id": 111222333, "is_bot": False, "first_name": "x"}
    message = chat._message("/settings", user["id"], user["id"], "private", "en")
    tap = {"id": "1", "chat_instance": "1", "data": submit, "from": user, "message": message}

    async def go() -> None:
        grading = asyncio.create_task(
            chat.dp.feed_update(chat.bot, update({"callback_query": tap}))
        )
        while not provider.requests:
            await asyncio.sleep(0.01)
        await asyncio.wait_for(chat.dp.feed_update(chat.bot, update({"message": message})), 2)
        assert EN["change"] in texts(chat.session.calls)[-1]
        await asyncio.wait_for(job.tick(), 2)
        assert sent(session) and not grading.done()
        provider.gate.set()
        await grading

    asyncio.run(go())
    assert "Score: 50%" in texts(chat.session.calls)[-1]


@pytest.mark.parametrize(
    ("env", "has_ai"),
    [
        ({}, False),
        ({"AI_API_KEY": "k" * 20}, True),
        (LOCAL | {"AI_PRICE_IN_PER_MTOK": "0", "AI_PRICE_OUT_PER_MTOK": "0"}, True),
        ({"AI_PROVIDER": "openai_compat"}, False),
    ],
)
def test_serve_uses_the_ai_only_when_it_is_set_up(
    monkeypatch: pytest.MonkeyPatch, env: dict[str, str], has_ai: bool
) -> None:
    seen = []

    async def run(*args, **kwargs) -> int:
        seen.append(args[-1])
        return 0

    for name in ("AI_PROVIDER", "AI_API_KEY", "AI_BASE_URL", "TELEGRAM_BOT_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(serve, "run", run)
    assert serve.main("127.0.0.1", 0) == 0
    assert isinstance(seen[0], GuardedAdapter) if has_ai else seen == [None]


def test_bad_ai_settings_stop_the_start(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.setenv("AI_MONTHLY_BUDGET_USD", "lots")
    assert serve.main("127.0.0.1", 0) == 2
    assert "AI_MONTHLY_BUDGET_USD" in capsys.readouterr().err
    monkeypatch.delenv("AI_MONTHLY_BUDGET_USD")
    for name, value in LOCAL.items():  # a model without a price could never be called
        monkeypatch.setenv(name, value)
    assert serve.main("127.0.0.1", 0) == 2
    assert "AI_PRICE_IN_PER_MTOK" in capsys.readouterr().err


def test_accept4_stats_equal_the_api(store: SqliteStore, provider: FakeProvider) -> None:
    chat = chatting(store, provider)
    assert EN["stats_none"] in texts(chat.say("/stats"))[0]
    _, submit = to_submit(chat)
    chat.tap(submit)
    add_token(store)
    api = client(store).get("/api/stats", headers=AUTH).json()
    shown = [int(n) for n in re.findall(r"[0-9]+", texts(chat.say("/stats"))[0])]
    assert shown == [
        api["cards_learned"],
        api["cards_total"],
        api["due_today"],
        api["answers_total"],
        round(api["accuracy"] * 100),
    ]
    assert api["answers_total"] == 10 and api["cards_learned"] == 2


@pytest.mark.parametrize("lost", ["answer", "results", "grading"])
def test_a_lost_message_does_not_stop_the_grading(
    store: SqliteStore, provider: FakeProvider, lost: str
) -> None:
    chat = chatting(store, provider)
    quiz_id, submit = to_submit(chat)
    chat.session.refuse = {
        "answer": lambda c: isinstance(c, AnswerCallbackQuery),
        "results": lambda c: "Results for" in (getattr(c, "text", None) or ""),
        "grading": lambda c: getattr(c, "text", None) == EN["quiz_grading"],
    }[lost]
    calls = chat.tap(submit)
    assert [a.score for a in open_rows(store, quiz_id)] == [0.5, 0.5]
    assert "Score: 50%" in texts(calls)[-1]
    chat.session.refuse = lambda c: False
    if lost == "results":
        way_back = next(c for c in calls if getattr(c, "text", "") == EN["quiz_results_failed"])
        data = way_back.reply_markup.inline_keyboard[0][0].callback_data
        assert "Results for" in texts(chat.tap(data))[0]
        assert not any(isinstance(c, EditMessageReplyMarkup) for c in calls)  # Submit stays
        assert "Results for" in texts(chat.tap(submit))[0]
    assert texts(chat.tap(submit)) == [] and len(provider.requests) == 2


def test_lost_results_of_the_older_quiz_stop_nothing(
    store: SqliteStore, provider: FakeProvider
) -> None:
    chat = chatting(store, provider)
    old, _ = to_submit(chat)
    day = DAY1 + timedelta(days=1)
    new = daily.get_or_create_session(store, day).row.quiz_id
    chat.session.refuse = lambda c: "Results for" in (getattr(c, "text", None) or "")
    calls = chat.tap(f"qs:{new}")
    said = texts(calls)
    assert EN["quiz_results_failed"] in said and any("Question 1 of 10" in s for s in said)
    assert [a.score for a in open_rows(store, old)] == [0.5, 0.5]


def test_the_budget_stops_the_round_at_the_first_refusal(store: SqliteStore) -> None:
    class Refusing(FakeProvider):
        def complete(self, request: Request) -> Completion:
            self.requests.append(request)
            raise BudgetExceeded("used up")

    provider = Refusing()
    quiz_id, _ = to_submit(Chatting(store))
    quiz.submit(store, quiz_id)
    done = quiz.grade_pending(store, provider, quiz_id, lambda: MORNING)
    assert done == quiz.Grading(failure="budget") and len(provider.requests) == 1


def test_a_note_ignored_during_the_grading(store: SqliteStore, provider: FakeProvider) -> None:
    """Both questions lose their text while the first one is at the AI."""
    chat = chatting(store, provider)
    quiz_id, submit = to_submit(chat)
    ids = [a.question_id for a in open_rows(store, quiz_id)]

    def ignore() -> None:
        for question_id in ids:
            question = store.question(question_id)
            store.save_question(replace(question, prompt="", correct="", rubric=None))

    provider.during = ignore
    said = "\n".join(texts(chat.tap(submit)))
    assert len(provider.requests) == 1 and "Half" not in said
    assert [(a.score, a.feedback or "") for a in open_rows(store, quiz_id)] == [
        (0.5, ""),
        (None, ""),
    ]

"""M6: the quiz, history and pages over HTTP, and the same quiz across the bot and the web."""

from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_api import AUTH, TOKEN, add_token
from test_bot import Chatting
from test_bot_quiz import begin, buttons, listed
from test_quiz_grading import FakeProvider
from test_srs import DAY1, MORNING, seed_store

from recholl import daily, quiz
from recholl.ai.guard import GuardedAdapter
from recholl.api import routes
from recholl.api.app import create_app
from recholl.api.web_auth import COOKIE
from recholl.bot.day import stats_text
from recholl.store.sqlite import SqliteStore


@pytest.fixture
def store(tmp_path: Path) -> SqliteStore:
    s = seed_store(tmp_path / "db.sqlite3")
    add_token(s)
    return s


def web(store: SqliteStore, adapter=None) -> TestClient:
    return TestClient(create_app(store, clock=lambda: MORNING, adapter=adapter), headers=AUTH)


def answer_all(api: TestClient, quiz_id: int) -> list[str]:
    """Answer every question left over HTTP; returns what was given."""
    given = []
    out = api.post(f"/api/quiz/{quiz_id}/start").json()["quiz"]
    while out["next"]:
        step = out["next"]
        text = step["options"][0] if step["type"] == "choice" else f"web answer {len(given)}"
        reply = api.post(
            f"/api/quiz/{quiz_id}/answer", json={"question_id": step["id"], "given": text}
        )
        assert reply.json()["result"] == "saved"
        given.append(text)
        out = reply.json()["quiz"]
    return given


def test_the_whole_day_over_http(store: SqliteStore) -> None:
    api = web(store)
    day = api.post("/api/today").json()
    assert day["stored"] and day["quiz_status"] == "new" and len(day["cards"]) == 2
    assert day["cards"][0]["html"] and day["quiz"][0]["prompt_html"]
    assert api.post(f"/api/days/{DAY1}/read").json() == {"status": "done"}
    assert api.post(f"/api/days/{DAY1}/read").json() == {"status": "already"}
    assert api.post("/api/days/2020-01-01/read").json() == {"status": "unknown"}

    quiz_id = day["quiz_id"]
    assert api.get(f"/api/quiz/{quiz_id}/results").status_code == 409  # answers stay hidden
    assert api.post(f"/api/quiz/{quiz_id}/submit").json()["result"] == "unfinished"
    given = answer_all(api, quiz_id)
    assert len(given) == 10
    assert [a.given for a in store.answers(quiz_id)] == given
    assert api.post(f"/api/quiz/{quiz_id}/submit").json() == {
        "result": "submitted",
        "grading": False,
    }
    assert api.post(f"/api/quiz/{quiz_id}/submit").json()["result"] == "already"

    results = api.get(f"/api/quiz/{quiz_id}/results").json()
    assert len(results["items"]) == 10 and results["choice_total"] == 8
    opened = [i for i in results["items"] if i["type"] == "open"]
    assert all(i["mark"] == "pending" and i["correct_html"] for i in opened)
    assert not results["can_grade"]  # no AI key: reference answers, no grading
    assert api.post(f"/api/quiz/{quiz_id}/grade").json() == {"status": "no_ai"}

    history = api.get("/api/history").json()["days"]
    assert [(d["quiz_id"], d["answered"], d["status"]) for d in history] == [
        (quiz_id, 10, "submitted")
    ]


def test_an_answer_twice_or_to_a_wrong_question(store: SqliteStore) -> None:
    api = web(store)
    quiz_id = api.post("/api/today").json()["quiz_id"]
    step = api.post(f"/api/quiz/{quiz_id}/start").json()["quiz"]["next"]
    body = {"question_id": step["id"], "given": (step["options"] or ["x"])[0]}
    assert api.post(f"/api/quiz/{quiz_id}/answer", json=body).json()["result"] == "saved"
    assert api.post(f"/api/quiz/{quiz_id}/answer", json=body).json()["result"] == "already"
    wrong = {"question_id": "nope", "given": "x"}
    assert api.post(f"/api/quiz/{quiz_id}/answer", json=wrong).json()["result"] == "changed"
    assert api.post(f"/api/quiz/{quiz_id}/answer", json=body | {"given": ""}).status_code == 422
    blank = body | {"given": " \n "}
    assert api.post(f"/api/quiz/{quiz_id}/answer", json=blank).status_code == 422
    assert api.get("/api/quiz/999").status_code == 404


def test_open_answers_are_graded_after_a_web_submit(store: SqliteStore) -> None:
    provider = FakeProvider(score=1.0)
    api = web(store, GuardedAdapter(provider, store, Decimal("2")))
    quiz_id = api.post("/api/today").json()["quiz_id"]
    answer_all(api, quiz_id)
    assert api.post(f"/api/quiz/{quiz_id}/submit").json() == {
        "result": "submitted",
        "grading": True,
    }
    results = api.get(f"/api/quiz/{quiz_id}/results").json()  # the test client waits for it
    opened = [i for i in results["items"] if i["type"] == "open"]
    assert [i["mark"] for i in opened] == ["right", "right"] and len(provider.requests) == 2
    assert not results["grading"] and not results["can_grade"]
    assert api.post(f"/api/quiz/{quiz_id}/grade").json() == {"status": "nothing"}


def test_texts_follow_the_owners_language(store: SqliteStore) -> None:
    api = web(store)
    assert api.get("/api/texts").json()["language"] == "en"
    store.set_setting("language", "uk")
    assert api.get("/api/texts").json()["language"] == "uk"


def test_pages_need_the_token_and_login_does_not(store: SqliteStore) -> None:
    def api(cookie: str | None = None) -> TestClient:
        return TestClient(
            create_app(store, clock=lambda: MORNING), cookies={COOKIE: cookie} if cookie else None
        )

    for page in ("/today", "/history"):
        denied = api().get(page)
        assert denied.status_code == 401 and "/web" in denied.text
        assert api("wrong").get(page).status_code == 401
        assert api(TOKEN).get(page).status_code == 200
        assert api().get(page, headers=AUTH).status_code == 200
    assert api().get("/login").status_code == 200
    assert api().get("/static/app.js").status_code == 200
    assert api(TOKEN).get("/api/today").status_code == 200


def test_accept2_started_in_the_bot_and_finished_on_the_web(store: SqliteStore) -> None:
    chat = Chatting(store)
    quiz_id, calls = begin(chat)
    for _ in range(4):  # four choice answers in the chat
        shown = buttons(calls)
        assert shown and listed(calls)
        calls = chat.tap(shown[0].callback_data)
    api = web(store)
    assert api.get(f"/api/quiz/{quiz_id}").json()["answered"] == 4
    assert len(answer_all(api, quiz_id)) == 6
    assert api.post(f"/api/quiz/{quiz_id}/submit").json()["result"] == "submitted"

    assert len(store.quizzes()) == 1
    rows = store.answers(quiz_id)
    assert len(rows) == 10 and len({r.question_id for r in rows}) == 10
    assert {r.question_id for r in rows} == set(store.quiz(quiz_id).question_ids)
    page = api.get("/api/stats").json()
    assert page == daily.stats(store, MORNING).model_dump()
    shown = chat.say("/stats")[-1].text
    assert shown == stats_text(daily.stats(store, MORNING), "en")
    assert (
        str(page["answers_total"]) in shown and quiz.load(store, quiz_id).row.status == "submitted"
    )


def test_a_reserved_grading_shows_as_running(store: SqliteStore) -> None:
    """The submit route claims the grading before it answers, so the first poll can't offer
    "Grade again" while the background task is still to start."""
    provider = FakeProvider(score=1.0)
    api = web(store, GuardedAdapter(provider, store, Decimal("2")))
    quiz_id = api.post("/api/today").json()["quiz_id"]
    answer_all(api, quiz_id)
    quiz.submit(store, quiz_id)
    assert quiz.reserve_grading(quiz_id)
    try:
        results = api.get(f"/api/quiz/{quiz_id}/results").json()
        assert results["grading"] and not results["can_grade"]
        assert api.post(f"/api/quiz/{quiz_id}/grade").json() == {"status": "busy"}
        assert not quiz.reserve_grading(quiz_id)
    finally:
        quiz._grading.pop(quiz_id, None)
    assert provider.requests == []


def test_results_of_an_unknown_quiz_are_404(store: SqliteStore) -> None:
    assert web(store).get("/api/quiz/999/results").status_code == 404


def test_a_claim_that_never_ran_expires(store: SqliteStore, monkeypatch) -> None:
    """The client left before the response went out, so the background task never ran."""
    assert quiz.reserve_grading(41)
    try:
        assert quiz.is_grading(41) and not quiz.reserve_grading(41)
        monkeypatch.setattr(quiz, "STALE_AFTER", 0.0)
        assert not quiz.is_grading(41) and quiz.reserve_grading(41)
    finally:
        quiz._grading.pop(41, None)


def test_one_failing_grading_does_not_block_the_next(store: SqliteStore, monkeypatch) -> None:
    """Starting a quiz may queue several gradings; the first raising must not stop the rest
    or keep its claim."""
    calls = []

    def grade(_store, _ai, quiz_id, _at, reserved=False):
        calls.append(quiz_id)
        quiz._grading.pop(quiz_id, None)
        if quiz_id == 1:
            raise RuntimeError("store gone")

    monkeypatch.setattr(quiz, "grade_pending", grade)
    for quiz_id in (1, 2):
        assert quiz.reserve_grading(quiz_id)
        routes._grade_reserved(store, object(), quiz_id, lambda: MORNING)
    assert calls == [1, 2] and not quiz.is_grading(1) and not quiz.is_grading(2)


def test_the_page_is_told_why_grading_stopped(store: SqliteStore) -> None:
    provider = FakeProvider(score=1.0)
    provider.fail = 10
    api = web(store, GuardedAdapter(provider, store, Decimal("2")))
    quiz_id = api.post("/api/today").json()["quiz_id"]
    answer_all(api, quiz_id)
    api.post(f"/api/quiz/{quiz_id}/submit")
    results = api.get(f"/api/quiz/{quiz_id}/results").json()
    assert results["failure"] == "error" and results["can_grade"]
    provider.fail = 0
    assert api.post(f"/api/quiz/{quiz_id}/grade").json() == {"status": "started"}
    results = api.get(f"/api/quiz/{quiz_id}/results").json()
    assert results["failure"] is None and not results["can_grade"]


def test_accuracy_is_rounded_once_for_the_bot_and_the_page(store: SqliteStore) -> None:
    """1 of 8 right is 12.5 %: Python and JavaScript round that differently, so the server
    rounds it and both show its number."""
    out = daily.stats(store, MORNING).model_copy(update={"accuracy": 0.125})
    out = out.model_copy(update={"accuracy_percent": daily.percent(0.125)})
    assert out.accuracy_percent == 12 and "Accuracy: 12%" in stats_text(out, "en")


def test_pages_cannot_be_framed(store: SqliteStore) -> None:
    api = TestClient(create_app(store, clock=lambda: MORNING))
    assert api.get("/login").headers["x-frame-options"] == "DENY"

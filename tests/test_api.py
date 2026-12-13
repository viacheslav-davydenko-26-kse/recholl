"""M5a: the API and the day it shares with the bot."""

from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_srs import DAY1, MORNING, cid, seed_store

from recholl import daily
from recholl.api.app import create_app
from recholl.api.auth import token_hash
from recholl.store.protocol import AnswerRow, WebTokenRow
from recholl.store.sqlite import SqliteStore

TOKEN = "test-web-token-0123456789"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
ROUTES = [("GET", "/api/today"), ("GET", "/api/settings"), ("PATCH", "/api/settings")]
ROUTES += [("GET", "/api/stats")]


@pytest.fixture
def store(tmp_path: Path) -> SqliteStore:
    return seed_store(tmp_path / "db.sqlite3")


def add_token(store: SqliteStore, days: int = 30, revoked: bool = False) -> None:
    expires = (MORNING + timedelta(days=days)).isoformat()
    store.save_web_token(WebTokenRow(token_hash(TOKEN), MORNING.isoformat(), expires, revoked))


def client(store: SqliteStore, now: datetime = MORNING) -> TestClient:
    return TestClient(create_app(store, clock=lambda: now))


@pytest.mark.parametrize(("method", "path"), ROUTES)
def test_every_api_route_needs_a_valid_token(store: SqliteStore, method: str, path: str) -> None:
    api = client(store)
    body = {"cards_per_day": 3} if method == "PATCH" else None
    for headers in ({}, AUTH):  # no token; a token nobody issued
        assert api.request(method, path, headers=headers, json=body).status_code == 401
    for days, revoked in ((0, False), (-1, False), (30, True)):  # expired, expired, revoked
        add_token(store, days, revoked)
        assert api.request(method, path, headers=AUTH, json=body).status_code == 401
    assert store.setting("cards_per_day") is None  # a refused PATCH changed nothing
    add_token(store)
    assert api.request(method, path, headers=AUTH, json=body).status_code == 200


def test_only_health_is_open(store: SqliteStore) -> None:
    api = client(store)
    assert api.get("/health").status_code == 200
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert api.get(path).status_code == 404


def test_today_is_a_preview_until_stored_and_hides_answers(store: SqliteStore) -> None:
    add_token(store)
    api = client(store)
    out = api.get("/api/today", headers=AUTH).json()
    assert (out["date"], out["stored"]) == (DAY1.isoformat(), False)
    assert len(out["cards"]) == 2 and len(out["quiz"]) == 10
    assert store.daily_session(out["date"]) is None  # GET wrote nothing
    assert set(out["quiz"][0]) == {"id", "type", "prompt", "options"}

    daily.get_or_create_session(store, DAY1)
    stored = api.get("/api/today", headers=AUTH).json()
    assert stored["stored"] and stored["read_at"] is None
    assert [c["id"] for c in stored["cards"]] == [c["id"] for c in out["cards"]]


def test_the_stored_day_stays_the_same_after_reading(store: SqliteStore) -> None:
    first = daily.get_or_create_session(store, DAY1)
    assert daily.mark_session_read(store, DAY1, MORNING)
    again = daily.get_or_create_session(store, DAY1)
    assert again.row.shown_card_ids == first.row.shown_card_ids
    assert [q.id for q in again.questions] == [q.id for q in first.questions]
    assert again.row.quiz_id == first.row.quiz_id


def test_read_it_counts_once(store: SqliteStore) -> None:
    assert not daily.mark_session_read(store, DAY1, MORNING)  # nothing was sent yet
    daily.get_or_create_session(store, DAY1)
    assert daily.mark_session_read(store, DAY1, MORNING)
    states = [store.review_state(cid(n)) for n in (0, 1)]
    assert [s.reps for s in states] == [1, 1]
    assert not daily.mark_session_read(store, DAY1, MORNING + timedelta(hours=1))
    assert [store.review_state(cid(n)) for n in (0, 1)] == states


def test_removed_cards_and_stale_questions_leave_the_stored_day(store: SqliteStore) -> None:
    session = daily.get_or_create_session(store, DAY1)
    card, question = session.cards[0], session.questions[0]
    store.save_card(replace(card, text="", heading=(), status="gone"))  # its note got ignored
    store.save_question(replace(question, status="stale"))
    loaded = daily.load_session(store, DAY1)
    assert card.id not in [c.id for c in loaded.cards]
    assert question.id not in [q.id for q in loaded.questions]


def test_a_day_with_no_cards_is_not_stored(tmp_path: Path) -> None:
    empty = SqliteStore(tmp_path / "empty.sqlite3")
    assert daily.get_or_create_session(empty, DAY1) is None
    assert empty.daily_session(DAY1.isoformat()) is None


def test_settings_defaults_and_changes(store: SqliteStore) -> None:
    add_token(store)
    api = client(store)
    assert api.get("/api/settings", headers=AUTH).json() == {
        "notify_time": None,
        "timezone": "Europe/Kyiv",
        "cards_per_day": 2,
        "questions_per_day": 10,
        "language": "en",
    }
    change = {"notify_time": "09:00", "language": "uk", "cards_per_day": 3}
    out = api.patch("/api/settings", headers=AUTH, json=change).json()
    assert out == api.get("/api/settings", headers=AUTH).json()
    assert {k: out[k] for k in change} == change and out["questions_per_day"] == 10


@pytest.mark.parametrize(
    "bad",
    [
        {"notify_time": "24:00"},
        {"notify_time": "9:00"},
        {"notify_time": None},
        {"timezone": "Mars/Olympus"},
        {"timezone": "../etc/passwd"},
        {"timezone": ""},
        {"cards_per_day": 4},
        {"cards_per_day": "2"},
        {"questions_per_day": -1},
        {"language": "de"},
        {"unknown": 1},
    ],
)
def test_bad_settings_are_refused_whole(store: SqliteStore, bad: dict) -> None:
    add_token(store)
    body = {"language": "uk"} | bad
    assert client(store).patch("/api/settings", headers=AUTH, json=body).status_code == 422
    assert store.setting("language") is None


def test_stats(store: SqliteStore) -> None:
    add_token(store)
    empty = {"cards_total": 20, "cards_learned": 0, "due_today": 0}
    empty |= {"answers_total": 0, "accuracy": None}
    assert client(store).get("/api/stats", headers=AUTH).json() == empty

    session = daily.get_or_create_session(store, DAY1)
    daily.mark_session_read(store, DAY1, MORNING)
    for question, score in zip(session.questions, (1.0, 0.0, None), strict=False):
        row = AnswerRow(session.row.quiz_id, question.id, "a", score, MORNING.isoformat())
        store._run(
            "INSERT INTO answer (quiz_id, question_id, given, score, answered_at)"
            " VALUES (?, ?, ?, ?, ?)",
            (row.quiz_id, row.question_id, row.given, row.score, row.answered_at),
        )
    later = client(store, MORNING + timedelta(days=60))
    add_token(store, days=90)
    assert later.get("/api/stats", headers=AUTH).json() == {
        "cards_total": 20,
        "cards_learned": 2,
        "due_today": 2,
        "answers_total": 3,
        "accuracy": 0.5,
    }

"""M6: web tokens. Accept 1 (every page and `/api` route needs a valid token), `/web` and
`/web revoke` in the bot, the login cookie and the cross-site check."""

import logging
import re
from datetime import timedelta
from pathlib import Path

import pytest
from aiogram.methods import SendMessage
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from test_api import TOKEN, add_token
from test_bot import OWNER, STRANGER, Chatting, snapshot, texts
from test_bot_quiz import begin, to_open
from test_srs import DAY1, MORNING, seed_store

from recholl import quiz
from recholl.api.app import create_app
from recholl.api.web_auth import COOKIE, issue, revoke_all, token_hash
from recholl.bot.app import build_dispatcher
from recholl.bot.config import BotConfigError, web_base_url
from recholl.i18n import MESSAGES
from recholl.store.sqlite import SqliteStore

EN = MESSAGES["en"]
LINK = re.compile(r"(http\S+)/login#([A-Za-z0-9_-]+)")
DAYS30 = 30 * 24 * 3600


def api_routes(routes: list) -> list[APIRoute]:
    """FastAPI 0.165 keeps an included router as one entry that holds its routes."""
    found = []
    for route in routes:
        if isinstance(route, APIRoute):
            found.append(route)
        elif hasattr(route, "original_router"):
            found += api_routes(route.original_router.routes)
    return found


def protected() -> list[tuple[str, str]]:
    """Every `/api` route but the session one, read from the app, so a new route is covered
    without editing this list; and the two pages."""
    found = [
        (method, route.path)
        for route in api_routes(create_app().routes)
        if route.path.startswith("/api/") and route.path != "/api/session"
        if not route.path.startswith("/api/agent/")  # its own token: tests/test_agent.py
        for method in sorted(route.methods)
    ]
    return found + [("GET", "/today"), ("GET", "/history")]


def concrete(path: str) -> str:
    return path.replace("{quiz_id}", "1").replace("{day}", DAY1.isoformat())


@pytest.fixture
def store(tmp_path: Path) -> SqliteStore:
    return seed_store(tmp_path / "db.sqlite3")


def data(store: SqliteStore) -> list[str]:
    """The database without its token rows."""
    return [line for line in snapshot(store) if "web_token" not in line]


def test_the_route_list_is_read_from_the_app() -> None:
    routes = protected()
    assert ("PATCH", "/api/settings") in routes and ("POST", "/api/quiz/{quiz_id}/answer") in routes
    assert len(routes) > 15 and not any(path == "/api/session" for _, path in routes)


@pytest.mark.parametrize(("method", "path"), protected())
def test_accept1_every_page_and_api_route_needs_a_valid_token(
    store: SqliteStore, method: str, path: str
) -> None:
    app = create_app(store, clock=lambda: MORNING)
    url = concrete(path)
    body = {"cards_per_day": 3} if path == "/api/settings" else None
    body = {"question_id": "x", "given": "y"} if path.endswith("/answer") else body

    def call(token: str | None, how: str) -> int:
        headers = {"Authorization": f"Bearer {token}"} if token and how == "bearer" else {}
        cookies = {COOKIE: token} if token and how == "cookie" else None
        api = TestClient(app, cookies=cookies)
        return api.request(method, url, headers=headers, json=body).status_code

    before = data(store)
    for how in ("bearer", "cookie"):
        assert call(None, how) == 401  # missing
        assert call(TOKEN, how) == 401  # wrong: nobody issued it
        for days, revoked in ((0, False), (-1, False), (30, True)):  # expired twice, revoked
            add_token(store, days, revoked)
            assert call(TOKEN, how) == 401, (how, days, revoked)
    assert data(store) == before  # a refused request changed nothing
    add_token(store)
    for how in ("bearer", "cookie"):
        assert call(TOKEN, how) != 401, how


def web_link(calls: list) -> tuple[str, str, SendMessage]:
    sent = [c for c in calls if isinstance(c, SendMessage)]
    assert len(sent) == 1
    base, token = LINK.search(sent[0].text).groups()
    return base, token, sent[0]


def test_web_issues_a_hashed_30_day_token_and_the_link_logs_in(
    store: SqliteStore, caplog: pytest.LogCaptureFixture
) -> None:
    chat = Chatting(store)
    with caplog.at_level(logging.DEBUG):
        base, token, sent = web_link(chat.say("/web"))
    assert token not in caplog.text
    assert base == "http://127.0.0.1:8000" and len(token) >= 43
    assert sent.link_preview_options.is_disabled
    assert "2027-01-06 09:00 (Europe/Kyiv)" in sent.text  # 30 days on, in the owner's zone
    assert "/web revoke" in sent.text
    dump = "\n".join(snapshot(store))
    assert token not in dump and token_hash(token) in dump  # stored only as its hash
    row = store.web_token(token_hash(token))
    assert row.expires_at == (MORNING + timedelta(days=30)).isoformat() and not row.revoked

    api = TestClient(create_app(store, clock=lambda: MORNING))
    assert api.get("/today").status_code == 401
    opened = api.post("/api/session", json={"token": token})
    assert opened.status_code == 204
    cookie = opened.headers["set-cookie"]
    assert cookie.startswith(f"{COOKIE}={token};")
    flags = {part.strip().lower() for part in cookie.split(";")[1:]}
    assert {"httponly", "samesite=strict", "path=/", f"max-age={DAYS30}"} <= flags
    assert "secure" not in flags  # http: a Secure cookie would never come back
    assert opened.headers["cache-control"] == "no-store"
    assert api.get("/today").status_code == 200
    assert api.get("/api/today").status_code == 200

    assert texts(chat.say("/web revoke")) == [EN["web_revoked"].format(count=1)]
    assert api.get("/today").status_code == 401  # at once, with the cookie still set
    assert api.get("/api/today").status_code == 401
    again = TestClient(create_app(store, clock=lambda: MORNING))
    refused = again.post("/api/session", json={"token": token})
    assert refused.status_code == 401 and "set-cookie" not in refused.headers


def test_each_web_gives_a_new_link_and_revoke_turns_off_all(store: SqliteStore) -> None:
    chat = Chatting(store)
    _, first, _ = web_link(chat.say("/web"))
    _, second, _ = web_link(chat.say("/web"))
    assert first != second
    api = TestClient(create_app(store, clock=lambda: MORNING))
    for token in (first, second):
        assert api.get("/today", headers={"Authorization": f"Bearer {token}"}).status_code == 200
    assert texts(chat.say("/web revoke")) == [EN["web_revoked"].format(count=2)]
    assert texts(chat.say("/web revoke")) == [EN["web_revoked"].format(count=0)]
    for token in (first, second):
        assert api.get("/today", headers={"Authorization": f"Bearer {token}"}).status_code == 401
    assert texts(chat.say("/web nonsense")) == [EN["web_usage"]]


def test_issue_and_revoke_all(store: SqliteStore) -> None:
    token = issue(store, MORNING)
    row = store.web_token(token_hash(token))
    assert row.created_at == MORNING.isoformat()
    assert row.expires_at == "2027-01-06T07:00:00+00:00"
    api = TestClient(create_app(store, clock=lambda: MORNING + timedelta(days=30)))
    assert api.get("/today", headers={"Authorization": f"Bearer {token}"}).status_code == 401
    just_before = MORNING + timedelta(days=30, seconds=-1)
    api = TestClient(create_app(store, clock=lambda: just_before))
    assert api.get("/today", headers={"Authorization": f"Bearer {token}"}).status_code == 200
    assert revoke_all(store) == 1 and revoke_all(store) == 0


def test_the_cookie_lasts_until_the_token_expires_and_is_secure_on_https(
    store: SqliteStore,
) -> None:
    token = issue(store, MORNING)
    later = MORNING + timedelta(days=10)
    app = create_app(store, clock=lambda: later, web_base_url="https://recholl.example")
    opened = TestClient(app, base_url="https://recholl.example").post(
        "/api/session", json={"token": token}
    )
    flags = {part.strip().lower() for part in opened.headers["set-cookie"].split(";")[1:]}
    assert "secure" in flags and f"max-age={DAYS30 - 10 * 24 * 3600}" in flags


def test_logging_out_clears_the_cookie(store: SqliteStore) -> None:
    token = issue(store, MORNING)
    api = TestClient(create_app(store, clock=lambda: MORNING))
    api.post("/api/session", json={"token": token})
    assert api.get("/today").status_code == 200
    closed = api.delete("/api/session")
    assert closed.status_code == 204
    assert f'{COOKIE}="";' in closed.headers["set-cookie"]
    assert "max-age=0" in closed.headers["set-cookie"].lower()
    assert api.get("/today").status_code == 401


def test_a_bad_session_request_sets_no_cookie(store: SqliteStore) -> None:
    api = TestClient(create_app(store, clock=lambda: MORNING))
    for body in ({}, {"token": ""}, {"token": "x" * 500}, {"token": "nope", "more": 1}):
        reply = api.post("/api/session", json=body)
        assert reply.status_code in (401, 422) and "set-cookie" not in reply.headers


def test_a_cross_site_request_with_the_cookie_is_refused(store: SqliteStore) -> None:
    token = issue(store, MORNING)
    app = create_app(store, clock=lambda: MORNING, web_base_url="https://recholl.example")
    api = TestClient(app, cookies={COOKIE: token})
    patch = {"cards_per_day": 2}
    for origin in (
        "http://evil.example",
        "null",
        "http://testserver:8080",
        "http://testserver.evil.example",
    ):
        refused = api.patch("/api/settings", json=patch, headers={"Origin": origin})
        assert refused.status_code == 403, origin
    assert store.setting("cards_per_day") is None
    # A safe request, the page's own origin, the configured URL behind a proxy, no Origin.
    assert api.get("/api/settings", headers={"Origin": "http://evil.example"}).status_code == 200
    for headers in (
        {"Origin": "http://testserver"},
        {"Origin": "http://TestServer:80"},
        {"Origin": "https://recholl.example", "Host": "127.0.0.1:8000"},
        {},
    ):
        assert api.patch("/api/settings", json=patch, headers=headers).status_code == 200, headers
    # A Bearer token is never sent by the browser on its own: no Origin check.
    bearer = TestClient(app, headers={"Authorization": f"Bearer {token}"})
    evil = {"Origin": "http://evil.example"}
    assert bearer.patch("/api/settings", json=patch, headers=evil).status_code == 200
    # Nor can another site trade a token for a cookie, or log the owner out.
    login = TestClient(app).post("/api/session", json={"token": token}, headers=evil)
    assert login.status_code == 403 and "set-cookie" not in login.headers
    assert TestClient(app).delete("/api/session", headers=evil).status_code == 403


def test_web_works_while_an_open_question_waits_for_its_answer(store: SqliteStore) -> None:
    chat = Chatting(store)
    quiz_id, calls = begin(chat)
    to_open(chat, quiz_id, calls)
    _, token, _ = web_link(chat.say("/web"))
    assert store.web_token(token_hash(token)) is not None
    assert texts(chat.say("/web revoke")) == [EN["web_revoked"].format(count=1)]
    assert quiz.load(store, quiz_id).next.question.type == "open"
    assert texts(chat.say("my answer")) == [EN["quiz_confirm"]]  # the quiz still takes text


def test_only_the_owner_gets_a_link(store: SqliteStore) -> None:
    chat = Chatting(store)
    assert chat.say("/web", user=STRANGER) == []
    assert chat.say("/web", chat=-100500) == []
    assert "web_token" not in "\n".join(line for line in snapshot(store) if "INSERT" in line)


def test_the_link_starts_with_web_base_url(store: SqliteStore) -> None:
    chat = Chatting(store)
    chat.dp = build_dispatcher(store, OWNER, lambda: MORNING, web_base_url="https://r.example:8443")
    base, _, _ = web_link(chat.say("/web"))
    assert base == "https://r.example:8443"


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        ({}, "http://127.0.0.1:8000"),
        ({"RECHOLL_PORT": "8100"}, "http://127.0.0.1:8100"),
        ({"WEB_BASE_URL": " https://recholl.example "}, "https://recholl.example"),
        ({"WEB_BASE_URL": "http://10.0.0.5:8000"}, "http://10.0.0.5:8000"),
    ],
)
def test_web_base_url(env: dict[str, str], expected: str) -> None:
    assert web_base_url(env) == expected


@pytest.mark.parametrize(
    "url",
    [
        "https://recholl.example/",
        "ftp://recholl.example",
        "recholl.example",
        "https://",
        "https://host:port",
        "https://host?x=1",
        "https://host#frag",
        "https://user@host",
    ],
)
def test_a_bad_web_base_url_stops_the_start(url: str) -> None:
    with pytest.raises(BotConfigError):
        web_base_url({"WEB_BASE_URL": url})

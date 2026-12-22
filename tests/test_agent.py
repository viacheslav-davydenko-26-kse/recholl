"""M8b: the local agent's channel: its token, grades, issue decisions and used-up cards."""

import asyncio
import io
import json
import logging
import re
import stat
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_api import TOKEN as WEB_TOKEN
from test_api import add_token
from test_bot import OWNER, STRANGER, Chatting, snapshot, texts
from test_check_import import BAD, NOTE, Checked
from test_quiz_grading import open_rows, reps, to_submit
from test_reminder import Clock, reminder, sent
from test_srs import DAY1, MORNING, cid, live_day, seed_store
from test_supply import leave_unused
from test_web_auth import api_routes

from recholl import agent, daily, quiz
from recholl.ai.redact import scrub
from recholl.api.agent import issue, revoke
from recholl.api.app import create_app
from recholl.api.web_auth import token_hash
from recholl.check.issues import set_status
from recholl.check.report import load_report
from recholl.cli import main
from recholl.srs.review import mark_read
from recholl.srs.supply import cards_to_ask_about
from recholl.store.sqlite import SqliteStore

ROUTES = [("GET", "/api/agent/pending"), ("POST", "/api/agent/grades")]


@pytest.fixture
def store(tmp_path: Path) -> SqliteStore:
    return seed_store(tmp_path / "db.sqlite3")


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def api(store: SqliteStore, token: str | None = None) -> TestClient:
    app = create_app(store, clock=lambda: MORNING + timedelta(days=2))
    return TestClient(app, headers=bearer(token) if token else {})


def submitted(store: SqliteStore) -> int:
    """A finished quiz with open answers and no AI key; its cards were read."""
    mark_read(store, [c.id for n in store.notes() for c in store.cards(n.id)], MORNING)
    chat = Chatting(store)
    quiz_id, data = to_submit(chat)
    chat.tap(data)
    assert store.quiz(quiz_id).status == "submitted"
    return quiz_id


def grade_all(client: TestClient, score: float = 0.5) -> dict:
    grades = [
        dict(quiz_id=a["quiz_id"], question_id=a["question_id"], score=score, feedback="Half.")
        for a in client.get("/api/agent/pending").json()["answers"]
    ]
    return dict(graded_by="claude-code/test", grades=grades)


# --- Accept 3 ---


def test_accept3_agent_grades_update_answers_reviews_and_stats(store: SqliteStore) -> None:
    quiz_id = submitted(store)
    client = api(store, issue(store))
    body = client.get("/api/agent/pending").json()
    [first, second] = body["answers"]
    row = store.answers(quiz_id)[0]
    assert set(first) == {
        "quiz_id", "question_id", "prompt", "reference", "rubric", "language", "given"
    }  # fmt: skip
    before, reviews = daily.stats(store, MORNING), reps(store)
    assert row and all(a.score is None for a in open_rows(store, quiz_id))

    grades = grade_all(client)
    assert client.post("/api/agent/grades", json=grades).json() == {"graded": 2, "skipped": []}
    rows = open_rows(store, quiz_id)
    assert [(a.score, a.feedback, a.graded_by) for a in rows] == [
        (0.5, "Half.", "claude-code/test")
    ] * 2
    after = daily.stats(store, MORNING)
    assert reps(store) == reviews + 2 and after.accuracy != before.accuracy
    assert client.get("/api/agent/pending").json()["answers"] == []

    state = snapshot(store)  # sent again: nothing changes, no second message
    again = client.post("/api/agent/grades", json=grades).json()
    assert again == {"graded": 0, "skipped": [first["question_id"], second["question_id"]]}
    assert snapshot(store) == state
    job, session = reminder(store, Clock())

    asyncio.run(job.tick())
    asyncio.run(job.tick())
    [message] = [m.text for m in sent(session)]
    assert "graded your open answers: 2" in message


def test_only_waiting_answers_of_submitted_quizzes_can_be_graded(store: SqliteStore) -> None:
    client = api(store, issue(store))
    chat = Chatting(store)
    quiz_id, _ = to_submit(chat)  # all answered, not submitted
    assert client.get("/api/agent/pending").json()["answers"] == []
    row = open_rows(store, quiz_id)[0]
    choice = next(a for a in store.answers(quiz_id) if a.graded_by == "choice")
    state = snapshot(store)
    for quiz_, question in (
        (quiz_id, row.question_id), (quiz_id, choice.question_id), (quiz_id, "q_x"), (99, "q_x")
    ):  # fmt: skip
        grade = dict(quiz_id=quiz_, question_id=question, score=1, feedback="")
        body = dict(graded_by="x", grades=[grade])
        assert client.post("/api/agent/grades", json=body).json()["graded"] == 0
    for bad in ({"score": 1.1}, {"score": "NaN"}, {"score": None}, {"feedback": "x" * 2001}):
        grade = dict(quiz_id=quiz_id, question_id=row.question_id, score=1, feedback="") | bad
        body = dict(graded_by="x", grades=[grade])
        assert client.post("/api/agent/grades", json=body).status_code == 422
    assert snapshot(store) == state


def test_an_answer_the_ai_is_grading_or_an_ignored_note_is_left_out(store: SqliteStore) -> None:
    quiz_id = submitted(store)
    client = api(store, issue(store))
    assert quiz.reserve_grading(quiz_id)
    try:
        assert client.get("/api/agent/pending").json()["answers"] == []
    finally:
        quiz._grading.clear()
    grades = grade_all(client)
    question = store.question(grades["grades"][0]["question_id"])
    store.save_question(replace(question, prompt="", correct="", status="retired"))
    assert len(client.get("/api/agent/pending").json()["answers"]) == 1
    assert client.post("/api/agent/grades", json=grades).json()["graded"] == 1


# --- the token ---


def test_each_token_is_refused_on_the_others_routes(store: SqliteStore) -> None:
    add_token(store)
    token = issue(store)
    app = create_app(store, clock=lambda: MORNING)
    found = {(m, r.path) for r in api_routes(app.routes) for m in r.methods}
    assert {r for r in found if r[1].startswith("/api/agent")} == set(ROUTES)
    for method, path in found:
        if not path.startswith("/api/") or path == "/api/session":
            continue
        url = path.replace("{quiz_id}", "1").replace("{day}", DAY1.isoformat())
        mine, other = (token, WEB_TOKEN) if (method, path) in ROUTES else (WEB_TOKEN, token)
        client = TestClient(app)
        assert client.request(method, url, headers=bearer(other), json={}).status_code == 401
        assert client.request(method, url, json={}).status_code == 401
        assert client.request(method, url, headers=bearer(mine), json={}).status_code != 401
    cookie = TestClient(app, cookies={"recholl_token": token})
    assert cookie.get("/api/agent/pending").status_code == 401
    assert cookie.get("/today").status_code == 401
    assert cookie.post("/api/session", json={"token": token}).status_code == 401


def test_a_revoked_or_replaced_token_gets_401(store: SqliteStore) -> None:
    assert api(store, "").get("/api/agent/pending").status_code == 401
    first = issue(store)
    assert api(store, first).get("/api/agent/pending").status_code == 200
    second = issue(store)
    assert api(store, first).get("/api/agent/pending").status_code == 401
    assert api(store, second).get("/api/agent/pending").status_code == 200
    assert revoke(store) and not revoke(store)
    for method, path in ROUTES:
        assert api(store, second).request(method, path, json={}).status_code == 401


def test_the_bot_issues_and_revokes_it(store: SqliteStore, caplog) -> None:
    chat = Chatting(store)
    with caplog.at_level(logging.DEBUG):
        [text] = texts(chat.say("/agent"))
        token = re.search(r"rcla_\S+", text)[0]
        assert api(store, token).get("/api/agent/pending").status_code == 200
        logging.getLogger("x").warning("oops")
    assert "recholl agent login" in text and token not in caplog.text
    dump = "\n".join(snapshot(store))
    assert token not in dump and token_hash(token) in dump
    assert "rcla_" not in scrub("header rcla_neverregistered123")
    assert texts(chat.say("/agent", user=STRANGER)) == []
    assert "/agent revoke" in texts(chat.say("/agent what"))[0]
    assert "off" in texts(chat.say("/agent revoke"))[0]
    assert api(store, token).get("/api/agent/pending").status_code == 401
    assert "no token" in texts(chat.say("/agent revoke"))[0]
    assert OWNER != STRANGER


# --- the command line ---


@pytest.fixture
def cli(store: SqliteStore, tmp_path: Path, monkeypatch, capsys):
    """`recholl agent …` against the app itself, with a real login file. Returns (code, output)."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    app = create_app(store, clock=lambda: MORNING)
    monkeypatch.setattr(agent.httpx2, "Client", lambda **_: TestClient(app))

    def run(*args: str, typed: str = "", token: str = "") -> tuple[int, str]:
        stdin = io.StringIO(typed)
        stdin.isatty = lambda: bool(token)
        monkeypatch.setattr("sys.stdin", stdin)
        monkeypatch.setattr("builtins.input", lambda _: "http://testserver/")
        monkeypatch.setattr("getpass.getpass", lambda _: token)
        code = main(["agent", *args])
        out = capsys.readouterr()
        return code, out.out + out.err

    return run


def test_login_pull_and_grade_never_show_the_token(store, cli, tmp_path, caplog) -> None:
    submitted(store)
    token = issue(store)
    caplog.set_level(logging.DEBUG)
    said = [cli("pull", str(tmp_path))]
    assert said[0][0] == 2 and "recholl agent login" in said[0][1]
    assert cli("login")[0] == 2  # not a terminal: the agent can't do it
    said.append(cli("login", token="rcla_wrong-token"))
    assert said[-1][0] == 2 and not agent.config_file().exists()
    said.append(cli("login", token=token))
    assert said[-1][0] == 0 and "not encrypted" in said[-1][1]
    assert stat.S_IMODE(agent.config_file().stat().st_mode) == 0o600
    code, out = cli("pull", str(tmp_path))
    said.append((code, out))
    answers = json.JSONDecoder().raw_decode(out)[0]["answers"]
    grades = [
        {k: a[k] for k in ("quiz_id", "question_id")} | dict(score=1, feedback="Так.")
        for a in answers
    ]
    said.append(cli("grade", "--by", "x", typed=json.dumps(grades)))
    assert said[-1] == (0, "graded=2 skipped=0\n")
    assert cli("grade", "--by", "x", typed="[")[0] == 2
    assert "out of range" in cli("grade", "--by", "x", typed='[{"score": 5}]')[1]
    revoke(store)
    said.append(cli("pull", str(tmp_path)))
    assert said[-1][0] == 2 and "refused the token" in said[-1][1]
    assert token not in str(said) + caplog.text and token not in repr(agent.load_login())


@pytest.mark.parametrize(
    "url", ["ftp://x", "x:8000", "http://u:p@x", "http://x/?a=1", "http://x:y"]
)
def test_a_bad_address_is_refused(url: str) -> None:
    with pytest.raises(agent.AgentError):
        agent.make_login(url, "rcla_12345678")


# --- decisions about note issues ---


@pytest.fixture
def vault(tmp_path: Path) -> Checked:
    v = Checked(tmp_path)
    v.write("a.md", NOTE)
    v.report((BAD, "open"))
    v.go()
    return v


def pulled(vault: Checked) -> int:
    """What `recholl agent pull` does in the owner's copy."""
    client = api(vault.store, issue(vault.store))
    return agent.apply_decisions(vault.up, client.get("/api/agent/pending").json()["decisions"])


def in_report(vault: Checked) -> list[str]:
    return [i.status for n in load_report(vault.up).notes for i in n.issues]


def test_not_an_error_and_its_undo_reach_the_report(vault: Checked) -> None:
    [row] = vault.store.note_issues()
    assert pulled(vault) == 0
    set_status(vault.store, row.id, "dismissed")
    assert (pulled(vault), pulled(vault), in_report(vault)) == (1, 0, ["dismissed"])
    vault.go()
    set_status(vault.store, row.id, "open")
    for _ in range(2):
        vault.go()  # the report still says dismissed: the newer decision holds
        assert vault.issues()[0][3] == "open"
    assert (pulled(vault), in_report(vault)) == (1, ["open"])
    vault.go()
    vault.report((BAD, "dismissed"))  # later the owner tells the agent: that counts again
    assert pulled(vault) == 0
    vault.go()
    assert vault.issues()[0][3] == "dismissed"


def test_an_undo_holds_though_the_note_changed_since_the_report(vault: Checked) -> None:
    [row] = vault.store.note_issues()
    set_status(vault.store, row.id, "dismissed")
    pulled(vault)
    vault.go()
    set_status(vault.store, row.id, "open")
    vault.write("a.md", NOTE + "\nOne more line.\n")
    vault.go()
    assert vault.issues()[0][3] == "open"


def test_a_decision_finds_its_issue_by_place(vault: Checked) -> None:
    """The server may quote more of the line; an equal quote elsewhere is not the same issue."""
    [row] = vault.store.note_issues()
    vault.store.save_note_issue(replace(row, status="dismissed", quote="print(fruits[1])"))
    assert (pulled(vault), in_report(vault)) == (1, ["dismissed"])
    assert agent.apply_decisions(vault.up, [dict(note_path="b.md", quote=BAD, line=1)]) == 0


# --- cards that need more questions ---


def test_used_up_cards_are_listed(store: SqliteStore) -> None:
    assert cards_to_ask_about(store, DAY1) == []
    for q in store.questions(store.notes()[0].id):
        if q.card_ids == (cid(2),):
            store.save_question(replace(q, status="retired"))
    assert cards_to_ask_about(store, DAY1) == []  # no question at all: `validate` lists it
    live_day(store, DAY1)
    leave_unused(store, 45)
    unused = {q.id for n in store.notes() for q in store.questions(n.id) if q.status == "active"}
    unused -= {a.question_id for a in store.answers()}
    unused -= set(store.quizzes()[0].question_ids)
    has = {c for q in unused for c in store.question(q).card_ids}
    every = {c.id for n in store.notes() for c in store.cards(n.id)} - {cid(2)}
    assert set(cards_to_ask_about(store, DAY1)) == every - has != set()


def test_when_questions_run_out_there_is_always_something_to_write(store: SqliteStore) -> None:
    """A small vault is low from the first day, before any card is used up."""
    for note in store.notes()[1:]:
        store.save_note(replace(note, status="ignored"))
    assert len(cards_to_ask_about(store, DAY1)) == 5  # 20 questions, 70 wanted
    assert api(store, issue(store)).get("/api/agent/pending").json()["cards"]

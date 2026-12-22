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
from gitrepo import commit_all
from test_api import TOKEN as WEB_TOKEN
from test_api import add_token
from test_bot import OWNER, STRANGER, Chatting, snapshot, texts
from test_check_import import BAD, NOTE, Checked
from test_quiz_grading import FakeProvider, open_rows, reps, to_submit
from test_reminder import Clock, reminder, sent
from test_srs import DAY1, MORNING, cid, live_day, seed_store
from test_supply import leave_unused
from test_web_auth import api_routes

from recholl import agent, daily, quiz
from recholl.ai.redact import scrub
from recholl.api.agent import Decision, PendingOut, issue, revoke
from recholl.api.app import create_app
from recholl.api.web_auth import token_hash
from recholl.check.issues import TOLD, UNDONE, decisions, forget_notes, set_status, tell_decisions
from recholl.check.report import committed_report, load_report, tidy
from recholl.cli import main
from recholl.format.layout import NOTE_ISSUES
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
    for bad in ({"score": 1.1}, {"score": True}, {"score": None}, {"feedback": "x" * 2001}):
        grade = dict(quiz_id=quiz_id, question_id=row.question_id, score=1, feedback="") | bad
        body = dict(graded_by="x", grades=[grade])
        assert client.post("/api/agent/grades", json=body).status_code == 422
    raw = '{"graded_by": "x", "grades": [{"quiz_id": 1, "question_id": "q", "feedback": %s}]}'
    for text in ('"", "score": NaN', '"", "score": 1e999', r'"\ud800", "score": 1'):
        head = {"Content-Type": "application/json"}
        reply = client.post("/api/agent/grades", content=raw % text, headers=head)
        assert reply.status_code == 422 and "input" not in reply.text
    assert snapshot(store) == state


def test_a_long_list_comes_in_parts(store: SqliteStore, monkeypatch) -> None:
    submitted(store)
    monkeypatch.setattr("recholl.api.agent.PAGE", 1)
    reply = api(store, issue(store)).get("/api/agent/pending")
    assert len(reply.json()["answers"]) == 1 and reply.json()["more_answers"] == 1
    assert reply.headers["cache-control"] == "no-store"


def test_a_grade_from_the_agent_during_the_ais_round(store: SqliteStore) -> None:
    """The first call is under way: its result is dropped. The second is never paid for."""
    quiz_id = submitted(store)
    client = api(store, issue(store))
    grades, reviews = grade_all(client), reps(store)
    ai = FakeProvider(score=1)
    ai.during = lambda: client.post("/api/agent/grades", json=grades)
    done = quiz.grade_pending(store, ai, quiz_id, lambda: MORNING)
    assert done.graded == () and len(ai.requests) == 1
    assert [a.score for a in open_rows(store, quiz_id)] == [0.5, 0.5]
    assert reps(store) == reviews + 2


def test_what_was_saved_is_told_even_if_a_later_grade_fails(store, monkeypatch) -> None:
    submitted(store)
    client = api(store, issue(store))
    grades, real, calls = grade_all(client), quiz.save_agent_grade, []

    def second_fails(*args) -> bool:
        calls.append(1)
        if len(calls) == 2:
            raise RuntimeError("disk full")
        return real(*args)

    monkeypatch.setattr(quiz, "save_agent_grade", second_fails)
    with pytest.raises(RuntimeError):
        client.post("/api/agent/grades", json=grades)
    assert ": 1." in store.notices()[0].text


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
        [message] = chat.say("/agent")
        text = message.text
        token = re.search(r"<code>(rcla_[\w-]+)</code>", text)[1]  # Telegram copies it on a tap
        assert message.parse_mode == "HTML"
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

    def client(**options) -> TestClient:
        assert options["trust_env"] is False and options["follow_redirects"] is False
        return TestClient(app)

    monkeypatch.setattr(agent.httpx2, "Client", client)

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
    file = tmp_path / "grades.json"
    file.write_text(json.dumps(grades[:1] + [dict(grades[1], score=float("nan"))]))
    said.append(cli("grade", "--by", "x", str(file)))
    assert said[-1][0] == 2 and "grades.1.score" in said[-1][1] and file.exists()
    file.write_text(json.dumps(grades[:1]))
    said.append(cli("grade", "--by", "x", str(file)))
    assert said[-1] == (0, "graded=1 skipped=0\n") and not file.exists()
    said.append(cli("grade", "--by", "x", typed=json.dumps(grades)))
    assert said[-1][0] == 0 and "graded=1 skipped=1" in said[-1][1]
    assert cli("grade", "--by", "x", typed="[")[0] == 2
    revoke(store)
    said.append(cli("pull", str(tmp_path)))
    assert said[-1][0] == 2 and "refused the token" in said[-1][1]
    assert token not in str(said) + caplog.text and token not in repr(agent.load_login())


@pytest.mark.parametrize("body", ["[]", "x", '{"answers": 5}', '{"decisions": null}'])
def test_a_strange_reply_is_an_error_message(monkeypatch, body: str) -> None:
    real = agent.httpx2.Client
    reply = agent.httpx2.MockTransport(lambda _: agent.httpx2.Response(200, text=body))
    monkeypatch.setattr(agent.httpx2, "Client", lambda **o: real(transport=reply, **o))
    with pytest.raises(agent.AgentError, match="unexpected reply"):
        agent.call(agent.make_login("http://x", "rcla_12345678"), "GET", "/pending", PendingOut)


def test_an_address_that_cannot_be_called_is_an_error_message() -> None:
    login = agent.make_login(f"http://{'a' * 70}.invalid", "rcla_12345678")
    with pytest.raises(agent.AgentError, match="can't reach"):
        agent.call(login, "GET", "/pending", PendingOut)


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
    reply = PendingOut.model_validate(client.get("/api/agent/pending").json())
    return agent.apply_decisions(vault.up, reply.decisions)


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
    other = Decision(note_path="b.md", quote=BAD, line=1, status="open")
    assert agent.apply_decisions(vault.up, [other]) == 0


def test_one_decision_changes_one_of_two_overlapping_issues(vault: Checked) -> None:
    vault.report(("fruits[1]", "open"), ("print(fruits[1])", "open"))
    vault.go()
    row = next(r for r in vault.store.note_issues() if r.quote == "fruits[1]")
    set_status(vault.store, row.id, "dismissed")
    assert (pulled(vault), in_report(vault)) == (1, ["dismissed", "open"])
    vault.go()
    assert sorted(i[3] for i in vault.issues() if i[3] != "fixed") == ["dismissed", "open"]


def test_of_two_equal_lines_the_decided_one_changes(vault: Checked) -> None:
    text = f"# One\n\n{BAD}\nand\n{BAD}\n"
    vault.write("a.md", text)
    vault.report((BAD, "open"), (BAD, "open"))
    data = json.loads((vault.up / NOTE_ISSUES).read_text())
    data["notes"][0]["issues"][1]["line"] = 5
    vault.write(NOTE_ISSUES, json.dumps(data))
    second = Decision(note_path="a.md", quote=BAD, line=5, status="dismissed")
    assert agent.apply_decisions(vault.up, [second]) == 1
    assert in_report(vault) == ["open", "dismissed"]


def test_an_undo_holds_while_the_older_dismissal_is_not_pushed_yet(vault: Checked) -> None:
    [row] = vault.store.note_issues()
    set_status(vault.store, row.id, "dismissed")
    before = (vault.up / NOTE_ISSUES).read_text()
    pulled(vault)
    later = (vault.up / NOTE_ISSUES).read_text()
    vault.write(NOTE_ISSUES, before)
    set_status(vault.store, row.id, "open")
    vault.go()  # the server still sees the report from before
    vault.write(NOTE_ISSUES, later)
    vault.go()
    assert vault.issues()[0][3] == "open"


def test_after_an_undo_the_owner_can_still_tell_the_agent(vault: Checked) -> None:
    """Also when the note changed meanwhile, so the report's entry is an old one."""
    [row] = vault.store.note_issues()
    set_status(vault.store, row.id, "dismissed")
    pulled(vault)
    vault.go()
    set_status(vault.store, row.id, "open")
    vault.write("a.md", NOTE + "\nOne more line.\n")
    vault.go()
    assert pulled(vault) == 1
    vault.go()
    vault.report((BAD, "dismissed"))
    assert pulled(vault) == 0
    vault.go()
    assert vault.issues()[0][3] == "dismissed"


def test_an_undone_and_then_fixed_issue_is_not_dismissed(vault: Checked) -> None:
    [row] = vault.store.note_issues()
    for status in ("dismissed", "open", "fixed"):
        set_status(vault.store, row.id, status)
        if status == "dismissed":
            pulled(vault)
            vault.go()
    vault.write("b.md", "# Other\n\nchanged\n")
    vault.go()
    assert vault.issues()[0][3] == "open"  # the line is still there: asked again


def test_a_new_decision_replaces_the_undo_and_ids_are_not_inherited(vault: Checked) -> None:
    [row] = vault.store.note_issues()
    for status in ("dismissed", "open", "dismissed"):
        set_status(vault.store, row.id, status)
    assert [d.status for d in decisions(vault.store)] == ["dismissed"]
    assert vault.store.sync_value(UNDONE) == "[]"
    set_status(vault.store, row.id, "open")
    note = vault.store.note_by_path("a.md")
    vault.store.save_note(replace(note, status="ignored"))
    assert decisions(vault.store) == []  # nothing of an ignored note is sent
    vault.store.save_note(note)
    tell_decisions(vault.store)
    forget_notes(vault.store, lambda path: path == "a.md")
    assert (vault.store.sync_value(UNDONE), vault.store.sync_value(TOLD)) == ("[]", "{}")


def test_the_report_can_be_finished_after_a_decision_on_an_old_entry(vault: Checked) -> None:
    [row] = vault.store.note_issues()
    vault.write("a.md", NOTE + "\nOne more line.\n")
    commit_all(vault.up)
    set_status(vault.store, row.id, "dismissed")
    assert pulled(vault) == 1
    assert tidy(vault.up, load_report(vault.up), committed_report(vault.up))[1] == []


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
    store.set_setting("questions_per_day", "0")
    assert cards_to_ask_about(store, DAY1) == []
    store.set_setting("questions_per_day", "10")
    for note in store.notes()[1:]:
        store.save_note(replace(note, status="ignored"))
    assert len(cards_to_ask_about(store, DAY1)) == 5  # 20 questions, 70 wanted
    assert api(store, issue(store)).get("/api/agent/pending").json()["cards"]

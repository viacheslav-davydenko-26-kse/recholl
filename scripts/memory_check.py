"""M9 Accept: peak memory during sync, generation and the quiz is at most 512 MB.

Runs inside a container of its own (docs/dev.md → "Measuring memory"), never on the owner's data.
It is the real server with the real notes repo and AI provider; only Telegram is faked. The daily
job pulls the notes, sends the cards and writes questions; meanwhile a quiz is taken over HTTP and
its open answers are graded. **Paid:** about a cent, at most AI_MONTHLY_BUDGET_USD a run;
the owner's server doesn't count it. Exit code 0 only if everything ran and the peak is within
the limit.
"""

import asyncio
import json
import os
import signal
import threading
import time
import urllib.request
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.methods import GetMe, GetUpdates, SendMessage
from aiogram.types import Chat, Message, User

from recholl import serve
from recholl.api.web_auth import issue
from recholl.generate.server import GenerateRun, generate_missing
from recholl.srs.day import selectable_cards
from recholl.store.sqlite import SqliteStore, data_dir

CARDS = int(
    os.environ.get("CARDS", "2")
)  # to write questions for: about 9 s each, memory stays flat
PORT = 8000
LIMIT = 512  # MiB
DEADLINE = 600  # seconds for the whole run
CGROUP = Path("/sys/fs/cgroup")
stage = "start, sync and reminder"
peaks: dict[str, float] = {}  # MiB per stage, page cache left out as `docker stats` does
generated: list[GenerateRun] = []
passed = False


class FakeTelegram(BaseSession):
    async def make_request(self, bot, method, timeout=None):
        if isinstance(method, GetMe):
            return User(id=1, is_bot=True, first_name="bot", username="test_bot")
        if isinstance(method, GetUpdates):
            await asyncio.sleep(1)
            return []
        if isinstance(method, SendMessage):
            chat = Chat(id=method.chat_id, type="private")
            return Message(message_id=1, date=datetime.now(UTC), chat=chat)
        return True

    async def stream_content(self, *args, **kwargs):
        yield b""

    async def close(self) -> None:
        pass


def sample() -> None:
    while True:
        stat = dict(line.split() for line in (CGROUP / "memory.stat").read_text().splitlines())
        used = int((CGROUP / "memory.current").read_text()) - int(stat["inactive_file"])
        peaks[stage] = max(peaks.get(stage, 0), used / 2**20)
        time.sleep(0.1)


def generate(store, *args) -> None:
    """Most cards already have questions: retire those of CARDS cards to write them anew, but not
    today's quiz. Cards that had none are asked about too."""
    global stage
    stage = "generation and a quiz"
    active = [q for n in store.notes() for q in store.questions(n.id) if q.status == "active"]
    quiz = set(store.quizzes()[0].question_ids)
    covered = {c for q in active for c in q.card_ids}
    in_quiz = {c for q in active if q.id in quiz for c in q.card_ids}
    cards = [c.id for c in selectable_cards(store)]
    drop = set([c for c in cards if c in covered - in_quiz][:CARDS])
    with store.transaction():
        for q in active:
            if drop & set(q.card_ids) and q.id not in quiz:
                store.save_question(replace(q, status="retired"))
    generated.append(generate_missing(store, *args))


def call(token: str, method: str, path: str, body: object = None) -> dict:
    request = urllib.request.Request(
        f"http://127.0.0.1:{PORT}/api{path}",
        None if body is None else json.dumps(body).encode(),
        {"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        method=method,
    )
    with urllib.request.urlopen(request, timeout=60) as reply:
        return json.load(reply)


def take_quiz(store: SqliteStore, day: str) -> str:
    token = issue(store, datetime.now(UTC))
    quiz_id = call(token, "GET", "/today")["quiz_id"]
    call(token, "POST", f"/days/{day}/read")
    quiz = call(token, "POST", f"/quiz/{quiz_id}/start")["quiz"]
    while question := quiz["next"]:
        given = (question["options"] or ["It depends on the context, as the note explains."])[0]
        body = {"question_id": question["id"], "given": given}
        quiz = call(token, "POST", f"/quiz/{quiz_id}/answer", body)["quiz"]
    call(token, "POST", f"/quiz/{quiz_id}/submit")
    while (results := call(token, "GET", f"/quiz/{quiz_id}/results"))["grading"]:
        time.sleep(0.5)
    graded = [i for i in results["items"] if i["type"] == "open" and i["score"] is not None]
    return f"quiz: {len(results['items'])} answers, {len(graded)} graded by the AI"


def drive() -> None:
    """The owner: waits for the reminder, takes the quiz, then stops the server."""
    global stage, passed
    end = time.monotonic() + DEADLINE

    def wait() -> None:
        if time.monotonic() > end:
            raise TimeoutError("the server didn't finish its daily job; see the log above")
        time.sleep(0.5)

    try:
        store = SqliteStore.open_default()
        while True:  # the date is read each time: the start may be just before midnight
            day = datetime.now(UTC).date().isoformat()
            if (row := store.daily_session(day)) is not None and row.sent_at is not None:
                break
            wait()
        print(take_quiz(store, day))
        while not generated:
            wait()
        stage = "after"
        time.sleep(5)
        for name, mib in peaks.items():
            print(f"peak, {name}: {mib:.0f} MiB")
        raw = int((CGROUP / "memory.peak").read_text()) / 2**20
        print(f"peak with the page cache (memory.peak): {raw:.0f} MiB")
        run = generated[0]
        print(f"generation: {run.written} cards, {run.questions} questions, {run.calls} calls")
        cost = sum(float(u["cost"]) for u in store.dump(["ai_usage"])["ai_usage"])
        print(f"AI cost: ${cost:.4f}", flush=True)
        passed = run.written > 0 and max(peaks.values()) <= LIMIT
    finally:
        os.kill(os.getpid(), signal.SIGTERM)


def main() -> int:
    if any(data_dir().glob("recholl.sqlite3*")):
        print("This needs an empty data folder of its own.")
        return 2
    os.environ |= {
        "TELEGRAM_BOT_TOKEN": "1:" + "A" * 35,  # made up: nothing is sent to Telegram
        "OWNER_CHAT_ID": "1",
        "GENERATION_MODE": "server_api",
        "GENERATION_TIMING": "batch_on_pull",
    }
    serve.Bot = lambda token: Bot(token, session=FakeTelegram())
    serve.generate_missing = generate
    now = datetime.now(UTC)
    store = SqliteStore.open_default()
    store.set_setting("timezone", "UTC")
    store.set_setting("notify_time", f"{now + timedelta(minutes=1):%H:%M}")
    store.set_setting("notify_set_at", now.isoformat())
    store.close()
    threading.Thread(target=sample, daemon=True).start()
    threading.Thread(target=drive, daemon=True).start()
    code = serve.main("127.0.0.1", PORT)
    print("PASS" if passed else "FAIL")
    return code or int(not passed)


if __name__ == "__main__":
    raise SystemExit(main())

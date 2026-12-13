"""M5a: the single process starts and stops cleanly."""

import asyncio
import signal
from pathlib import Path

import httpx2
import pytest
from aiogram import Bot
from aiogram.methods import GetMe, GetUpdates, TelegramMethod
from aiogram.types import User
from test_bot import OWNER, TOKEN, FakeSession

from recholl import serve
from recholl.store.sqlite import SqliteStore


class PollingSession(FakeSession):
    async def make_request(self, bot: Bot, method: TelegramMethod, timeout: int | None = None):
        if isinstance(method, GetMe):
            return User(id=1, is_bot=True, first_name="bot", username="test_bot")
        if isinstance(method, GetUpdates):
            self.calls.append(method)
            await asyncio.sleep(0.05)
            return []
        return await super().make_request(bot, method, timeout)


@pytest.mark.parametrize("with_bot", [True, False])
def test_serve_answers_polls_and_stops_on_a_signal(tmp_path: Path, with_bot: bool) -> None:
    store = SqliteStore(tmp_path / "db.sqlite3")
    session = PollingSession()
    before = signal.getsignal(signal.SIGTERM)

    async def go() -> int:
        server = serve.build_server(store, "127.0.0.1", 0)
        assert not server.config.access_log
        bot = Bot(TOKEN, session=session) if with_bot else None
        task = asyncio.create_task(serve.run(server, store, bot, OWNER))
        for _ in range(200):
            await asyncio.sleep(0.05)
            if server.started and (not with_bot or session.calls):
                break
        port = server.servers[0].sockets[0].getsockname()[1]
        async with httpx2.AsyncClient() as client:
            assert (await client.get(f"http://127.0.0.1:{port}/health")).status_code == 200
        signal.raise_signal(signal.SIGTERM)
        return await asyncio.wait_for(task, timeout=20)

    assert asyncio.run(go()) == 0
    assert any(isinstance(c, GetUpdates) for c in session.calls) is with_bot
    assert signal.getsignal(signal.SIGTERM) == before


def test_main_refuses_a_token_without_a_chat_id(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", TOKEN)
    monkeypatch.setenv("OWNER_CHAT_ID", "")
    assert serve.main("127.0.0.1", 0) == 2
    err = capsys.readouterr().err
    assert "OWNER_CHAT_ID" in err and TOKEN not in err


def test_no_repo_means_no_sync(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NOTES_REPO_URL", raising=False)
    assert serve.sync_job(None) is None  # type: ignore[arg-type]

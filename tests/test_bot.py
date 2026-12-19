"""M5a: the owner check, /start, /settings and "Read it", with a fake Bot API."""

import asyncio
import logging
from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from itertools import count
from pathlib import Path

import pytest
from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.exceptions import TelegramBadRequest
from aiogram.methods import (
    AnswerCallbackQuery,
    EditMessageReplyMarkup,
    SendMessage,
    TelegramMethod,
)
from aiogram.types import Chat, Message, Update
from test_srs import DAY1, MORNING, cid, seed_store

from recholl import daily, quiz
from recholl.ai.redact import MASK
from recholl.bot.app import build_dispatcher
from recholl.bot.config import BotConfig, BotConfigError
from recholl.bot.quiz import _check
from recholl.i18n import MESSAGES
from recholl.store.sqlite import SqliteStore

OWNER, STRANGER = 111222333, 999888777
TOKEN = "1234567890" + ":" + "A" * 35  # built here so no token-shaped text is in the repo


class FakeSession(BaseSession):
    """Records every Bot API call instead of sending it."""

    def __init__(self) -> None:
        super().__init__()
        self.calls: list[TelegramMethod] = []
        self.fail: Exception | None = None
        self.not_modified = False
        self.refuse = lambda method: False  # which calls Telegram turns down

    async def make_request(self, bot: Bot, method: TelegramMethod, timeout: int | None = None):
        self.calls.append(method)
        if self.fail:
            raise self.fail
        if self.refuse(method):
            raise TelegramBadRequest(method=method, message="query is too old")
        if isinstance(method, EditMessageReplyMarkup) and self.not_modified:
            raise TelegramBadRequest(method=method, message="message is not modified")
        if isinstance(method, SendMessage):
            chat = Chat(id=method.chat_id, type="private")
            return Message(message_id=len(self.calls), date=datetime.now(UTC), chat=chat)
        return True

    async def stream_content(self, *args, **kwargs) -> AsyncGenerator[bytes, None]:
        yield b""

    async def close(self) -> None:
        pass


class Chatting:
    def __init__(self, store: SqliteStore, now: datetime = MORNING, adapter=None) -> None:
        self.store = store
        self.session = FakeSession()
        self.bot = Bot(TOKEN, session=self.session)
        self.dp = build_dispatcher(store, OWNER, clock=lambda: now, adapter=adapter)
        self.ids = count(1)

    def _feed(self, update: dict) -> list[TelegramMethod]:
        before = len(self.session.calls)
        parsed = Update.model_validate({"update_id": next(self.ids)} | update)
        asyncio.run(self.dp.feed_update(self.bot, parsed))
        return self.session.calls[before:]

    def _message(self, text: str, user: int, chat: int, kind: str, lang: str) -> dict:
        entity = [{"type": "bot_command", "offset": 0, "length": len(text.split()[0])}]
        return {
            "message_id": next(self.ids),
            "date": 1,  # 0 would mean an inaccessible message
            "chat": {"id": chat, "type": kind},
            "from": {"id": user, "is_bot": False, "first_name": "x", "language_code": lang},
            "text": text,
            "entities": entity if text.startswith("/") else [],
        }

    def say(self, text: str, user: int = OWNER, chat: int | None = None, lang: str = "en"):
        chat = user if chat is None else chat
        kind = "private" if chat > 0 else "group"
        return self._feed({"message": self._message(text, user, chat, kind, lang)})

    def edit(self, text: str, user: int):
        return self._feed({"edited_message": self._message(text, user, user, "private", "en")})

    def tap(self, data: str, user: int = OWNER, chat: int | None = None, lang: str = "en"):
        chat = user if chat is None else chat
        kind = "private" if chat > 0 else "group"
        query = {
            "id": str(next(self.ids)),
            "chat_instance": "1",
            "data": data,
            "from": {"id": user, "is_bot": False, "first_name": "x", "language_code": lang},
            "message": self._message("buttons", 42, chat, kind, lang),
        }
        return self._feed({"callback_query": query})


@pytest.fixture
def store(tmp_path: Path) -> SqliteStore:
    return seed_store(tmp_path / "db.sqlite3")


@pytest.fixture
def chat(store: SqliteStore) -> Chatting:
    return Chatting(store)


def texts(calls: list[TelegramMethod]) -> list[str]:
    return [c.text for c in calls if isinstance(c, SendMessage)]


def snapshot(store: SqliteStore) -> list[str]:
    return list(store._db.iterdump())


@pytest.mark.parametrize(
    ("user", "where"),
    [(STRANGER, STRANGER), (OWNER, -100500), (STRANGER, -100500), (STRANGER, OWNER)],
    ids=["stranger", "owner-in-group", "stranger-in-group", "stranger-in-owner-chat"],
)
def test_a_non_owner_gets_no_reply_and_changes_nothing(
    chat: Chatting, user: int, where: int
) -> None:
    daily.get_or_create_session(chat.store, DAY1)
    quiz.start(chat.store, 1)
    question = chat.store.question(chat.store.quiz(1).question_ids[0])
    before = snapshot(chat.store)
    calls = []
    for data in ("qs:1", f"qa:1:0:0:{_check(question)}", "qc:1:0:1", "qe:1:0:1", "qx:1", "qg:1"):
        calls += chat.tap(data, user=user, chat=where)
    for text in ("/start", "/settings", "/web", "/web revoke", "09:00", "hello"):
        calls += chat.say(text, user=user, chat=where)
    for data in (f"read:{DAY1}", "s:notify_time:09:00", "e:cards_per_day:3", "o:language"):
        calls += chat.tap(data, user=user, chat=where)
    assert calls == [] and snapshot(chat.store) == before
    assert not chat.dp.fsm.storage.storage  # no dialog state, not even an empty record


def test_a_stranger_cannot_touch_the_owners_setup(chat: Chatting) -> None:
    chat.say("/start")
    assert chat.say("10:00", user=STRANGER) == []
    assert chat.edit("10:00", user=STRANGER) == []
    chat.say("09:15")
    chat.tap("s:timezone:Europe/Kyiv")
    chat.tap("s:language:en")
    assert daily.read_settings(chat.store).notify_time == "09:15"


def test_setup_saves_all_three_at_the_end(chat: Chatting) -> None:
    asked = texts(chat.say("/start", lang="uk"))
    assert asked == [MESSAGES["uk"]["welcome"], MESSAGES["uk"]["ask_time"]]
    assert texts(chat.say("9 o'clock", lang="uk")) == [MESSAGES["uk"]["bad_time"]]
    assert texts(chat.say("9:00", lang="uk")) == [MESSAGES["uk"]["ask_timezone"]]
    assert texts(chat.say("Mars/Base", lang="uk")) == [MESSAGES["uk"]["bad_timezone"]]
    calls = chat.tap("s:timezone:Europe/Warsaw", lang="uk")
    assert texts(calls) == [MESSAGES["uk"]["ask_language"]]
    buttons = calls[-1].reply_markup.inline_keyboard[0]
    assert [b.callback_data for b in buttons] == ["s:language:uk", "s:language:en"]
    assert chat.store.setting("notify_time") is None  # nothing is saved half-way
    done = texts(chat.tap("s:language:uk", lang="uk"))[0]
    assert done.startswith(MESSAGES["uk"]["setup_done"]) and "Europe/Warsaw" in done
    saved = daily.read_settings(chat.store)
    assert (saved.notify_time, saved.timezone, saved.language) == ("09:00", "Europe/Warsaw", "uk")


@pytest.mark.parametrize(("code", "lang"), [("uk", "uk"), ("en-GB", "en"), ("de", "en")])
def test_the_first_language_follows_telegram(chat: Chatting, code: str, lang: str) -> None:
    assert texts(chat.say("/start", lang=code))[0] == MESSAGES[lang]["welcome"]


def test_old_setup_buttons_change_nothing(chat: Chatting) -> None:
    assert texts(chat.tap("s:notify_time:07:00")) == [MESSAGES["en"]["start_again"]]
    chat.say("/start")
    chat.tap("s:notify_time:07:00")
    assert chat.tap("s:notify_time:08:00")[1:] == []  # answered already: only the tap ack
    assert chat.tap("e:cards_per_day:3")[1:] == []
    assert chat.store.setting("cards_per_day") is None


@pytest.mark.parametrize(
    ("field", "value", "expected"),
    [
        ("notify_time", "20:00", "20:00"),
        ("timezone", "Europe/London", "Europe/London"),
        ("language", "uk", "uk"),
        ("cards_per_day", "3", 3),
        ("questions_per_day", "15", 15),
    ],
)
def test_settings_changes_one_setting(
    chat: Chatting, field: str, value: str, expected: object
) -> None:
    buttons = chat.say("/settings")[-1].reply_markup.inline_keyboard
    assert f"o:{field}" in [b.callback_data for row in buttons for b in row]
    offered = chat.tap(f"o:{field}")[-1].reply_markup.inline_keyboard
    assert all(b.callback_data.startswith(f"e:{field}:") for row in offered for b in row)
    reply = texts(chat.tap(f"e:{field}:{value}"))[0]
    lang = "uk" if field == "language" else "en"
    assert reply.startswith(MESSAGES[lang]["saved"])
    assert getattr(daily.read_settings(chat.store), field) == expected


def test_a_typed_value_is_checked(chat: Chatting) -> None:
    chat.tap("o:questions_per_day")
    for bad in ("many", "51", "-1"):
        assert texts(chat.say(bad)) == [MESSAGES["en"]["bad_questions"]]
    chat.say("7")
    assert daily.read_settings(chat.store).questions_per_day == 7
    assert texts(chat.say("7")) == [MESSAGES["en"]["help"]]  # the question is closed


def test_read_it_counts_once_and_removes_the_button(chat: Chatting) -> None:
    daily.get_or_create_session(chat.store, DAY1)
    first = chat.tap(f"read:{DAY1}")
    assert first[0].text == MESSAGES["en"]["read_done"]
    assert first[1].text == MESSAGES["en"]["quiz_offer"]
    assert isinstance(first[2], EditMessageReplyMarkup) and first[2].reply_markup is None
    second = chat.tap(f"read:{DAY1}")
    assert isinstance(second[0], AnswerCallbackQuery)
    assert second[0].text == MESSAGES["en"]["read_already"]
    assert [chat.store.review_state(cid(n)).reps for n in (0, 1)] == [1, 1]
    chat.session.not_modified = True  # Telegram's reply to a double tap
    chat.tap(f"read:{DAY1}")
    assert chat.tap("read:2030-01-01")[0].text == MESSAGES["en"]["read_unknown"]


def test_before_setup_settings_shows_and_keeps_telegrams_language(chat: Chatting) -> None:
    assert "Мова: Українська" in texts(chat.say("/settings", lang="uk"))[0]
    chat.tap("e:cards_per_day:3", lang="uk")
    assert chat.store.setting("language") == "uk"


def test_an_old_settings_button_does_not_end_the_setup(chat: Chatting) -> None:
    chat.say("/start")
    chat.say("09:00")
    assert len(chat.tap("o:cards_per_day")) == 1  # only the tap ack
    chat.tap("s:timezone:Europe/Kyiv")
    chat.tap("s:language:en")
    assert chat.store.setting("notify_time") == "09:00"


def test_the_token_stays_out_of_logs_when_a_call_fails(
    chat: Chatting, caplog: pytest.LogCaptureFixture
) -> None:
    BotConfig.from_env({"TELEGRAM_BOT_TOKEN": TOKEN, "OWNER_CHAT_ID": str(OWNER)})
    chat.session.fail = ConnectionError(f"POST https://api.telegram.org/bot{TOKEN}/sendMessage")
    with caplog.at_level(logging.DEBUG):
        try:
            chat.say("/settings")
        except ConnectionError:
            logging.getLogger("aiogram.event").exception("update failed")
        logging.getLogger("aiogram.event").error("chat %s not found", OWNER)
    assert "update failed" in caplog.text and TOKEN not in caplog.text
    assert str(OWNER) not in caplog.text and MASK in caplog.text


def test_bot_config() -> None:
    assert BotConfig.from_env({}) is None
    assert BotConfig.from_env({"OWNER_CHAT_ID": "5"}) is None
    cfg = BotConfig.from_env({"TELEGRAM_BOT_TOKEN": TOKEN, "OWNER_CHAT_ID": str(OWNER)})
    assert cfg.owner_chat_id == OWNER
    assert TOKEN not in repr(cfg) and str(OWNER) not in repr(cfg)
    for chat_id in ("", "-100500", "@me", "0"):
        with pytest.raises(BotConfigError) as info:
            BotConfig.from_env({"TELEGRAM_BOT_TOKEN": TOKEN, "OWNER_CHAT_ID": chat_id})
        assert TOKEN not in str(info.value)
    with pytest.raises(BotConfigError) as info:
        BotConfig.from_env({"TELEGRAM_BOT_TOKEN": "nonsense-value", "OWNER_CHAT_ID": "5"})
    assert "nonsense-value" not in str(info.value)

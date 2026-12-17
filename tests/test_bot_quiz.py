"""M5b: the quiz in the chat, with a fake Bot API."""

import asyncio
import json
import re
from dataclasses import replace
from datetime import timedelta
from html import unescape
from pathlib import Path

import pytest
from aiogram.methods import AnswerCallbackQuery, EditMessageReplyMarkup, SendMessage
from test_bot import OWNER, Chatting, texts
from test_reminder import Clock, reminder, sent, set_up
from test_srs import DAY1, MORNING, seed_store

from recholl import daily, quiz
from recholl.i18n import MESSAGES
from recholl.store.protocol import ReviewState
from recholl.store.sqlite import SqliteStore

EN = MESSAGES["en"]


@pytest.fixture
def store(tmp_path: Path) -> SqliteStore:
    return seed_store(tmp_path / "db.sqlite3")


@pytest.fixture
def chat(store: SqliteStore) -> Chatting:
    return Chatting(store)


def begin(chat: Chatting, day=DAY1) -> tuple[int, list]:
    """Read the day's cards and tap Start, as the owner does. (quiz ID, the first question)"""
    daily.get_or_create_session(chat.store, day)
    offer = next(c for c in chat.tap(f"read:{day}") if isinstance(c, SendMessage))
    start = offer.reply_markup.inline_keyboard[0][0]
    assert start.text == "Start quiz (10)"
    return int(start.callback_data[3:]), chat.tap(start.callback_data)


def buttons(calls: list) -> list:
    """The buttons of the last message sent."""
    markup = [c for c in calls if isinstance(c, SendMessage)][-1].reply_markup
    return markup.inline_keyboard[0] if markup else []


def listed(calls: list) -> dict[str, str]:
    """Option number -> option text, as the message shows them."""
    return dict(re.findall(r"^([0-9])\. (.+)$", texts(calls)[-1], re.M))


def finish(chat: Chatting, calls: list, text: str = "my answer") -> tuple[list, list[str]]:
    """Answer to the end: (the calls with the submit button, what was given)."""
    given = []
    while buttons(calls)[:1] == [] or not buttons(calls)[0].callback_data.startswith("qx:"):
        if shown := buttons(calls):
            button = shown[len(given) % len(shown)]
            given.append(listed(calls)[button.text])
            calls = chat.tap(button.callback_data)
        else:
            given.append(f"{text} {len(given)}")
            calls = chat.tap(buttons(chat.say(given[-1]))[0].callback_data)
    return calls, given


def to_open(chat: Chatting, quiz_id: int, calls: list) -> list:
    """Answer choices until an open question is asked."""
    while shown := buttons(calls):
        calls = chat.tap(shown[0].callback_data)
    assert quiz.load(chat.store, quiz_id).next.question.type == "open"
    return calls


def test_accept1_and_3_a_ten_question_quiz_without_a_key(chat: Chatting) -> None:
    quiz_id, calls = begin(chat)
    assert "Question 1 of 10" in texts(calls)[-1]
    calls, given = finish(chat, calls)
    rows = chat.store.answers(quiz_id)
    assert [r.given for r in rows] == given and len(given) == 10
    assert tuple(r.question_id for r in rows) == chat.store.quiz(quiz_id).question_ids
    assert sum(r.given.startswith("my answer") for r in rows) == 2

    results = "\n".join(texts(chat.tap(buttons(calls)[0].callback_data)))
    right = sum(r.score == 1 for r in rows)
    assert f"Multiple choice: {right} of 8 right." in results
    assert results.count(EN["quiz_reference"]) == results.count(EN["quiz_not_graded"]) == 2
    open_rows = [r for r in chat.store.answers(quiz_id) if r.given.startswith("my answer")]
    assert [r.score for r in open_rows] == [None, None] and chat.store.usage_rows() == []


def test_accept2_only_the_confirmed_text_is_stored(chat: Chatting) -> None:
    quiz_id, calls = begin(chat)
    to_open(chat, quiz_id, calls)
    count = len(chat.store.answers(quiz_id))
    old_confirm, old_edit = buttons(chat.say("first try"))
    assert texts(chat.tap(old_edit.callback_data)) == [EN["quiz_edit"]]
    confirm, _ = buttons(chat.say("second try"))
    assert chat.tap(old_confirm.callback_data)[0].text == EN["quiz_newer_text"]
    assert len(chat.store.answers(quiz_id)) == count
    chat.tap(confirm.callback_data)
    rows = chat.store.answers(quiz_id)
    assert len(rows) == count + 1 and rows[-1].given == "second try" and rows[-1].score is None
    again = chat.tap(confirm.callback_data)
    assert again[0].text == EN["quiz_already"] and texts(again) == []
    assert chat.store.answers(quiz_id) == rows


def test_a_double_tap_is_one_answer(chat: Chatting) -> None:
    quiz_id, calls = begin(chat)
    while not buttons(calls):
        calls = chat.tap(buttons(chat.say("x"))[0].callback_data)
    first, other = buttons(calls)[:2]
    edits = [c for c in chat.tap(first.callback_data) if isinstance(c, EditMessageReplyMarkup)]
    assert edits[0].reply_markup.inline_keyboard[0][0].text == f"✓ {first.text}"
    before = chat.store.answers(quiz_id), list(chat.store._rows("SELECT * FROM review_state"))
    for button in (first, other):
        repeat = chat.tap(button.callback_data)
        assert repeat[0].text == EN["quiz_already"] and len(repeat) == 1
    after = chat.store.answers(quiz_id), list(chat.store._rows("SELECT * FROM review_state"))
    assert after == before


def test_submit_twice_shows_the_results_once(chat: Chatting) -> None:
    _, calls = begin(chat)
    calls, _ = finish(chat, calls)
    data = buttons(calls)[0].callback_data
    assert texts(chat.tap(data))
    assert [c.text for c in chat.tap(data)] == [EN["quiz_submitted"]]
    assert texts(chat.tap(data.replace("qx", "qs")))  # Start shows the results again


def test_a_restart_in_the_middle(chat: Chatting, tmp_path: Path) -> None:
    quiz_id, calls = begin(chat)
    to_open(chat, quiz_id, calls)
    confirm = buttons(chat.say("typed before the restart"))[0].callback_data
    saved = chat.store.answers(quiz_id)

    again = Chatting(SqliteStore(tmp_path / "db.sqlite3"))
    lost = again.tap(confirm)
    assert lost[0].text == EN["quiz_draft_lost"] and EN["quiz_type_answer"] in texts(lost)[-1]
    assert again.store.answers(quiz_id) == saved
    calls = again.tap(buttons(again.say("typed again"))[0].callback_data)
    finish(again, calls)
    assert len(again.store.answers(quiz_id)) == 10


def test_changed_options_ask_again(chat: Chatting) -> None:
    quiz_id, calls = begin(chat)
    while not buttons(calls):
        calls = chat.tap(buttons(chat.say("x"))[0].callback_data)
    question = quiz.load(chat.store, quiz_id).next.question
    count = len(chat.store.answers(quiz_id))
    chat.store.save_question(replace(question, options='["a", "new", "newer"]'))
    calls = chat.tap(buttons(calls)[0].callback_data)
    assert calls[0].text == EN["quiz_changed"] and "newer" in texts(calls)[-1]
    assert len(chat.store.answers(quiz_id)) == count


def test_an_open_question_that_goes_stale_before_confirm(chat: Chatting) -> None:
    quiz_id, calls = begin(chat)
    to_open(chat, quiz_id, calls)
    question = quiz.load(chat.store, quiz_id).next.question
    confirm = buttons(chat.say("too late"))[0].callback_data
    chat.store.save_question(replace(question, status="stale"))
    calls = chat.tap(confirm)
    assert calls[0].text == EN["quiz_changed"] and len(texts(calls)) == 1
    assert "too late" not in [a.given for a in chat.store.answers()]


def test_typed_text_goes_to_settings_first_and_to_help_without_a_quiz(chat: Chatting) -> None:
    assert texts(chat.say("hello")) == [EN["help"]]
    quiz_id, calls = begin(chat)
    to_open(chat, quiz_id, calls)
    chat.tap("o:questions_per_day")
    chat.say("7")
    assert daily.read_settings(chat.store).questions_per_day == 7
    assert texts(chat.say("my text")) == [EN["quiz_confirm"]]
    chat.tap("o:questions_per_day")  # left open, then back to the quiz
    chat.tap(f"qs:{quiz_id}")
    assert texts(chat.say("my text")) == [EN["quiz_confirm"]]


def test_a_newer_quiz_closes_the_older_one(chat: Chatting) -> None:
    old, calls = begin(chat)
    chat.tap(buttons(calls)[0].callback_data if buttons(calls) else f"qs:{old}")
    _, calls = begin(chat, DAY1 + timedelta(days=1))
    said = texts(calls)
    assert said[0] == EN["quiz_old_closed"] and "Results for 07.12.2026" in said[1]
    assert "Question 1 of 10" in said[-1]


def test_a_day_with_a_quiz_and_no_cards(store: SqliteStore) -> None:
    """M5a gap: such a day said only "no cards"."""
    set_up(store, "09:00")
    due = (MORNING + timedelta(days=9)).isoformat()  # all read, none due
    for note in store.notes():
        for card in store.cards(note.id):
            store.save_review_state(ReviewState(card.id, due, 5.0, 5.0, 1, 0, MORNING.isoformat()))
    job, session = reminder(store, Clock())
    asyncio.run(job.tick())
    [message] = sent(session)
    assert message.text == EN["no_cards_quiz"]
    chat = Chatting(store)
    calls, _ = finish(chat, chat.tap(message.reply_markup.inline_keyboard[0][0].callback_data))
    assert "Results for" in texts(chat.tap(buttons(calls)[0].callback_data))[0]


@pytest.mark.parametrize("filler", ["word ", "😀", "`code` ", "<b>&"])
def test_long_texts_fit_telegrams_limits(chat: Chatting, filler: str) -> None:
    long = (filler * 5000)[:5000]
    for note in chat.store.notes():
        for q in chat.store.questions(note.id):
            options = json.dumps([f"a{long}", f"b{long}", f"c{long}", "d", "e", "f"])
            chat.store.save_question(
                replace(
                    q,
                    prompt=long,
                    correct=f"a{long}",
                    explanation=long,
                    options=options if q.type == "choice" else None,
                )
            )
    quiz_id, calls = begin(chat)
    while (now := quiz.load(chat.store, quiz_id)).next is not None:
        shown = buttons(calls)
        assert len(shown) == (6 if now.next.question.type == "choice" else 0)
        data = shown[0] if shown else buttons(chat.say(long[:4000]))[0]
        calls = chat.tap(data.callback_data)
    chat.tap(buttons(calls)[0].callback_data)
    for call in chat.session.calls:
        if isinstance(call, SendMessage):
            plain = unescape(re.sub(r"<[^>]+>", "", call.text)) if call.parse_mode else call.text
            assert len(plain.encode("utf-16-le")) // 2 <= 4096  # Telegram counts parsed text
        markup = getattr(call, "reply_markup", None)
        for button in markup.inline_keyboard[0] if markup else []:
            assert len(button.callback_data.encode()) <= 64


def test_typing_twice_keeps_only_the_newer_text(chat: Chatting) -> None:
    quiz_id, calls = begin(chat)
    to_open(chat, quiz_id, calls)
    count = len(chat.store.answers(quiz_id))
    old = buttons(chat.say("first"))[0].callback_data
    new = buttons(chat.say("second"))[0].callback_data
    assert chat.tap(old)[0].text == EN["quiz_newer_text"]
    assert len(chat.store.answers(quiz_id)) == count
    chat.tap(new)
    assert chat.store.answers(quiz_id)[-1].given == "second"


def test_a_text_corrected_in_telegram_is_what_confirm_saves(chat: Chatting) -> None:
    quiz_id, calls = begin(chat)
    to_open(chat, quiz_id, calls)
    confirm = buttons(chat.say("a tpyo"))[0].callback_data
    message = chat._message("a typo", OWNER, OWNER, "private", "en")
    message["message_id"] = int(confirm.split(":")[-1])
    chat._feed({"edited_message": message | {"edit_date": 2}})
    chat.tap(confirm)
    assert chat.store.answers(quiz_id)[-1].given == "a typo"
    assert "edited_message" in chat.dp.resolve_used_update_types()  # polling asks for them


@pytest.mark.parametrize("after", ["open", "choice"])
def test_a_typed_answer_never_goes_to_a_question_not_shown(chat: Chatting, after: str) -> None:
    """A sync makes the question in the chat stale before the answer is typed."""
    quiz_id, calls = begin(chat)
    to_open(chat, quiz_id, calls)
    shown = quiz.load(chat.store, quiz_id).next
    ids = list(chat.store.quiz(quiz_id).question_ids)
    done, rest = ids[: shown.number + 1], ids[shown.number + 1 :]
    rest.sort(key=lambda i: chat.store.question(i).type != after)  # the wanted type is next
    chat.store.save_quiz(replace(chat.store.quiz(quiz_id), question_ids=(*done, *rest)))
    chat.store.save_question(replace(shown.question, status="stale"))
    count = len(chat.store.answers(quiz_id))
    calls = chat.say("the answer to the old question")
    now = quiz.load(chat.store, quiz_id).next
    assert texts(calls)[0] == EN["quiz_ask_again"] and now.question.prompt in texts(calls)[1]
    assert len(chat.store.answers(quiz_id)) == count and now.question.type == after


def test_confirm_closes_an_open_setting(chat: Chatting) -> None:
    quiz_id, calls = begin(chat)
    to_open(chat, quiz_id, calls)
    confirm = buttons(chat.say("x"))[0].callback_data
    chat.tap("o:questions_per_day")
    chat.tap(confirm)
    chat.say("42")
    assert daily.read_settings(chat.store).questions_per_day == 10


def test_an_answer_may_start_with_a_slash(chat: Chatting) -> None:
    quiz_id, calls = begin(chat)
    to_open(chat, quiz_id, calls)
    assert texts(chat.say("/etc/passwd lists users")) == [EN["quiz_confirm"]]
    assert texts(chat.say("/help")) == [EN["help"]]
    assert texts(chat.say("/stats"))[0].startswith("Cards learned")


def test_an_old_tap_still_counts_when_telegram_refuses_the_reply(chat: Chatting) -> None:
    quiz_id, calls = begin(chat)
    chat.session.refuse = lambda c: isinstance(c, AnswerCallbackQuery)
    calls, _ = finish(chat, calls)
    assert "Results for" in texts(chat.tap(buttons(calls)[0].callback_data))[0]


def test_the_quiz_is_offered_again_until_it_is_over(chat: Chatting) -> None:
    quiz_id, calls = begin(chat)
    read = f"read:{DAY1}"
    assert texts(chat.tap(read)) == [EN["quiz_offer"]]  # e.g. the first offer never arrived
    daily.get_or_create_session(chat.store, DAY1 + timedelta(days=1))
    assert texts(chat.tap(read)) == [EN["quiz_offer"]]  # begun: it can still be finished
    chat.store.save_quiz(replace(chat.store.quiz(quiz_id), status="new"))
    assert texts(chat.tap(read)) == []  # never begun, and a newer day has come


def test_a_quiz_whose_questions_all_went_stale_can_be_closed(chat: Chatting) -> None:
    quiz_id, calls = begin(chat)
    for question_id in chat.store.quiz(quiz_id).question_ids:
        chat.store.save_question(replace(chat.store.question(question_id), status="stale"))
    calls = chat.tap(f"qs:{quiz_id}")
    assert texts(calls) == [EN["quiz_empty"]]
    assert "0 of 0" in texts(chat.tap(buttons(calls)[0].callback_data))[0]

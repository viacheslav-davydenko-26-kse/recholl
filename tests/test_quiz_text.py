"""M5b: questions and results as Telegram messages."""

import json
from dataclasses import replace
from pathlib import Path

from test_srs import DAY1, MORNING, seed_store

from recholl import daily, quiz
from recholl.bot.cards import LIMIT, pack
from recholl.bot.quiz_text import question_messages, result_messages
from recholl.store.protocol import AnswerRow


def test_questions_and_results(tmp_path: Path) -> None:
    store = seed_store(tmp_path / "db.sqlite3")
    quiz_id = daily.get_or_create_session(store, DAY1).row.quiz_id
    quiz.start(store, quiz_id)
    for item in quiz.load(store, quiz_id).items:
        is_open = item.question.type == "open"
        text = "```python\nx = 1 < 2\n```" if is_open else "Pick `x`:\n```\nx < 1\n```"
        store.save_question(replace(item.question, prompt=text))
    while (now := quiz.load(store, quiz_id)).next:
        item = now.next
        [(html, plain)] = question_messages(now, item, "en")
        assert html.startswith(f"<b>Question {now.answered + 1} of 10</b>\n")
        assert "<pre>x" in html and "```" not in plain
        if item.question.type == "choice":
            shown = quiz.shown_options(DAY1.isoformat(), item.question)
            assert plain.endswith("\n".join(f"{n}. {o}" for n, o in enumerate(shown, 1)))
            quiz.answer(store, quiz_id, item.question.id, "a" if now.answered % 2 else "b", MORNING)
        else:
            quiz.answer(store, quiz_id, item.question.id, "**mine** <b>", MORNING)
    wiped = now.items[0].question
    store.save_question(replace(wiped, prompt="", correct="", explanation="", status="retired"))
    quiz.submit(store, quiz_id)
    plain = "\n\n".join(p for _, p in result_messages(quiz.load(store, quiz_id), "en"))
    assert "Results for 07.12.2026" in plain and "This question was removed." in plain
    assert (
        plain.count("**mine** <b>") == plain.count("Not graded yet") == 2 - (wiped.type == "open")
    )  # the owner's words are shown as typed


def test_a_wrong_choice_shows_the_right_one_and_a_right_one_does_not(tmp_path: Path) -> None:
    store = seed_store(tmp_path / "db.sqlite3")
    question = store.question(f"q_{0:08x}{0:08x}")
    quiz_id = daily.get_or_create_session(store, DAY1).row.quiz_id
    for score, mark, shown in ((1.0, "✅", 0), (0.0, "❌", 1)):
        answer = AnswerRow(quiz_id, question.id, "x", score, MORNING.isoformat())
        done = quiz.Quiz(store.quiz(quiz_id), [quiz.Item(0, question, answer)])
        [(_, plain)] = result_messages(done, "en")
        assert f"{mark} Question 1" in plain and plain.count("Correct answer") == shown


def test_pack_joins_small_messages_within_the_limit() -> None:
    parts = [("<b>x</b>" + "y" * 900, "x" + "y" * 900)] * 10
    packed = pack(parts)
    assert len(packed) == 3 and all(len(plain) <= LIMIT for _, plain in packed)
    assert sum(plain.count("x") for _, plain in packed) == 10
    assert pack([]) == []


def test_options_are_shown_as_typed_except_code(tmp_path: Path) -> None:
    store = seed_store(tmp_path / "db.sqlite3")
    quiz_id = daily.get_or_create_session(store, DAY1).row.quiz_id
    quiz.start(store, quiz_id)
    options = ["__init__", "init", "*args*", "`x < 1`", "a[0](b) == ~~c~~"]
    for item in (now := quiz.load(store, quiz_id)).items:
        if item.question.type == "choice":
            question = replace(item.question, options=json.dumps(options))
            [(html, plain)] = question_messages(now, replace(item, question=question), "en")
            lines = plain.split("\n")[-5:]
            assert sorted(x[3:] for x in lines) == sorted(o.strip("`") for o in options)
            assert "<code>x &lt; 1</code>" in html

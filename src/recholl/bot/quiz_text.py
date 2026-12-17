"""A quiz question and the results as Telegram messages: `(html, plain)` pairs."""

import re

from recholl.bot.cards import pack, section
from recholl.i18n import t
from recholl.quiz import Item, Quiz, shown_options
from recholl.srs.review import GOOD_AT, HARD_AT

_CODE_OR_MARK = re.compile(r"(`+[^`]+`+)|([\\*_\[\]~=$`])")


def option_text(option: str) -> str:
    """An option as Markdown that shows it as typed, except for code: `__init__` must not
    look like `init` in bold."""
    return _CODE_OR_MARK.sub(lambda m: m[1] or f"\\{m[2]}", option)


def question_messages(quiz: Quiz, item: Item, lang: str) -> list[tuple[str, str]]:
    """The options are listed in the text and the buttons hold numbers: an option can be
    longer than a button shows."""
    title = t(lang, "quiz_question", number=quiz.answered + 1, total=len(quiz.items))
    body = item.question.prompt
    if item.question.type == "open":
        return section(title, f"{body}\n\n{t(lang, 'quiz_type_answer')}")
    lines = [
        f"**{n}.**\n{option_text(o)}" if "\n" in o else f"{n}. {option_text(o)}"
        for n, o in enumerate(shown_options(quiz.row.date, item.question), 1)
    ]
    return section(title, f"{body}\n\n" + "\n".join(lines))


def _mark(score: float | None) -> str:
    if score is None:
        return "⏳"
    return "✅" if score >= GOOD_AT else "🟡" if score >= HARD_AT else "❌"


def _grade(title: str, item: Item, lang: str) -> list[tuple[str, str]]:
    score = t(lang, "quiz_score", score=round(item.answer.score * 100))
    return section(title, f"{score}\n{item.answer.feedback or ''}".strip(), markdown=False)


def result_parts(item: Item, number: int, lang: str) -> list[tuple[str, str]]:
    question, answer = item.question, item.answer
    assert answer is not None
    title = f"{_mark(answer.score)} {t(lang, 'quiz_result', number=number)}"
    if not question.prompt:  # its note is ignored now and the text was wiped
        return section(title, t(lang, "quiz_removed"))
    is_open = question.type == "open"
    parts = section(title, question.prompt)
    given = answer.given if is_open else option_text(answer.given)
    parts += section(t(lang, "quiz_your_answer"), given, markdown=not is_open)
    if is_open and answer.score is not None:
        parts += _grade(t(lang, "quiz_feedback"), item, lang)
    elif is_open:
        parts += section(t(lang, "quiz_not_graded"), "")
    if is_open or answer.score != 1:
        label = t(lang, "quiz_reference") if is_open else t(lang, "quiz_correct")
        parts += section(label, question.correct if is_open else option_text(question.correct))
        parts += section(t(lang, "quiz_why"), question.explanation)
    return parts


def result_messages(quiz: Quiz, lang: str) -> list[tuple[str, str]]:
    answered = [i for i in quiz.items if i.answer is not None]
    choice = [i for i in answered if i.question.type == "choice"]
    right = sum(i.answer.score == 1 for i in choice)
    date = ".".join(reversed(quiz.row.date.split("-")))
    parts = section(
        t(lang, "quiz_results", date=date),
        t(lang, "quiz_right", right=right, total=len(choice)),
    )
    for number, item in enumerate(answered, 1):
        parts += result_parts(item, number, lang)
    return pack(parts)


def grade_messages(quiz: Quiz, graded: tuple[str, ...], lang: str) -> list[tuple[str, str]]:
    """The grades that have just arrived; the rest of the results is in the chat already."""
    date = ".".join(reversed(quiz.row.date.split("-")))
    parts = section(t(lang, "quiz_grades", date=date), "")
    answered = [i for i in quiz.items if i.answer is not None]
    for number, item in enumerate(answered, 1):
        if item.question.id in graded and item.question.prompt:  # not if wiped meanwhile
            title = f"{_mark(item.answer.score)} {t(lang, 'quiz_result', number=number)}"
            parts += _grade(title, item, lang)
    return pack(parts)

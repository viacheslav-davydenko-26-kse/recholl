"""The quiz in the chat. It only draws `recholl.quiz`: nothing here decides a score or a place.

Callback data (Telegram allows 64 bytes) holds numbers only, never note text:
`qs:<quiz>` start, `qa:<quiz>:<question>:<option>:<options check>` a choice,
`qc:` / `qe:<quiz>:<question>:<message>` confirm or edit a typed answer, `qx:<quiz>` submit,
`qg:<quiz>` grade again."""

import asyncio
import hashlib
import json
import logging
from collections.abc import Callable
from datetime import datetime
from re import Match

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message

from recholl import quiz
from recholl.ai.adapter import Adapter
from recholl.bot.quiz_text import grade_messages, question_messages, result_messages
from recholl.bot.send import attempt, keyboard, send, send_all, set_buttons, toast
from recholl.bot.settings import language
from recholl.i18n import t
from recholl.store.protocol import QuestionRow, Store

log = logging.getLogger(__name__)

Clock = Callable[[], datetime]
NUM = "([0-9]{1,15})"
TOAST = {
    "saved": "quiz_saved",
    "already": "quiz_already",
    "closed": "quiz_closed",
    "changed": "quiz_changed",
    "expired": "quiz_expired",
    "empty": "quiz_empty",
    "unknown": "quiz_closed",
    "unfinished": "quiz_unfinished",
}


def start_keyboard(store: Store, quiz_id: int | None, lang: str) -> InlineKeyboardMarkup | None:
    """The start button, or None when there is no quiz to take."""
    count = quiz.to_ask(store, quiz_id) if quiz_id is not None else 0
    return keyboard((t(lang, "quiz_start", count=count), f"qs:{quiz_id}")) if count else None


def _check(question: QuestionRow) -> str:
    """A sync can change a question's options while its message is in the chat."""
    return hashlib.sha256((question.options or "").encode()).hexdigest()[:8]


def choice_keyboard(quiz_id: int, number: int, day: str, q: QuestionRow) -> InlineKeyboardMarkup:
    stored = json.loads(q.options or "[]")
    shown = quiz.shown_options(day, q)
    prefix, check = f"qa:{quiz_id}:{number}", _check(q)
    return keyboard(
        *((str(n), f"{prefix}:{stored.index(o)}:{check}") for n, o in enumerate(shown, 1))
    )


class Memory:
    """What a restart loses, on purpose: none of it is an answer yet."""

    def __init__(self) -> None:
        self.asked: tuple[int, int] | None = None  # the open question last shown: quiz, number
        # The last typed answer until it is confirmed: (quiz, question, message) -> text.
        self.draft: dict[tuple[int, int, int], str] = {}
        self.shown: set[int] = set()  # quizzes whose results were sent, or are being sent


async def send_step(
    bot: Bot, chat: int, store: Store, quiz_id: int, lang: str, memory: Memory
) -> None:
    """The next question, or the submit button after the last one."""
    now = quiz.load(store, quiz_id)
    if now is None or now.row.status != "in_progress":
        return
    if (item := now.next) is None:
        memory.asked = None
        markup = keyboard((t(lang, "button_submit"), f"qx:{quiz_id}"))
        count = now.answered  # 0: every question went stale
        text = t(lang, "quiz_all_answered", count=count) if count else t(lang, "quiz_empty")
        await send(bot, chat, text, markup)
        return
    markup = None
    if item.question.type == "choice":
        markup = choice_keyboard(quiz_id, item.number, now.row.date, item.question)
    await send_all(bot, chat, question_messages(now, item, lang), markup)
    memory.asked = (quiz_id, item.number) if item.question.type == "open" else None


async def send_results(
    bot: Bot, chat: int, store: Store, quiz_id: int, lang: str, retry: bool = False
) -> None:
    """`retry`: offer to grade what isn't graded yet."""
    if (done := quiz.load(store, quiz_id)) is not None:
        offer = retry and any(i.to_grade for i in done.items)
        await send_all(bot, chat, result_messages(done, lang), _again(quiz_id, lang, offer))


async def _offer_results(bot: Bot, chat: int, quiz_id: int, lang: str) -> None:
    """Sending them failed: one short message with a way back to them."""
    markup = keyboard((t(lang, "button_results"), f"qs:{quiz_id}"))
    await attempt(send(bot, chat, t(lang, "quiz_results_failed"), markup))


def _again(quiz_id: int, lang: str, offer: bool = True) -> InlineKeyboardMarkup | None:
    return keyboard((t(lang, "button_grade_again"), f"qg:{quiz_id}")) if offer else None


async def grade(
    bot: Bot,
    chat: int,
    store: Store,
    adapter: Adapter | None,
    quiz_id: int,
    lang: str,
    clock: Clock,
) -> None:
    """Grade the open answers in a thread, so the bot and the reminder go on meanwhile."""
    now = quiz.load(store, quiz_id)
    if adapter is None or now is None or not any(i.to_grade for i in now.items):
        return
    await attempt(send(bot, chat, t(lang, "quiz_grading")))
    try:
        done = await asyncio.to_thread(quiz.grade_pending, store, adapter, quiz_id, clock)
    except Exception:  # the answers are stored: say so instead of going quiet
        log.exception("grading failed")
        done = quiz.Grading(failure="error")
    if done.graded:
        grades = grade_messages(quiz.load(store, quiz_id), done.graded, lang)
        if not await attempt(send_all(bot, chat, grades)):
            await _offer_results(bot, chat, quiz_id, lang)
    if done.failure in ("budget", "error"):
        text = t(lang, "quiz_grade_budget" if done.failure == "budget" else "quiz_grade_error")
        await send(bot, chat, text, _again(quiz_id, lang))


async def _leave_settings(state: FSMContext) -> None:
    """A setting left open would take the typed answer. A running setup keeps priority."""
    if not (await state.get_data()).get("setup"):
        await state.clear()


def router() -> Router:
    r = Router(name="quiz")
    memory = Memory()
    draft = memory.draft

    async def open_question(message: Message, store: Store) -> dict | bool:
        """A filter: typed text belongs to the quiz while an open question is the current
        one, or was when it was shown."""
        for row in reversed(store.quizzes()):
            if row.status == "in_progress":
                step = quiz.load(store, row.id).next
                if step and step.question.type == "open":
                    return {"current": (row.id, step.number)}
                return {"current": (row.id, None)} if memory.asked else False
        return False

    async def deliver(bot: Bot, chat: int, store: Store, quiz_id: int, lang: str) -> bool:
        """The results of a quiz that has just been submitted."""
        memory.shown.add(quiz_id)  # first, so a double tap doesn't send them twice
        if await attempt(send_results(bot, chat, store, quiz_id, lang)):
            return True
        memory.shown.discard(quiz_id)
        await _offer_results(bot, chat, quiz_id, lang)
        return False

    @r.callback_query(F.data.regexp(f"^qs:{NUM}$").as_("m"))
    async def start(
        query: CallbackQuery,
        m: Match,
        bot: Bot,
        store: Store,
        state: FSMContext,
        clock: Clock,
        adapter: Adapter | None,
    ) -> None:
        lang, quiz_id, chat = language(store, query.from_user), int(m[1]), query.from_user.id
        started = quiz.start(store, quiz_id)
        note = TOAST.get(started.status)
        await toast(query, t(lang, note) if note else None)
        for old in started.closed:
            await attempt(send(bot, chat, t(lang, "quiz_old_closed")))
            await deliver(bot, chat, store, old, lang)
        if started.status == "open":
            await _leave_settings(state)
            # If this fails, Start is still there; the older quiz must get its grades.
            await attempt(send_step(bot, chat, store, quiz_id, lang, memory))
        elif started.status == "submitted":
            await send_results(bot, chat, store, quiz_id, lang, retry=adapter is not None)
        for old in started.closed:  # last: the new quiz doesn't wait for the AI
            await grade(bot, chat, store, adapter, old, lang, clock)

    @r.callback_query(F.data.regexp(f"^qa:{NUM}:{NUM}:{NUM}:([0-9a-f]{{8}})$").as_("m"))
    async def choose(
        query: CallbackQuery, m: Match, bot: Bot, store: Store, state: FSMContext, clock: Clock
    ) -> None:
        lang = language(store, query.from_user)
        quiz_id, number, option = int(m[1]), int(m[2]), int(m[3])
        row = store.quiz(quiz_id)
        ids = row.question_ids if row else ()
        question = store.question(ids[number]) if number < len(ids) else None
        if question is None or question.type != "choice":
            await toast(query, t(lang, "quiz_closed"))
            return
        stored = json.loads(question.options or "[]")
        fresh = m[4] == _check(question) and option < len(stored)
        # A question that changed still goes through `answer`, which knows an earlier answer.
        given = stored[option] if fresh else "\0"
        result = quiz.answer(store, quiz_id, question.id, given, clock())
        await toast(query, t(lang, TOAST[result]))
        if result == "saved":
            place = quiz.shown_options(row.date, question).index(given) + 1
            await set_buttons(query, keyboard((f"✓ {place}", query.data)))
        if result in ("saved", "changed"):
            await _leave_settings(state)
            await send_step(bot, query.from_user.id, store, quiz_id, lang, memory)

    # An answer may start with "/" (a path): the other commands were handled before this.
    @r.message(F.text & ~F.text.regexp(r"^/help\b"), open_question)
    async def typed(message: Message, bot: Bot, store: Store, current: tuple[int, int]) -> None:
        lang = language(store, message.from_user)
        if memory.asked != current:  # a sync changed the current question, or a restart
            await send(bot, message.chat.id, t(lang, "quiz_ask_again"))
            await send_step(bot, message.chat.id, store, current[0], lang, memory)
            return
        draft.clear()
        draft[*current, message.message_id] = message.text
        data = f"{current[0]}:{current[1]}:{message.message_id}"
        await message.reply(
            t(lang, "quiz_confirm"),
            reply_markup=keyboard(
                (t(lang, "button_confirm"), f"qc:{data}"), (t(lang, "button_edit"), f"qe:{data}")
            ),
        )

    @r.edited_message(F.text)
    async def edited(message: Message) -> None:
        """Corrected in Telegram before Confirm: save what the chat shows."""
        for key in draft:
            if key[2] == message.message_id:
                draft[key] = message.text

    @r.callback_query(F.data.regexp(f"^q([ce]):{NUM}:{NUM}:{NUM}$").as_("m"))
    async def confirm(
        query: CallbackQuery, m: Match, bot: Bot, store: Store, state: FSMContext, clock: Clock
    ) -> None:
        lang, chat = language(store, query.from_user), query.from_user.id
        await _leave_settings(state)
        quiz_id, number = int(m[2]), int(m[3])
        now = quiz.load(store, quiz_id)
        item = next((i for i in now.items if i.number == number), None) if now else None
        problem = None
        if item is not None and item.answer is not None:
            problem = "already"
        elif now is None or now.row.status != "in_progress":
            problem = "closed"
        elif item is None:  # it went stale after the text was typed
            problem = "changed"
        if problem:
            await toast(query, t(lang, TOAST[problem]))
            await set_buttons(query)
            if problem == "changed":
                await send_step(bot, chat, store, quiz_id, lang, memory)
            return
        key = (quiz_id, number, int(m[4]))
        text = draft.get(key)
        if text is None:
            await toast(query, t(lang, "quiz_newer_text" if draft else "quiz_draft_lost"))
            await set_buttons(query)
            if not draft:
                await send_step(bot, chat, store, quiz_id, lang, memory)
            return
        if m[1] == "e":
            del draft[key]
            await toast(query)
            await set_buttons(query)
            await send(bot, chat, t(lang, "quiz_edit"))
            return
        result = quiz.answer(store, quiz_id, item.question.id, text, clock())
        draft.pop(key, None)
        await toast(query, t(lang, TOAST[result]))
        await set_buttons(query)
        if result in ("saved", "changed"):
            await send_step(bot, chat, store, quiz_id, lang, memory)

    @r.callback_query(F.data.regexp(f"^qx:{NUM}$").as_("m"))
    async def submit(
        query: CallbackQuery,
        m: Match,
        bot: Bot,
        store: Store,
        clock: Clock,
        adapter: Adapter | None,
    ) -> None:
        lang, quiz_id, chat = language(store, query.from_user), int(m[1]), query.from_user.id
        result = quiz.submit(store, quiz_id)
        if result == "submitted":
            await toast(query)
            if await deliver(bot, chat, store, quiz_id, lang):
                await set_buttons(query)
            await grade(bot, chat, store, adapter, quiz_id, lang, clock)
            return
        text = t(lang, "quiz_submitted") if result == "already" else t(lang, TOAST[result])
        await toast(query, text)
        if result == "already" and quiz_id not in memory.shown:  # sending them had failed
            await send_results(bot, chat, store, quiz_id, lang, retry=adapter is not None)
            memory.shown.add(quiz_id)
        if result == "unfinished":
            await send_step(bot, chat, store, quiz_id, lang, memory)

    @r.callback_query(F.data.regexp(f"^qg:{NUM}$").as_("m"))
    async def grade_again(
        query: CallbackQuery,
        m: Match,
        bot: Bot,
        store: Store,
        clock: Clock,
        adapter: Adapter | None,
    ) -> None:
        lang = language(store, query.from_user)
        await toast(query, None if adapter else t(lang, "quiz_no_ai"))
        await set_buttons(query)
        await grade(bot, query.from_user.id, store, adapter, int(m[1]), lang, clock)

    return r

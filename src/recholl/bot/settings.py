"""`/start` (time, time zone, language) and `/settings` (all five owner settings).

Callback data is `s:<field>:<value>` during setup, `e:<field>:<value>` when changing one
setting, and `o:<field>` to open one from `/settings`."""

import re
from collections.abc import Callable
from datetime import datetime

from aiogram import F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message, User
from pydantic import ValidationError

from recholl import daily
from recholl.api.schemas import SettingsPatch
from recholl.i18n import t
from recholl.store.protocol import Store

SETUP = ("notify_time", "timezone", "language")
FIELDS = (*SETUP, "cards_per_day", "questions_per_day")
ASK = {
    "notify_time": "ask_time",
    "timezone": "ask_timezone",
    "language": "ask_language",
    "cards_per_day": "ask_cards",
    "questions_per_day": "ask_questions",
}
BAD = {
    "notify_time": "bad_time",
    "timezone": "bad_timezone",
    "language": "bad_language",
    "cards_per_day": "bad_cards",
    "questions_per_day": "bad_questions",
}
BUTTON = {
    "notify_time": "button_time",
    "timezone": "button_timezone",
    "language": "button_language",
    "cards_per_day": "button_cards",
    "questions_per_day": "button_questions",
}
TIMES = ("07:00", "08:00", "09:00", "18:00", "20:00", "21:00")
ZONES = ("Europe/Kyiv", "Europe/Warsaw", "Europe/London", "America/New_York")


Clock = Callable[[], datetime]


class Form(StatesGroup):
    value = State()  # data: field, setup, lang, draft


def language(store: Store, user: User | None) -> str:
    """The saved language, else Telegram's: uk for Ukrainian, otherwise en."""
    saved = store.setting("language")
    if saved in ("uk", "en"):
        return saved
    code = (user.language_code or "") if user else ""
    return "uk" if code.split("-")[0].lower() == "uk" else "en"


def _rows(buttons: list[tuple[str, str]], width: int) -> InlineKeyboardMarkup:
    made = [InlineKeyboardButton(text=text, callback_data=data) for text, data in buttons]
    return InlineKeyboardMarkup(
        inline_keyboard=[made[i : i + width] for i in range(0, len(made), width)]
    )


def _options(field: str, lang: str, prefix: str) -> InlineKeyboardMarkup:
    if field == "language":
        codes = (lang, "en" if lang == "uk" else "uk")  # the detected one first
        choices = [(t(code, "language_name"), code) for code in codes]
        width = 2
    else:
        values = {
            "notify_time": TIMES,
            "timezone": ZONES,
            "cards_per_day": ("1", "2", "3"),
            "questions_per_day": ("5", "10", "15", "20"),
        }[field]
        choices = [(v, v) for v in values]
        width = 2 if field == "timezone" else len(values) if len(values) < 5 else 3
    return _rows([(text, f"{prefix}:{field}:{value}") for text, value in choices], width)


def parse(field: str, raw: str) -> SettingsPatch:
    """A typed or tapped value as a settings change. Raises ValueError."""
    value: str | int = raw.strip()
    if field == "notify_time" and re.fullmatch(r"[0-9]:[0-9]{2}", value):
        value = "0" + value
    if field in ("cards_per_day", "questions_per_day"):
        value = int(value)
    return SettingsPatch.model_validate({field: value})


def summary(store: Store, lang: str) -> str:
    s = daily.read_settings(store)
    return t(
        lang,
        "summary",
        time=s.notify_time or t(lang, "not_set"),
        timezone=s.timezone,
        cards=s.cards_per_day,
        questions=s.questions_per_day,
        language=t(lang, "language_name"),  # the saved one, else Telegram's
    )


async def _ask(message: Message, state: FSMContext, field: str, lang: str, setup: bool) -> None:
    await state.set_state(Form.value)
    await state.update_data(field=field, setup=setup, lang=lang)
    keyboard = _options(field, lang, "s" if setup else "e")
    await message.answer(t(lang, ASK[field]), reply_markup=keyboard)


async def _submit(
    message: Message,
    state: FSMContext,
    store: Store,
    field: str,
    raw: str,
    lang: str,
    now: datetime,
) -> None:
    """Take one value. In setup nothing is saved until the last answer, then all at once."""
    data = await state.get_data()
    setup = bool(data.get("setup")) and data.get("field") == field
    try:
        patch = parse(field, raw)
    except (ValueError, ValidationError):
        await message.answer(t(lang, BAD[field]))
        return
    if not setup:
        if store.setting("language") is None and field != "language":
            # Keep the language in use, so the reminder speaks it too.
            patch = SettingsPatch.model_validate(
                patch.model_dump(exclude_unset=True) | {"language": lang}
            )
        daily.update_settings(store, patch, now)
        await state.clear()
        lang = language(store, None) if field == "language" else lang
        await message.answer(f"{t(lang, 'saved')}\n\n{summary(store, lang)}")
        return
    draft = data.get("draft", {}) | patch.model_dump(exclude_unset=True)
    await state.update_data(draft=draft)
    if field == "language":
        lang = draft["language"]
    if missing := [f for f in SETUP if f not in draft]:
        await _ask(message, state, missing[0], lang, setup=True)
        return
    daily.update_settings(store, SettingsPatch.model_validate(draft), now)
    await state.clear()
    await message.answer(f"{t(lang, 'setup_done')}\n\n{summary(store, lang)}")


def router() -> Router:
    """A new router each time: aiogram attaches a router to one dispatcher only."""
    r = Router(name="settings")

    @r.message(CommandStart())
    async def start(message: Message, state: FSMContext, store: Store) -> None:
        lang = language(store, message.from_user)
        await state.clear()
        await message.answer(t(lang, "welcome"))
        await _ask(message, state, SETUP[0], lang, setup=True)

    @r.message(Command("settings"))
    async def settings(message: Message, state: FSMContext, store: Store) -> None:
        lang = language(store, message.from_user)
        await state.clear()
        buttons = [(t(lang, BUTTON[f]), f"o:{f}") for f in FIELDS]
        text = f"{summary(store, lang)}\n\n{t(lang, 'change')}"
        await message.answer(text, reply_markup=_rows(buttons, 2))

    @r.callback_query(F.data.startswith("o:"))
    async def open_field(query: CallbackQuery, state: FSMContext, store: Store) -> None:
        field = query.data.removeprefix("o:")
        await query.answer()
        if (await state.get_data()).get("setup"):
            return  # an old /settings button during setup
        if field in FIELDS and isinstance(query.message, Message):
            await state.clear()
            lang = language(store, query.from_user)
            await _ask(query.message, state, field, lang, setup=False)

    @r.callback_query(F.data.startswith("s:") | F.data.startswith("e:"))
    async def tapped(query: CallbackQuery, state: FSMContext, store: Store, clock: Clock) -> None:
        kind, field, value = query.data.split(":", 2)
        await query.answer()
        if field not in FIELDS or not isinstance(query.message, Message):
            return
        lang = language(store, query.from_user)
        data = await state.get_data()
        if kind == "s" and not (data.get("setup") and data.get("field") == field):
            # An old setup button (answered already, or the bot restarted since).
            if not data.get("setup"):
                await query.message.answer(t(lang, "start_again"))
            return
        if kind == "e" and data.get("setup"):
            return  # an old /settings button during setup
        lang = data.get("lang", lang)
        await _submit(query.message, state, store, field, value, lang, clock())

    @r.message(Form.value, F.text & ~F.text.startswith("/"))
    async def typed(message: Message, state: FSMContext, store: Store, clock: Clock) -> None:
        data = await state.get_data()
        lang = data.get("lang") or language(store, message.from_user)
        await _submit(message, state, store, data["field"], message.text, lang, clock())

    return r

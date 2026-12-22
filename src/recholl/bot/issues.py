"""The possible note errors in the chat: `/issues`, and a message when there are new ones.

Callback data: `in:<issue>:<number>` not an error, `if:` fixed, `iu:` undo (`number` is the
issue's number in its message), `il:<issue>` list the ones after this issue."""

from re import Match

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from recholl.bot.cards import cut
from recholl.bot.send import send, set_buttons, toast
from recholl.bot.settings import language
from recholl.check.issues import open_issues, set_status
from recholl.i18n import t
from recholl.store.protocol import NoteIssueRow, Store

PAGE = 5  # issues in one message
KIND = {
    "fact": "issue_fact",
    "code": "issue_code",
    "typo": "issue_typo",
    "broken_char": "issue_broken_char",
}


def _clip(text: str, limit: int) -> str:
    """`limit` is in Telegram's units, so that a full page always fits in one message."""
    text = " ".join(text.split())
    first = cut(text, limit)[0]
    return text if first == text else first + "…"


def _text(rows: list[NoteIssueRow], head: str, lang: str) -> str:
    parts = [head]
    for n, row in enumerate(rows, 1):
        where = t(lang, "issue_line", note=_clip(row.note_path, 150), line=row.line or "?")
        again = f"{t(lang, 'issue_again')}\n" if row.reopened else ""
        parts.append(
            f"{n}. {where} ({t(lang, KIND[row.kind])})\n{again}"
            f"❌ {_clip(row.quote, 200)}\n💡 {_clip(row.suggestion or '', 250)}"
        )
    return "\n\n".join(parts)


def _button(text: str, data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=data)


def _choices(issue_id: int, n: int, lang: str) -> list[InlineKeyboardButton]:
    return [
        _button(f"{n}. {t(lang, 'issue_not_error')}", f"in:{issue_id}:{n}"),
        _button(f"{n}. {t(lang, 'issue_fixed')}", f"if:{issue_id}:{n}"),
    ]


async def _send_page(
    bot: Bot, chat: int, rows: list[NoteIssueRow], head: str, lang: str, more: bool
) -> None:
    buttons = [_choices(r.id, n, lang) for n, r in enumerate(rows, 1)]
    if more:
        buttons.append([_button(t(lang, "issues_more"), f"il:{rows[-1].id}")])
    markup = InlineKeyboardMarkup(inline_keyboard=buttons)
    await send(bot, chat, _text(rows, head, lang), markup)


async def announce(bot: Bot, chat: int, store: Store, lang: str, now: str) -> bool:
    """One message about the open issues the owner hasn't been told about, if there are any."""
    new = [r for r in open_issues(store) if r.notified_at is None]
    if not new:
        return False
    head = t(lang, "issues_new", count=len(new))
    if len(new) > PAGE:
        head += "\n" + t(lang, "issues_rest", shown=PAGE)
    await _send_page(bot, chat, new[:PAGE], head, lang, more=False)
    store.mark_issues_notified([r.id for r in new], now)
    return True


def router(checking: bool) -> Router:
    r = Router(name="issues")

    async def show(bot: Bot, chat: int, store: Store, lang: str, after: int) -> None:
        every = open_issues(store)
        rows = [i for i in every if i.id > after]
        if not rows:
            await send(bot, chat, t(lang, "issues_none" if checking or after else "issues_off"))
            return
        head = t(lang, "issues_open", count=len(every))
        await _send_page(bot, chat, rows[:PAGE], head, lang, more=len(rows) > PAGE)

    @r.message(Command("issues"))
    async def issues(message: Message, bot: Bot, store: Store) -> None:
        await show(bot, message.chat.id, store, language(store, message.from_user), after=0)

    @r.callback_query(F.data.regexp(r"^il:([0-9]{1,15})$").as_("found"))
    async def more(query: CallbackQuery, bot: Bot, store: Store, found: Match[str]) -> None:
        lang = language(store, query.from_user)
        await toast(query)
        await show(bot, query.from_user.id, store, lang, after=int(found[1]))

    @r.callback_query(F.data.regexp(r"^i([nfu]):([0-9]{1,15}):([0-9]{1,2})$").as_("found"))
    async def decide(query: CallbackQuery, store: Store, found: Match[str]) -> None:
        lang = language(store, query.from_user)
        action, issue_id, n = found[1], int(found[2]), int(found[3])
        status = {"n": "dismissed", "f": "fixed", "u": "open"}[action]
        if not set_status(store, issue_id, status):
            await toast(query, t(lang, "issue_gone"))
            await _replace_row(query, issue_id, [])
            return
        if action == "u":
            await toast(query, t(lang, "issue_undone"))
            await _replace_row(query, issue_id, _choices(issue_id, n, lang))
            return
        done = t(lang, "issue_not_error" if action == "n" else "issue_fixed")
        await toast(query, t(lang, "issue_dismissed" if action == "n" else "issue_closed"))
        undo = _button(f"{n}. ✓ {done} · {t(lang, 'issue_undo')}", f"iu:{issue_id}:{n}")
        await _replace_row(query, issue_id, [undo])

    return r


async def _replace_row(query: CallbackQuery, issue_id: int, new: list) -> None:
    """Change one issue's buttons and leave the other issues' as they are in the message."""
    markup = getattr(query.message, "reply_markup", None)
    if markup is None:
        return
    rows = [
        new if any((b.callback_data or "").split(":")[1:2] == [str(issue_id)]
                   and not (b.callback_data or "").startswith("il:") for b in row) else row
        for row in markup.inline_keyboard
    ]  # fmt: skip
    rows = [row for row in rows if row]
    await set_buttons(query, InlineKeyboardMarkup(inline_keyboard=rows) if rows else None)

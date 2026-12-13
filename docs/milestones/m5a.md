# M5a: One process with API, bot setup and the daily reminder

> Written for the owner. Plain words first; evidence at the end.
> M5a is split into three PRs. This report covers PR 1 (API and the shared day logic) and PR 2 (bot setup), and grows with PR 3.

## 1. What you can do now
Nothing new by hand yet: the `/api` routes answer 401 until the bot can issue a token (M6). You can check that they are closed:
```
uv run uvicorn recholl.api.app:app
curl -i localhost:8000/api/today
```
What you should see: `401 Unauthorized`. `/health` still returns `{"status":"ok"}`.

The bot's setup and settings are built and tested against a fake Telegram. Nothing starts it yet: PR 3 adds the single process, so you can't talk to your bot until then.

## 2. How it works
- `bot/`: `/start` asks time, time zone and language, and saves all three at the end. `/settings` shows everything and changes one setting at a time. "Read it" counts the day's cards once.
- The owner check runs before anything else: an update that isn't from you, in your private chat with the bot, is dropped with no reply and no stored state.
- `i18n.py` holds every text in Ukrainian and English. The bot starts in Ukrainian if your Telegram is set to it, otherwise English.
- `daily.py` holds the day, settings and statistics. The API uses it now and the bot will use the same functions, so they can't disagree.
- The day is chosen once and stored (cards in `daily_session`, questions in `quiz`), so reading a card doesn't change the quiz.
- "Read it" counts once per day.
- `GET /api/today` never writes: it shows the stored day, or a preview marked `stored: false`, without correct answers.
- `GET` and `PATCH /api/settings`, `GET /api/stats`. Every `/api` route needs a token.

## 3. Changed files
| File | Why |
|---|---|
| `src/recholl/daily.py` | the stored day, "Read it", settings, stats |
| `src/recholl/api/schemas.py`, `auth.py`, `routes.py`, `app.py` | API shapes, token check, routes |
| `src/recholl/store/protocol.py`, `store/sqlite.py` | read and write the day, quiz, answers, web tokens (tables from M4a) |
| `src/recholl/srs/day.py` | three helpers made public for reuse |
| `.env.example`, `docs/dev.md` | the two Telegram keys and how to get them |
| `tests/test_api.py` | the routes, the day and the settings |
| `src/recholl/bot/` | owner check, `/start`, `/settings`, "Read it", bot env keys (PR 2) |
| `src/recholl/i18n.py` | uk and en texts (PR 2) |
| `src/recholl/ai/redact.py` | masks Telegram tokens in logs (PR 2) |
| `tests/test_bot.py`, `test_i18n.py`, `test_ai_redact.py` | PR 2 tests |
| `pyproject.toml`, `uv.lock` | `aiogram` 3.34 (PR 2) |

## 4. Decisions made without you
The six you approved are in `docs/decisions.md` (2026-12-13).
- A day with neither cards nor questions isn't stored, so a later sync can still fill it. A day with a quiz and no cards is stored.
- Tapping "Read it" on an older day skips cards reviewed since then, so one reading isn't counted twice.
- A stored day leaves out cards and questions removed, ignored or gone stale since, so an ignored note's text is never shown.
- `/docs` and `/openapi.json` are off: only `/health` answers without a token.
- A settings change with one bad value is refused as a whole.

PR 2:
- Dialog state is kept in memory: after a restart you send `/start` again.
- A chat ID that isn't a positive number is refused, so a group can't be the "owner".
- A typed value is checked the same way as an API change.
- Changing a setting before `/start` also saves the language the bot is speaking.

Reviewer (PR 2): no critical or major findings. All six minor ones and nits are fixed: the language shown before setup, a test for chat ID masking, "Read it" on an unknown day, a double tap, non-ASCII digits in a time, and an old settings button ending a setup.

## 5. Evidence
| Accept item (from `docs/design.md` §M5a) | Measured value | How measured |
|---|---|---|
| 1. A non-owner gets no reply and no state change | 0 Bot API calls; database dump and dialog state unchanged, for a stranger, you in a group, a stranger in a group and a stranger in your chat (messages, commands, buttons; edited messages too) | `tests/test_bot.py::test_a_non_owner_gets_no_reply_and_changes_nothing` (4 cases), `test_a_stranger_cannot_touch_the_owners_setup` |
| 2. The job fires at `notify_time` ± 1 min, incl. DST | not built yet (PR 3) | — |
| 3. Every message key in `uk` and `en` | same keys and placeholders, no empty text, every key the code uses exists and none is unused | `tests/test_i18n.py` |
| 4. Idle memory ≤ 512 MB | not measured yet (PR 3) | — |
| 5. The token never appears in logs | token absent from captured logs after a failing Bot API call; an unregistered token in an API URL is masked. Container logs: checked in PR 3 | `test_the_token_stays_out_of_logs_when_a_call_fails`, `test_a_telegram_token_is_masked_even_if_never_registered` |

Reviewer (PR 1): the quiz-only day, blocked cards in a stored day, the double review and the missing time-zone test are fixed. Left as they are: malformed JSON gets 422 before the token check (nothing is read or changed), and the zone name `Factory` is accepted (it behaves as UTC).

## 6. Not done / known risks
- If a note is renamed between sending the day and "Read it", its new cards get no review from that tap.
- A day stored before its questions were imported keeps no quiz.
- The API can't be used by hand until M6 issues tokens (your choice).

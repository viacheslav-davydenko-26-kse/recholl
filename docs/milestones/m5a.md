# M5a: One process with API, bot setup and the daily reminder

> Written for the owner. Plain words first; evidence at the end.
> Built in three PRs: the API and shared day logic, the bot setup, then the reminder and the single process.

## 1. What you can do now
```
docker compose up -d --build
docker compose logs -f recholl
```
Then send `/start` to your bot and pick a time a few minutes ahead. What you should see: your cards arrive at that time, with a "Read it" button under the last one. The server pulls your notes just before, so it needs the Docker copy of the deploy key (`docs/dev.md` → "Notes repo").

## 2. How it works
- `recholl serve` runs the API, the bot and the reminder in one process. Without a bot token it serves only the API.
- Every minute the reminder asks whether today's cards are due and not yet sent. If so, it pulls the notes, picks the day, sends it and records the time. A failed send is retried the next minute.
- `bot/`: `/start` asks time, time zone and language, and saves all three at the end. `/settings` shows everything and changes one setting at a time. "Read it" counts the day's cards once.
- The owner check runs before anything else: an update that isn't from you, in your private chat with the bot, is dropped with no reply and no stored state.
- `i18n.py` holds every text in Ukrainian and English. The bot starts in Ukrainian if your Telegram is set to it, otherwise English.
- `daily.py` holds the day, settings and statistics. The API and the bot use the same functions, so they can't disagree.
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
| `pyproject.toml`, `uv.lock` | `aiogram` 3.34 (PR 2), `APScheduler` 3.11 (PR 3) |
| `src/recholl/serve.py`, `cli.py`, `Dockerfile` | `recholl serve`, the single process (PR 3) |
| `src/recholl/bot/reminder.py`, `bot/cards.py` | the minute job and card messages (PR 3) |
| `src/recholl/store/migrations/002_reminder.sql` | `daily_session.sent_at` (PR 3) |
| `src/recholl/sync/git.py` | time limits on git (PR 3) |
| `tests/test_reminder.py`, `test_serve.py` | PR 3 tests |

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

PR 3 (details in `docs/decisions.md`, "M5a-3"):
- A time skipped by the spring clock change is sent right after the jump (03:30 → 04:00); a repeated one in autumn is sent once.
- A server that was down sends later the same day; a time already past today starts tomorrow.
- Cards are sent with link previews off, and no HTTP access log is kept.

## 5. Evidence
| Accept item (from `docs/design.md` §M5a) | Measured value | How measured |
|---|---|---|
| 1. A non-owner gets no reply and no state change | 0 Bot API calls; database dump and dialog state unchanged, for a stranger, you in a group, a stranger in a group and a stranger in your chat (messages, commands, buttons; edited messages too) | `tests/test_bot.py::test_a_non_owner_gets_no_reply_and_changes_nothing` (4 cases), `test_a_stranger_cannot_touch_the_owners_setup` |
| 2. The job fires at `notify_time` ± 1 min, incl. DST | frozen clock, minute by minute over 3 days, Europe/Kyiv: 09:00 → 07:00 UTC in winter, 06:00 in summer, across both 2027 changes, one send per day; skipped and repeated 03:30 too. The real APScheduler job fires every minute at second 0, grace 60 s | `tests/test_reminder.py::test_accept2_fires_at_notify_time_across_dst` (4 cases), `test_the_job_runs_every_minute_on_the_minute` |
| 3. Every message key in `uk` and `en` | same keys and placeholders, no empty text, every key the code uses exists and none is unused | `tests/test_i18n.py` |
| 4. Idle memory ≤ 512 MB (target ≤ 200) | **200.2 MiB** of a 512 MiB limit (39%), bot polling, measured 2026-12-15 after the formatting changes; 0.2 MiB over the 200 MiB target, which is a target not a limit (it was 169.2 MiB before the card formatting was added) | `docker compose up -d --build`, `docker stats --no-stream` |
| 5. The token never appears in logs | token absent from captured logs after a failing Bot API call; an unregistered token in an API URL is masked. In the running container's logs: 0 token-shaped strings, 0 occurrences of the chat ID | `test_the_token_stays_out_of_logs_when_a_call_fails`, `test_a_telegram_token_is_masked_even_if_never_registered` |

Reviewer (PR 1): the quiz-only day, blocked cards in a stored day, the double review and the missing time-zone test are fixed. Left as they are: malformed JSON gets 422 before the token check (nothing is read or changed), and the zone name `Factory` is accepted (it behaves as UTC).

**Live test (2026-12-13, your bot, Docker):** time set to 12:30 Europe/Kyiv; the reminder was recorded sent at 10:30:00 UTC (12:30:00 Kyiv) with 2 cards. "Read it" was tapped at 10:30:41: one review for each card. After a restart there was still one send. You saw raw Markdown marks in the cards; that is fixed (`tests/test_markdown.py`; all 206 cards of your vault gave well-formed messages on this machine). You also asked for days to stand apart in the chat: each day now starts with a dated header.

Reviewer (formatting): code in quotes or indented blocks, math and `**` inside code were changed by the converter; a long run of backticks could freeze the process. All fixed with tests, as are the smaller findings (empty messages, dropped link targets, title and length handling).

## 6. Not done / known risks
- The live test used notes copied into the container by hand. The server pulling them itself in Docker is not checked until you make the Docker copy of the deploy key. The 7-day run is M9.
- Card formatting covers what your notes use; math and raw HTML in notes show as typed. A link to another note shows only its text.
- A sync slower than 40 s (a very large first clone) goes on in the background, and that day's reminder uses the notes already stored.

Reviewer (PR 3): no critical findings. Fixed: a failing send repeated the earlier cards every minute (major), a possible empty message, shutdown during a slow pull, and an empty day blocking notes that arrived later. Not changed: Ctrl+C on the CLI `recholl sync` no longer reaches git, and no test covers a shutdown in the middle of a send.
- If a note is renamed between sending the day and "Read it", its new cards get no review from that tap.
- A day stored before its questions were imported keeps no quiz.
- The API can't be used by hand until M6 issues tokens (your choice).

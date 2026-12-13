# M5a: One process with API, bot setup and the daily reminder

> Written for the owner. Plain words first; evidence at the end.
> M5a is split into three PRs. This report covers PR 1 (API and the shared day logic) and grows with the next two.

## 1. What you can do now
Nothing new by hand yet: the `/api` routes answer 401 until the bot can issue a token (M6). You can check that they are closed:
```
uv run uvicorn recholl.api.app:app
curl -i localhost:8000/api/today
```
What you should see: `401 Unauthorized`. `/health` still returns `{"status":"ok"}`.

## 2. How it works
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

## 4. Decisions made without you
The six you approved are in `docs/decisions.md` (2026-12-13).
- A day with neither cards nor questions isn't stored, so a later sync can still fill it. A day with a quiz and no cards is stored.
- Tapping "Read it" on an older day skips cards reviewed since then, so one reading isn't counted twice.
- A stored day leaves out cards and questions removed, ignored or gone stale since, so an ignored note's text is never shown.
- `/docs` and `/openapi.json` are off: only `/health` answers without a token.
- A settings change with one bad value is refused as a whole.

## 5. Evidence
| Accept item (from `docs/design.md` §M5a) | Measured value | How measured |
|---|---|---|
| 1. A non-owner gets no reply and no state change | not built yet (PR 2) | — |
| 2. The job fires at `notify_time` ± 1 min, incl. DST | not built yet (PR 3) | — |
| 3. Every message key in `uk` and `en` | not built yet (PR 2) | — |
| 4. Idle memory ≤ 512 MB | not measured yet (PR 3) | — |
| 5. The token never appears in logs | not built yet (PR 2) | — |

Reviewer (PR 1): the quiz-only day, blocked cards in a stored day, the double review and the missing time-zone test are fixed. Left as they are: malformed JSON gets 422 before the token check (nothing is read or changed), and the zone name `Factory` is accepted (it behaves as UTC).

## 6. Not done / known risks
- If a note is renamed between sending the day and "Read it", its new cards get no review from that tap.
- A day stored before its questions were imported keeps no quiz.
- The API can't be used by hand until M6 issues tokens (your choice).

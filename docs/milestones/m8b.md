# M8b: Supply reminder and deferred grading

> Written for the owner. Plain words first; evidence at the end. M8b ships as two PRs: **M8b-1** (this one: the supply reminder) and **M8b-2** (the agent channel: grades, "not an error" decisions, used-up cards).

## 1. What you can do now
```
uv run --env-file .env recholl serve
```
What you should see: about a minute after the daily cards, if questions are running out or a note has none, one message that says so and what to tell your agent. Otherwise nothing.

## 2. How it works
- `srs/supply.py` counts the questions you have never answered, without today's quiz. Fewer than 3 days' worth → a reminder.
- It also lists notes that have cards to ask about but no questions.
- The bot checks once a day, after the reminder and the day's pull. The date is stored, so a restart doesn't repeat the message.
- Only with `GENERATION_MODE=local_agent` (the default). With `server_api` the server writes the questions itself.
- To stop hearing about a note that needs no questions, add it to `.recholl-ignore`. Its cards then leave the daily reading too.

## 3. Changed files
| File | Why |
|---|---|
| `src/recholl/srs/supply.py` | the count and the rule |
| `src/recholl/srs/day.py` | the "which questions can be asked" rule, now shared with the quiz |
| `src/recholl/bot/reminder.py`, `serve.py`, `i18n.py` | the message, once a day; on only for `local_agent` |
| `tests/test_supply.py` | tests |
| `docs/` | status (M8a is done), decisions, this report |

## 4. Decisions made without you
Details in `docs/decisions.md` (M8b-1). Cheap to undo: a few lines each.
- Today's quiz doesn't count as unused.
- No reminder if you set 0 questions a day.

## 5. Evidence
| Accept item (from `docs/design.md` §M8b) | Measured value | How measured |
|---|---|---|
| 1. Fires below 3 days, fires for a note without questions, silent otherwise | fires at 29 unused, silent at 30 (10 a day); names the new note; silent for ignored, empty and blocked notes | `tests/test_supply.py::test_accept1_…` (3 tests) |
| 2. At most once a day | 1 message in 30 minutes of ticks, 0 after a restart, 1 the next day | `test_supply.py::test_accept2_at_most_once_a_day` |
| 3. The agent's grades update Answer and ReviewState and show in stats | **not done:** comes in M8b-2 | – |

On a copy of your database: 684 unused questions, so supply is fine; 2 notes have no questions.

## 6. Not done / known risks
- **Two of your notes will be named every day:** `Командний рядок.md` and `ENG121-English_for_Professional.md`. They have short cards without questions. Run the agent, or ignore them.
- When every question has been used, the skill doesn't write more for unchanged cards yet, so the "running out" message can't be fixed by running it. That comes in M8b-2. With 684 unused questions and 10 a day it is about two months away for you.
- The message hasn't been seen in real Telegram yet; tests use a fake one.

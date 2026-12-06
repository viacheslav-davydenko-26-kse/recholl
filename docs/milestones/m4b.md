# M4b: FSRS and the daily session

> Written for the owner. Plain words first; evidence at the end.

## 1. What you can do now
```
uv run --env-file .env recholl sync
uv run --env-file .env recholl today --date 2026-12-08
```
What you should see: the cards you would read that day (heading, ID, words) and the quiz: 10 questions, each tagged `[choice|open, pool]`, where the pool says why it was picked (`due`, `today`, `new`, `other`). `--seed N` gives another valid day; `--json` prints it as JSON. Nothing is written: it's a preview.

On your vault today (nothing reviewed yet, so every card is new): 2 cards, 264 words, 10 questions (8 choice, 2 open), 5 on today's cards and 5 on new ones.

## 2. How it works
- `srs/review.py`: FSRS with your settings: days only (no minute steps), no random fuzz.
  - `mark_read`: every "Read it" is a review rated Good. The first one starts the card's schedule; a due card read again moves on.
  - `record_answer`: turns a score into a rating (≥ 0.8 Good, ≥ 0.5 Hard, < 0.5 Again) and applies it as one review of each card the question is about that you have read. On a card you haven't read yet it is practice only, so the card stays new and is read in order.
  - M5 calls these when you tap "Read it" and answer.
- `srs/day.py`: `build_day(store, date, seed)`:
  - **cards:** due ones first (most overdue first), then new ones in note order, up to `cards_per_day` (default 2) and 400 words
  - **quiz:** `questions_per_day` (default 10), 20 % open: one question on each of today's cards first, then due cards, more on today's cards (at most half in all), new cards, and other cards only when those run out; spread one question per card before a second
  - **skipped:** cards with an open NoteIssue, stale or retired questions, deleted or ignored notes
  - **"today":** ends at midnight in your time zone (`Europe/Kyiv` by default; changeable in the bot from M5a)
- The same date and seed always give the same day. `recholl today` shows it.

## 3. Changed files
| File | Why |
|---|---|
| `src/recholl/srs/review.py` | FSRS reviews: reading, answers, ratings |
| `src/recholl/srs/day.py` | `build_day`: cards and quiz for a date |
| `src/recholl/cli.py` | `recholl today [--date] [--seed] [--json]` |
| `src/recholl/store/protocol.py`, `store/sqlite.py` | NoteIssue rows and owner settings |
| `pyproject.toml`, `uv.lock` | `fsrs` 6.3.4 (approved in design §4) |
| `tests/test_srs.py` | the five Accept items, ratings, 80/20, supply, words, stale questions, CLI |
| `docs/*` | decisions, status, a pytest lesson in `dev.md` |

## 4. Decisions made without you
Each one is also in `docs/decisions.md` (2026-12-07, M4b; your four answers are items 1–4).
- Your answers to the reviewer's questions (decisions 2, 3 and 6): every reading is a review; answers on unread cards are practice only; one question on each of today's cards first; other cards fill the quiz only when due and new run out.
- New cards are offered in note order (path, then position), so a note is read from the top. Cheap to undo: one sort.
- Bad settings: `cards_per_day` is kept within 1–3 and `questions_per_day` within 0–50; a non-number or an unknown time zone falls back to the default with a warning.
- A two-card question counts against today's half if either card is today's.
- An open issue blocks the card whose text contains its quote; if no card contains it, the whole note is blocked until the issue is fixed or dismissed.
- No "least recently asked" ordering yet: there are no stored quizzes until M5.

## 5. Evidence
| Accept item (from `docs/design.md` §M4b) | Measured value | How measured |
|---|---|---|
| 1. After skipping 1 or 3 days: exactly `cards_per_day` cards and `questions_per_day` questions, overdue first | after 6 normal days and 1 or 3 skipped days, with `cards_per_day` 1, 2 and 3: exactly that many cards and 10 questions; more cards were due than shown, and those shown are the most overdue, in due order. Due cards also come before new ones. | `tests/test_srs.py::test_accept1_after_skipping_days_the_usual_volume_overdue_first` (6 cases), `test_due_cards_come_before_new_and_new_in_note_order` |
| 2. Of two identical cards, the one answered wrong is due first | read together; one answered 0, the other 1: wrong `due` < right `due`, lapses 1 vs 0 | `test_accept2_the_card_answered_wrong_comes_back_sooner` |
| 3. Questions on today's cards ≤ 50 % of the quiz; the rest due or new | 30 stores (1, 3 and 8 choice questions per card × 10 seeds), one day each: 10 questions, ≤ 5 on today's cards; two-card questions too. Over 20 lived days, questions on other cards appear only when no new card is left outside today and every due-card question is used (your choice) | `test_accept3_todays_cards_get_at_most_half_the_quiz`, `test_a_two_card_question_touching_today_counts_as_today`, `test_cards_read_every_day_never_repeat_and_follow_note_order` |
| 4. Cards with an open NoteIssue are never selected | over 12 days, neither the quoted card nor any card of a note whose quote matches no card was shown or quizzed; a dismissed issue blocks nothing | `test_accept4_cards_with_an_open_note_issue_are_never_selected` |
| 5. The same date and seed give the same day | identical cards, questions and pools; 5 seeds give more than one day | `test_accept5_same_date_and_seed_same_day` |

Reviewer cases, now tested: a card read every day never repeats the next day and new cards are read in note order (20 days); each of today's cards gets a question even when 40 cards are due; an answer on an unread card changes nothing; a re-read due card moves on; the day ends at midnight Kyiv (a card due 23:30 Kyiv counts, 00:30 doesn't); bad settings fall back.

The tests were also checked against mutations of `day.py` and `review.py` (reversed due order, no today limit, no issue blocking, two-card questions keyed only to their first card, an unseeded random, no question per today card, answers on unread cards counted, only the first reading counted, reversed note order, other before new): each mutation makes `tests/test_srs.py` fail.

Other measurements: `srs` import peak 6 MB traced; Docker image 343 MB, the same as after M4a (`docker image ls recholl:local` after `docker compose build`).

## 6. Not done / known risks
- Nothing stores a day yet: the DailySession and Quiz rows, and calling `mark_read` / `record_answer`, come with the bot (M5a/M5b).
- New cards are quizzed before you read them (decision 2 of the plan: quizzes include new cards); those answers are practice only.
- No question rotation yet (see §4).
- Reading counts as a successful review (your choice): a card read but never answered wrong keeps moving out.
- NoteIssues match notes by path. If a note is renamed while an issue on it is open, the issue stops blocking it. M7 creates issues and should follow renames.

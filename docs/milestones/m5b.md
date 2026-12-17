# M5b: Quiz in the bot

> Written for the owner. Plain words first; evidence at the end.
> Built in five PRs: #23 quiz logic, #24 messages, #25 the quiz in the chat, #26 AI grading, then `/stats`, ordering and this report.

## 1. What you can do now
```
docker compose up -d --build
```
What you should see: after "Read it" the bot offers **Start quiz (10)**. Answer, tap Submit, read the results, then send `/stats`.

## 2. How it works
- Each question is one message. Options are listed in the text and you tap a number. A typed answer is saved only after Confirm.
- A choice is saved and scored at the tap, and the first tap is final. Right or wrong is shown after Submit.
- After Submit the choice results arrive at once. The AI then grades the open answers in a worker thread, so the bot and the reminder go on.
- No key, no budget or a failed call: you see the reference answer, and the answer stays saved as "not graded". With a key there is a **Grade again** button; nothing is retried by itself.
- Your place is the first question without an answer in the database, so a restart only loses a text you hadn't confirmed.
- Starting a newer quiz closes the unfinished older one, grades its open answers and shows its results.
- All of this is in `quiz.py`, without Telegram code, for the M6 page to use too.

## 3. Changed files
| File | Why |
|---|---|
| `src/recholl/quiz.py` | start, answer, submit, grade |
| `src/recholl/store/protocol.py`, `sqlite.py` | read and write answers and quizzes (no migration); recording a paid call waits for another thread's transaction |
| `src/recholl/bot/quiz.py`, `quiz_text.py`, `send.py`, `cards.py` | the quiz in the chat, its messages, one shared way to send |
| `src/recholl/bot/day.py`, `reminder.py` | the start button after "Read it" and on a day without cards; `/stats` |
| `src/recholl/srs/day.py` | least recently answered questions first |
| `src/recholl/serve.py`, `bot/app.py`, `ai/config.py` | the AI adapter reaches the bot |
| `src/recholl/i18n.py`, `daily.py` | uk and en texts; shuffled options in `GET /api/today` |
| `tests/test_quiz.py`, `test_quiz_text.py`, `test_bot_quiz.py`, `test_quiz_grading.py` | new tests |

## 4. Decisions made without you
The seven you approved with the plan are in `docs/decisions.md` (2026-12-17, "M5b plan"). The others are there too, under M5b-1 to M5b-5:
- Options are shuffled: the agent wrote the right one first in all 486 of your choice questions.
- Invalid AI settings in `.env` stop the server at the start, with a message.
- Tapping "Read it" again offers the quiz again, so a failed send can't hide it.
- Five PRs instead of four, because the bot part was too large. #25 and #26 are still about 540 and 480 lines, half of them tests.

## 5. Evidence
| Accept item (from `docs/design.md` §M5b) | Measured value | How measured |
|---|---|---|
| 1. A 10-question quiz with a mocked Bot API; Answer rows match the choices | 10 rows, each equal to the option text shown next to the tapped number, in quiz order | `tests/test_bot_quiz.py::test_accept1_and_3_a_ten_question_quiz_without_a_key` |
| 2. Only the confirmed text is stored | no row before Confirm; then only the second text; the old Confirm saves nothing | `test_accept2_only_the_confirmed_text_is_stored` |
| 3. No AI key: reference answer, `score=null`, no AI call | 2 reference answers shown, 2 null scores, 0 `ai_usage` rows | same test as item 1 |
| 4. `/stats` equals `GET /api/stats` | all 5 numbers equal after a graded quiz (accuracy as a rounded percent) | `tests/test_quiz_grading.py::test_accept4_stats_equal_the_api` |

Your extra cases:
| Case | Measured value | Test |
|---|---|---|
| Double tap, Confirm or Submit | one answer, one review | `test_a_double_tap_is_one_answer`, `test_accept2_…`, `test_two_threads_give_one_answer` |
| Repeated or simultaneous grading | 2 provider calls for 2 open answers | `test_submit_grades_the_open_answers_once`, `test_two_gradings_at_once_pay_once` |
| A hanging AI call doesn't freeze the bot or the reminder | `/settings` answered and the reminder sent meanwhile | `test_grading_does_not_freeze_the_bot_or_the_reminder` |
| Telegram's limits | 5000-character options, prompts and explanations: every message ≤ 4096 units, every callback ≤ 64 bytes | `test_long_texts_fit_telegrams_limits` (4 cases) |

Idle memory in Docker: **177.5 MiB** of 512, bot polling, AI key set (2026-12-17). The database was new and empty, so this isn't comparable with M5a's 200.2 MiB, which was measured after real use.

**Live test on your phone:** not done yet. M5b stays "in review" until it is.

## 6. Not done / known risks
- If the server is killed during an AI call, the call may be billed without being recorded (a fraction of a cent). The answer stays and can be graded again.
- Stopping the server in the middle of a grading can take up to Docker's 30 s limit. The grade or the results can then be missing in the chat: tap Start quiz to see them.
- If a note becomes ignored later, its question text is wiped, but the option you chose stays in your answers.
- A mis-tap on a choice can't be corrected.
- The quiz has no HTTP routes until M6.

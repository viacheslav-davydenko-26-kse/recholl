# M5b: Quiz in the bot

> Written for the owner. Plain words first; evidence at the end.
> Built in five PRs: #23 quiz logic, #24 messages, #25 the quiz in the chat, #26 AI grading, #27 `/stats`, ordering and this report, then the fixes from the review.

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
- Your place is the first question without an answer in the database, so a restart only loses a text you hadn't confirmed. If a message is lost on the way, grading still runs and a button brings the results back.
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
- Five PRs instead of four, because the bot part was too large, plus one for the review fixes. #25 and #26 are still about 540 and 480 lines, half of them tests.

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

**Reviewer** (whole milestone, fresh context): no critical findings; 3 major, 7 minor, 3 nits.
| Finding | Handled |
|---|---|
| Major: one failed Telegram call after Submit lost the results and skipped the grading | fixed; tests fail each call in turn, also for an older quiz |
| Major: typed text could be saved under a question you never saw, after a sync | fixed: it is refused and the current question is asked again |
| Major: correcting a message in Telegram before Confirm saved the old text | fixed |
| Confirm left an open setting waiting | fixed |
| AI feedback about a note ignored during the call was kept and sent | fixed; older feedback stays stored, see §6 |
| An unexpected error hid grades already saved | fixed |
| An answer starting with "/" was impossible | fixed |
| A model without a price looked like a silent AI | fixed: the server says so at the start |
| Options differing only in Markdown marks looked the same | fixed: shown as typed |
| Six guards had no test | five tests added; the re-read before grading is covered by the ignored-note test |
| Nits: "answered (0)", a test that could hang | fixed |
| Nit: an answer over 4096 characters | answered: see §6 |

**Live test (2026-12-17, your phone, your bot, Docker):** you reported that everything works. The server's database agrees: one quiz of 10 questions, submitted, with 10 answers and no duplicates (8 choices, 2 open answers graded by `claude-haiku-5-5`, none left ungraded). The two gradings cost $0.0002 in total. Memory after the quiz: 185.9 MiB of 512.

## 6. Not done / known risks
- If the server is killed during an AI call, the call may be billed without being recorded (a fraction of a cent). The answer stays and can be graded again.
- Stopping the server in the middle of a grading can take up to Docker's 30 s limit. The grade or the results can then be missing in the chat: tap Start quiz to see them.
- If a note becomes ignored later, its question text is wiped, but the option you chose and the AI's feedback stay in your answers.
- Telegram splits a text over 4096 characters into several messages; only the last part can be confirmed.
- A mis-tap on a choice can't be corrected.
- The quiz has no HTTP routes until M6.

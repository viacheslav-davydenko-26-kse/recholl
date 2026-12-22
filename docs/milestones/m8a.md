# M8a: The server generates questions

> Written for the owner. Plain words first; evidence at the end. M8a ships as two PRs: **M8a-1** (this one: the generator, the measurement, your sample) and **M8a-2** (storage, sync, the daily job, the switch).

## 1. What you can do now
```
uv run --env-file .env python scripts/eval_generation.py tests/fixtures/notes --out .local/m8/try    # paid: about 1.5 cents
```
What you should see: a summary with tokens and cost, and `.local/m8/try/sheet.md` with each question next to its card.

The server itself doesn't generate anything yet. `GENERATION_MODE` comes in M8a-2.

## 2. How it works
- `generate/generator.py` sends one card to the AI and gets back questions as JSON. The call goes through the budget guard with `purpose=generate`.
- The model writes only the content. Code adds the card ID, hash, language, commit and the `note › heading` citation.
- Every question must pass the M2 models and the same rules as `recholl validate`. Bad ones are dropped, good ones kept. If none can be used, the card is asked for once more.
- A card that teaches nothing (a link, a command) gets no questions.
- Nothing is written to the notes or the database, except the spending.

## 3. Changed files
| File | Why |
|---|---|
| `src/recholl/generate/generator.py` | the prompt, reply parsing, one card → questions |
| `scripts/eval_generation.py` | the measurement and the sheet for reading |
| `tests/test_generate.py`, `tests/test_eval_generation.py`, `tests/data/m8/replies.json` | tests; the real replies of run 5 |
| `docs/` | status (M7 is done), decisions, dev notes, this report |

## 4. Decisions made without you
Details in `docs/decisions.md` (M8a-1). All cheap to undo: they are in one file.
- One call per card, thinking on, equal points for each idea in an open answer.
- A card that teaches nothing gets no questions.

## 5. Evidence
| Accept item (from `docs/design.md` §M8a) | Measured value | How measured |
|---|---|---|
| 1. Server output for the fixtures passes the M2 validator | 41 questions on 12 cards, 0 problems, 0 cards left | `tests/test_generate.py::test_accept1_recorded_server_output_passes_the_m2_validator` (real replies of run 5; the prompt got stricter rules after it, and the fixtures were not run again. V3 used the final prompt: 98 questions, 0 dropped) |
| 2. Monthly cost ≤ $2 | about **$0.33** in a heavy month, **$0.77** in the worst first month | table below, from measured tokens |
| 3. Budget reached → one notice, no more calls | **not done:** comes in M8a-2 | – |
| 4. Unchanged cards → 0 calls | **not done:** comes in M8a-2 | – |
| Your sample: ≥ 27 of 30 correct | **missed twice: 24, then 26 of 30** (25 before your ruling); you accepted this | `.local/m8/sample.md` and `sample3.md`, judged strictly by Claude at your request |

### All paid runs
2026-12-22, model `claude-haiku-5-5`, `scripts/eval_generation.py`.

| Run | Notes | Prompt | Thinking | Cards | Calls | Questions | Tokens in/out | Cost |
|---|---|---|---|---|---|---|---|---|
| 1 | fixtures | first | off | 12 | 12 | 40 of 41 | 15869/10772 | $0.006973 |
| 2 | fixtures | first | on | 12 | 13 | 40 of 41 | 16964/28103 | $0.015748 |
| 3 | fixtures | explanation rule | on | 12 | 13 | 41 of 41 | 17367/29517 | $0.016495 |
| 4 | fixtures | equal points | on | 12 | 12 | 41 of 41 | 15905/24600 | $0.013891 |
| V1 | your vault | as run 4 | on | 20 | 20 | 67 of 68 | 25388/40616 | $0.022847 |
| 5 | fixtures | rules from V1 | on | 12 | 12 | 41 of 41 | 17261/23486 | $0.013469 |
| V2 | your vault, 20 other cards | title and headings are data | on | 20 | 20 | 71 of 74 | 28347/41824 | $0.023747 |
| V3 | your vault, 30 other cards | final: graded facts must be in the card | on | 30 | 30 | 98 of 105 | 47010/62564 | $0.035983 |
| Checker test | the 60 judged questions, 54 cards | checking prompt, not in the code | on | 54 | 54 | – | 70284/27796 | $0.020926 |

Total: 186 calls, $0.170. The plan had 116 calls and $0.40 with one vault run; you approved V2, V3 and the checker test separately. In runs 2 and 3 one reply wasn't valid JSON and was asked for again.

**Code questions:** I ran the code of every "what does this print" question that has a complete program and compared the output with the marked answer: 99 of 99 are right (77 in the fixture runs, 6 in V1, 4 in V2, 12 in V3).

**What reading all of V1 found** (67 questions, prompt of run 4):
- 1 wrong: "which path is absolute?" had more than one right option.
- 3 can't be answered: they ask about code that isn't shown ("in the first guessing game").
- 3 came from a card with only a shell command, and use facts that aren't in the note.
- A few explanations mention "the card" or what a good answer should contain.

The prompt then got a rule against each of these. V1 is not your sample, because the prompt was changed after it.

**What reading all of V2 found** (71 questions; read by Claude, not by you):
- No question with two right options, and the one card that holds only a link got no questions, as it should.
- 1 bad: "kept its budget figures ___ from the other departments" with the answer "silo" doesn't fit grammatically.
- 2 doubtful: one refers to a "mini-example of a receipt" that isn't shown, though it gives the formats it asks about. One asks why a more powerful model makes statistical problems worse, which the note doesn't say.
- 4 more mention the note, the card or "the text" in the question, and some explanations still say what an answer should contain.
- 1 explanation named "the third option" (and 1 in run 5). Options are shuffled, so code now removes such sentences.

**First sample:** 30 questions picked at random, 10 from run 5 and 20 from V2 (21 notes; 20 choice, 10 open). It is in `.local/m8/sample.md`, not in git.

**Result: 24 of 30, below the pass mark of 27.** You asked Claude to judge it, very strictly: anything graded that the card doesn't say counts against the question.
- 2 `wrong`: the "silo" gap above, and a question whose key term ("manufacturer") isn't in the note's word list, while "supplier", which is, would fit too.
- 4 `off-note`: they grade or need a fact the card doesn't state. In 3 of them the fact is small or follows easily; a softer reader could pass those, which would give 27.
- This strict reading found problems that the first reading of V2 above had missed, so that list is too short.

**Second sample: 25 of 30, still below 27.** After the first result the prompt got three rules: everything graded must be written in the card, no other term in the card may fit as well, and a gap sentence must be correct with the answer in it. The sample is 30 questions from V3 (28 notes; 19 choice, 11 open), judged just as strictly. It is in `.local/m8/sample3.md`.
- 2 rubrics accept too little: one asks for "two other achievements" when the card lists more than two, one asks where a value comes from but gives nothing for "the command line".
- 1 repeats a mistake in the note (clock frequency as "the smallest unit of time").
- 1 has a right answer, but its explanation adds a claim that isn't in the card and is mostly untrue.
- 1 grades a fact the card only implies.
- 3 of the 5 are arguable; a softer reader could pass them, which would give 28.
- `off-note` fell from 4 to 1, but new kinds of mistakes appeared. One more question than before is within chance, so this doesn't show that the prompt got better.
- 2 cards (a list of links and a short outline) got no questions, as they should. Only the 30 sampled questions of V3 were read, not all 98.

**Checker test: not good enough.** A second call per card looked at the 60 judged questions and could reject them. Decided before the run: worth building if it catches at least 8 of the 11 bad ones and drops at most 10 of the 49 good ones. It caught **4 of 11** and dropped **5 of 49**.
- It caught 4 of the 5 clear faults, and none of the 6 arguable ones.
- 2 of the 5 "good" ones it dropped have a real weakness that the strict reading had missed (sample 3, questions 8 and 29). Counting them as bad would make that sample 23 of 30.
- The checking prompt was written after the faults were known, so on new questions it may do worse.
- It cost $0.0004 a card, but mostly with one question per card; a real card has 3 or 4.

**Your ruling on the five arguable questions of sample 3** (2, 8, 14, 21, 29): you accepted 8, 21 and 29. That makes it **26 of 30**, one short of 27.

**You accepted 26 of 30** (2026-12-22), although the pass mark is 27. The mark itself didn't change. About 1 server question in 8 may have a flaw by your ruling, up to 1 in 4 by the strictest count.

**A stronger model doesn't fit the budget.** `claude-sonnet-5-6` costs 20 times as much per token ($2/$10 per million, checked 2026-12-22). With the same token counts that is about $0.024 a card: about $4.40 for generation in a heavy month and $10.50 in the worst first month, against the $2 target. Not tried.

### Monthly cost
Measured in V3 (30 cards, final prompt): 1,567 tokens in and 2,085 out per card, **$0.0012 a card**. Check and grading costs are from the M7 and M3 reports; the check is scaled to today's 288,000 characters.

| | Heavy month | Worst first month |
|---|---|---|
| Generation: one whole note edited every day (184 cards) | $0.22 | $0.22 |
| Generation: all 252 cards once | – | $0.30 |
| Note check (M7): one note a day | $0.10 | $0.10 |
| Note check: all notes once | – | $0.14 |
| Grading 60 open answers | $0.01 | $0.01 |
| **Total** | **$0.33** | **$0.77** |

Your git history shows less: about 200 new or changed cards in 8 weeks, so about $0.13 a month for generation.

## 6. Not done / known risks
- The server doesn't use the generator yet (M8a-2).
- Passing the validator doesn't prove a question is right. Nothing on the server checks that a wrong option is really wrong.
- The prompt was written by a Claude model and the questions were read by one. The samples were judged by Claude too, at your request, so there is no independent check yet.
- The code check covers only questions with a complete program.
- A question or explanation can still mention "the note" or what a good answer contains. No code checks for it.
- The fixtures were not run with the final prompt.
- Other models (OpenAI-compatible, local) were not tried.

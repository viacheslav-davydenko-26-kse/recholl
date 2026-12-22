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
| `tests/test_generate.py`, `tests/data/m8/replies.json` | tests; the real replies of run 5 |
| `docs/` | status (M7 is done), decisions, dev notes, this report |

## 4. Decisions made without you
Details in `docs/decisions.md` (M8a-1). All cheap to undo: they are in one file.
- One call per card, thinking on, equal points for each idea in an open answer.
- A card that teaches nothing gets no questions.

## 5. Evidence
| Accept item (from `docs/design.md` §M8a) | Measured value | How measured |
|---|---|---|
| 1. Server output for the fixtures passes the M2 validator | 41 questions on 12 cards, 0 problems, 0 cards left | `tests/test_generate.py::test_accept1_recorded_server_output_passes_the_m2_validator` (real replies of run 5) |
| 2. Monthly cost ≤ $2 | about **$0.32** in a heavy month, **$0.75** in the worst first month | table below, from measured tokens |
| 3. Budget reached → one notice, no more calls | done except: M8a-2 | – |
| 4. Unchanged cards → 0 calls | done except: M8a-2 | – |
| Your sample: ≥ 27 of 30 correct | **not made yet:** it needs one more vault run, which waits for your approval | – |

### All paid runs
2026-12-22, model `claude-haiku-5-5`, `scripts/eval_generation.py`.

| Run | Notes | Prompt | Thinking | Cards | Calls | Questions | Tokens in/out | Cost |
|---|---|---|---|---|---|---|---|---|
| 1 | fixtures | first | off | 12 | 12 | 40 of 41 | 15869/10772 | $0.006973 |
| 2 | fixtures | first | on | 12 | 13 | 40 of 41 | 16964/28103 | $0.015748 |
| 3 | fixtures | explanation rule | on | 12 | 13 | 41 of 41 | 17367/29517 | $0.016495 |
| 4 | fixtures | equal points | on | 12 | 12 | 41 of 41 | 15905/24600 | $0.013891 |
| V1 | your vault | as run 4 | on | 20 | 20 | 67 of 68 | 25388/40616 | $0.022847 |
| 5 | fixtures | final | on | 12 | 12 | 41 of 41 | 17261/23486 | $0.013469 |

Total: 82 calls, $0.089, of the 116 calls and $0.40 you approved. In runs 2 and 3 one reply wasn't valid JSON and was asked for again.

**Code questions:** I ran the code of every "what does this print" question that has a complete program and compared the output with the marked answer: 83 of 83 are right (77 in the fixture runs, 6 in V1).

**What reading all of V1 found** (67 questions, prompt of run 4):
- 1 wrong: "which path is absolute?" had more than one right option.
- 3 can't be answered: they ask about code that isn't shown ("in the first guessing game").
- 3 came from a card with only a shell command, and use facts that aren't in the note.
- A few explanations mention "the card" or what a good answer should contain.

The final prompt has a rule against each of these. Run 5 shows none of the first three, but the fixtures have no such cards, so only a new vault sample can show whether it worked. The last one is still there in run 5: one explanation says what an answer should contain, and one mentions "the first option", which is misleading because options are shuffled. V1 is not your sample, because the prompt was changed after it.

### Monthly cost
Measured in V1: 1,269 tokens in and 2,031 out per card, **$0.00114 a card**. Check and grading costs are from the M7 and M3 reports; the check is scaled to today's 288,000 characters.

| | Heavy month | Worst first month |
|---|---|---|
| Generation: one whole note edited every day (184 cards) | $0.21 | $0.21 |
| Generation: all 252 cards once | – | $0.29 |
| Note check (M7): one note a day | $0.10 | $0.10 |
| Note check: all notes once | – | $0.14 |
| Grading 60 open answers | $0.01 | $0.01 |
| **Total** | **$0.32** | **$0.75** |

Your git history shows less: about 200 new or changed cards in 8 weeks, so about $0.13 a month for generation.

## 6. Not done / known risks
- The server doesn't use the generator yet (M8a-2).
- Passing the validator doesn't prove a question is right. Nothing on the server checks that a wrong option is really wrong.
- The prompt was written by a Claude model and the questions were read by one. Your sample is the independent check.
- The code check covers only questions with a complete program.
- An explanation can still mention "the first option" or what a good answer contains. No code checks for it.
- Other models (OpenAI-compatible, local) were not tried.

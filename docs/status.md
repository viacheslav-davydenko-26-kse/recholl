# Status

> **Rule:** update this file in the same PR as the work, including small fixes outside milestones. A new session starts here.

| Milestone | State | In plain words | Report |
|---|---|---|---|
| M0 | done | Empty app with checks, CI and Docker | [m0](milestones/m0.md) |
| M1 | done | Turn notes into readable cards | [m1](milestones/m1.md) |
| M2a | done | Question format the server can trust, and `recholl validate` | [m2a](milestones/m2a.md) |
| M2b | done | Your agent writes the questions (skill, `recholl init`, your 30-question check) | [m2b](milestones/m2b.md) |
| M3 | in review | AI grades open answers and never overspends. M3a (budget guard, redaction) is up; M3b (providers, grading, your 10 grades) follows | [m3](milestones/m3.md) |
| M4a | not started | Server pulls the notes repo and keeps progress through renames | — |
| M4b | not started | Picks each day's cards and quiz | — |
| M5a | not started | The daily reminder arrives in Telegram | — |
| M5b | not started | The whole quiz in Telegram | — |
| M6 | not started | The same day in the browser | — |
| M7 | not started | Finds errors in your notes (opt-in) | — |
| M8a | not started | The server can generate questions itself | — |
| M8b | not started | Reminds you to generate; grades open answers later | — |
| M9 | not started | Export and restore, install in 15 min | — |

States: not started · in progress · in review (PR open) · done · blocked.

## Next step
M3b: providers, grading prompt, `recholl grade`, then the 10-answer check (`docs/design.md` §M3). Needs from the owner: the AI key in `.env` and the 10 grades in `tests/fixtures/grading/`.

## Open items for the owner
- Before M3b: put an AI key in `.env` (`AI_API_KEY`; names are in `.env.example`) and grade the 10 answers in `tests/fixtures/grading/`.
- Before M4a: create the notes repo and its read-only deploy key.
- Before M5a: get a bot token from @BotFather and your `chat_id`.

## Last updated
2026-12-06: M3a (budget guard and redaction) in review. Earlier the same day: M2 done. M2a (#4) and M2b (#6, #7) are merged; the owner accepted the delegated 30-question check (30/30 ok from 24 notes).

# Status

> **Rule:** update this file in the same PR as the work, including small fixes outside milestones. A new session starts here.

| Milestone | State | In plain words | Report |
|---|---|---|---|
| M0 | done | Empty app with checks, CI and Docker | [m0](milestones/m0.md) |
| M1 | done | Turn notes into readable cards | [m1](milestones/m1.md) |
| M2a | in review (PR open) | Question format the server can trust, and `recholl validate` | [m2a](milestones/m2a.md) |
| M2b | in progress | Your agent writes the questions (skill, `recholl init`, your 30-question check) | — (on branch `m2b-skill`) |
| M3 | not started | AI grades open answers and never overspends | — |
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
Owner: review and merge the M2a PR (format v1, `recholl validate`). M2b (skill, `recholl init`, your 30-question sheet) follows as a PR based on it.

## Open items for the owner
- Before M2b: choose ≥ 20 real notes for the 30-question check.
- Before M3: put an AI key in `.env`.
- Before M4a: create the notes repo and its read-only deploy key.
- Before M5a: get a bot token from @BotFather and your `chat_id`.

## Last updated
2026-12-06: M2a ready for review: `/verify M2a` run, 105 tests pass; M2b built on its own branch.

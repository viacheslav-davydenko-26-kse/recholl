# Status

> **Rule:** update this file in the same PR as the work, including small fixes outside milestones. A new session starts here.

| Milestone | State | In plain words | Report |
|---|---|---|---|
| M0 | done | Empty app with checks, CI and Docker | [m0](milestones/m0.md) |
| M1 | done | Turn notes into readable cards | [m1](milestones/m1.md) |
| M2a | done | Question format the server can trust, and `recholl validate` | [m2a](milestones/m2a.md) |
| M2b | in review (PR open) | Your agent writes the questions (skill, `recholl init`, your 30-question check) | [m2b](milestones/m2b.md) |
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
Owner: confirm the 30-question check in `docs/milestones/m2b.md` (Claude checked it at your request: 30/30 ok from 24 notes) and merge its PR. Then M3: AI adapter, grading and the budget guard (`docs/design.md` §M3). Put an AI key in `.env` first.

## Open items for the owner
- Before M3: put an AI key in `.env`.
- Before M4a: create the notes repo and its read-only deploy key.
- Before M5a: get a bot token from @BotFather and your `chat_id`.

## Last updated
2026-12-06: M2a merged (#4), M2b merged (#6); the 30-question check on your vault is recorded (30/30 ok, checked by Claude at your request).

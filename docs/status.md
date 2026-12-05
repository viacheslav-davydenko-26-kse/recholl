# Status

> **Rule:** update this file in the same PR as the work, including small fixes outside milestones. A new session starts here.

| Milestone | State | In plain words | Report |
|---|---|---|---|
| M0 | done | Empty app with checks, CI and Docker | [m0](milestones/m0.md) |
| M1 | done | Turn notes into readable cards | [m1](milestones/m1.md) |
| M2a | in review (PR open) | Question format the server can trust, and `recholl validate` | [m2a](milestones/m2a.md) |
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
Owner: review and merge the M2a PR (#4), then the M2b PR based on it. Then run the skill on ≥ 20 of your notes and fill in the 30-question sheet in `docs/milestones/m2b.md`.

## Open items for the owner
- Before M2b: choose ≥ 20 real notes for the 30-question check.
- Before M3: put an AI key in `.env`.
- Before M4a: create the notes repo and its read-only deploy key.
- Before M5a: get a bot token from @BotFather and your `chat_id`.

## Last updated
2026-12-06: M2a and M2b in review; `/verify` passes except your 30-question check; 130 tests pass.

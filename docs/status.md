# Status

> **Rule:** update this file in the same PR as the work, including small fixes outside milestones. A new session starts here.

| Milestone | State | In plain words | Report |
|---|---|---|---|
| M0 | done | Empty app with checks, CI and Docker | [m0](milestones/m0.md) |
| M1 | in review (PR open) | Turn notes into readable cards | [m1](milestones/m1.md) |
| M2 | not started | Your agent writes the questions | — |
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
Owner: run `recholl cards` on the real vault and fill in `docs/milestones/m1.md` §5, then merge the M1 PR. Then M2: local-agent generation and `.recholl/` format v1 (`docs/design.md` §M2).

## Open items for the owner
- Before M2: choose ≥ 20 real notes for the 30-question check.
- Before M3: put an AI key in `.env`.
- Before M4a: create the notes repo and its read-only deploy key.
- Before M5a: get a bot token from @BotFather and your `chat_id`.

## Last updated
2026-12-05: M1 built (notes → cards, `recholl cards`); PR open, waiting for the owner's vault run.

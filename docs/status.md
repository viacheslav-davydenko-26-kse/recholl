# Status

> **Rule:** update this file in the same PR as the work, including small fixes outside milestones. A new session starts here.

| Milestone | State | In plain words | Report |
|---|---|---|---|
| M0 | not started | Empty app with checks, CI and Docker | — |
| M1 | not started | Turn notes into readable cards | — |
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
M0: scaffolding (see `docs/design.md` §M0).

## Open items for the owner
- Push the initial commit: `git push -u origin main`.
- After M0 merges, protect `main`: require a PR and the CI check.
- Before M2: choose ≥ 20 real notes for the 30-question check.
- Before M3: put an AI key in `.env`.
- Before M4a: create the notes repo and its read-only deploy key.
- Before M5a: get a bot token from @BotFather and your `chat_id`.

## Last updated
2026-12-05: bootstrap (design, workflow, checks).

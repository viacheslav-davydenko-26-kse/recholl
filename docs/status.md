# Status

> **Rule:** update this file in the same PR as the work, including small fixes outside milestones. A new session starts here.

| Milestone | State | In plain words | Report |
|---|---|---|---|
| M0 | done | Empty app with checks, CI and Docker | [m0](milestones/m0.md) |
| M1 | done | Turn notes into readable cards | [m1](milestones/m1.md) |
| M2a | done | Question format the server can trust, and `recholl validate` | [m2a](milestones/m2a.md) |
| M2b | done | Your agent writes the questions (skill, `recholl init`, your 30-question check) | [m2b](milestones/m2b.md) |
| M3 | done | AI grades open answers and never overspends: 9 of 10 grades match yours, about $0.006 a month | [m3](milestones/m3.md) |
| M4a | done | Server pulls the notes repo and keeps progress through renames | [m4a](milestones/m4a.md) |
| M4b | done | Picks each day's cards and quiz | [m4b](milestones/m4b.md) |
| M5a | in review (PR open) | The daily reminder arrives in Telegram | [m5a](milestones/m5a.md) |
| M5b | not started | The whole quiz in Telegram | — |
| M6 | not started | The same day in the browser | — |
| M7 | not started | Finds errors in your notes (opt-in) | — |
| M8a | not started | The server can generate questions itself | — |
| M8b | not started | Reminds you to generate; grades open answers later | — |
| M9 | not started | Export and restore, install in 15 min | — |

States: not started · in progress · in review (PR open) · done · blocked.

## Next step
M5a, one process with API, bot setup and the daily reminder (`docs/design.md` §M5a). The plan is approved, in three PRs: (1) API and the shared day logic (#18), (2) bot setup (#19), both merged; (3) reminder and single process (in review). Waiting for one live reminder.

## Open items for the owner
- Replace the notes deploy key: its private half was shared in a chat on 2026-12-07 (steps in `docs/dev.md` → "Notes repo", step 1–2; delete the old `recholl-server` deploy key on GitHub).
- For M5a: make the Docker copy of the deploy key (`docs/dev.md` → "Notes repo"), then check that one reminder arrives on time.

## Last updated
2026-12-13: M5a part 3: `recholl serve` and the daily reminder. 169 MiB idle in Docker. Part 2 (#19) is merged.
2026-12-13: M5a part 2: owner-only bot, `/start`, `/settings`, uk/en texts, token masking. Part 1 (#18) is merged.
2026-12-13: M4b done (#17 merged). M5a started; plan approved.
2026-12-07: M4b in review: FSRS scheduling (days only) and `build_day`; `recholl today --date` previews any day.
2026-12-07: M4a done. M4a-1 (#12), M4a-2 (#13) and M4a-3 (#14) are merged; `/verify M4a` passed on #14. Notes repo setup rewritten step by step in `docs/dev.md`. The deploy key works: the first real `recholl sync` cloned the notes repo (56 notes, 224 cards, 0.16 s).
2026-12-06: M4a-3 in review: `recholl sync` imports `.recholl/questions/` with the `validate` rules and marks stale ones; all five M4a Accept items have evidence. M4a-2 (#13) is merged.
2026-12-06: M4a-2 in review: `recholl sync` pulls the notes repo with the read-only key and keeps card progress through renames, deletes, merges and splits. M4a-1 (#12) is merged. Questions come in M4a-3.
2026-12-06: M4a-1 in review: SQLite store for §3 (stdlib `sqlite3`, owner's choice), and AI spending now survives a restart. M4a is split in two PRs.
2026-12-06: M3 done. M3a (#9) and M3b (#10) are merged; 9 of 10 grades match the owner's, $0.006 for 60 gradings a month. Earlier the same day: M2 done. M2a (#4) and M2b (#6, #7) are merged; the owner accepted the delegated 30-question check (30/30 ok from 24 notes).

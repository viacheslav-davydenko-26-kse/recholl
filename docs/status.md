# Status

> **Rule:** update this file in the same PR as the work, including small fixes outside milestones. A milestone's last PR already says "done": it becomes true on merge. A new session starts here.

| Milestone | State | In plain words | Report |
|---|---|---|---|
| M0 | done | Empty app with checks, CI and Docker | [m0](milestones/m0.md) |
| M1 | done | Turn notes into readable cards | [m1](milestones/m1.md) |
| M2a | done | Question format the server can trust, and `recholl validate` | [m2a](milestones/m2a.md) |
| M2b | done | Your agent writes the questions (skill, `recholl init`, your 30-question check) | [m2b](milestones/m2b.md) |
| M3 | done | AI grades open answers and never overspends: 9 of 10 grades match yours, about $0.006 a month | [m3](milestones/m3.md) |
| M4a | done | Server pulls the notes repo and keeps progress through renames | [m4a](milestones/m4a.md) |
| M4b | done | Picks each day's cards and quiz | [m4b](milestones/m4b.md) |
| M5a | done | The daily reminder arrives in Telegram | [m5a](milestones/m5a.md) |
| M5b | done | The whole quiz in Telegram | [m5b](milestones/m5b.md) |
| M6 | done | The same day in the browser | [m6](milestones/m6.md) |
| M7 | done | Finds errors in your notes (opt-in) | [m7](milestones/m7.md) |
| M8a | done | The server can generate questions itself | [m8a](milestones/m8a.md) |
| M8b | done | Reminds you to generate; grades open answers later | [m8b](milestones/m8b.md) |
| M9 | done | Export and restore, install in 15 min | [m9](milestones/m9.md) |

States: not started · in progress · in review (PR open) · done · blocked.

## Next step
None in the MVP: M9 is the last milestone. Later ideas are in `docs/design.md` → "Later (not MVP)".

Until the M9c PR is merged, it waits for the owner's second timed install and an export after 7 mornings on the Raspberry Pi (`docs/milestones/m9.md`, section 9).

## Open items for the owner
- Install from the README once more, with a stopwatch (goal: 15 minutes; the first try took 15 min 31 s).
- After 7 mornings of reminders send an `/export` from the Raspberry Pi's bot, for `scripts/reminder_log.py`.
- Optional: try the `cloudflared` profile with a domain (`docs/dev.md` → "The page on your own domain").
- Optional: connect your agent (`docs/dev.md` → "Your agent as the grader"). Needed once questions run out.

## Last updated
2026-12-23: M9c in review: `scripts/reminder_log.py`, memory measured at 201 MiB, the §8 table. The two notes without questions are in `.recholl-ignore`. M9b (#44) is merged.
2026-12-23: M9b in review: README quickstart, `cloudflared` profile, arm64 CI job. M9a (#43) is merged and the server runs on the owner's Raspberry Pi; the 7 days of reminders count from its first morning there.
2026-12-23: M9 started; plan approved (three PRs). M9a in review: `recholl export`, `recholl import` and `/export`.
2026-12-23: new workflow rules: the `/milestone` and `desk` skills, PR size counted without tests and docs, faster CI for docs-only PRs. No product code changed.
2026-12-22: small fix: a tap on the `/agent` token copies it. M8 is done (#40 merged).
2026-12-22: M8b-2 in review: `/agent`, `recholl agent login/pull/grade`, the agent grades open answers, takes over "not an error" decisions and writes more questions for used-up cards. M8b-1 (#39) is merged.
2026-12-22: M8b-1 in review: the bot says when questions run out or a note has none, once a day. M8a is done (#37 and #38 merged).
2026-12-22: M8a-2 in review: `GENERATION_MODE`, `GENERATION_TIMING`, server questions in the database (version 4), generation after the reminder, 10% of the budget kept for grading. M8a-1 (#37) is merged; the owner accepted its sample at 26 of 30 (the mark is 27).
2026-12-22: M8 started; plan approved (four PRs). M8a-1 in review: the question generator and `scripts/eval_generation.py`, not connected to the server yet. M7 is done (#36 merged).
2026-12-22: M7d in review: `/issues` with "not an error" and "fixed", the message about new issues, the server's own check after the daily reminder. M7c (#35) is merged.
2026-12-22: M7c in review: `CHECK_NOTE_ERRORS`, the report import, how an issue is recognised on the next check, database version 3. M7a (#33) and M7b (#34) are merged.
2026-12-22: M7b in review: the skill checks notes for errors, `recholl issues`, report rules in `validate`. The skill finds 7 or 8 of the 8 known errors with 1 or 2 false positives (3 runs of the final text).
2026-12-22: M7 started; plan approved (four PRs). M7a in review: report format, `recholl check` and the eval script. The server checker finds 7 or 8 of the 8 known errors with 1 or 2 false positives (5 scored runs of the final setup).
2026-12-19: M6 done (#31 merged). The owner opened the page on the phone through Tailscale Serve (tailnet only) and accepted it.
2026-12-19: M6 in review: `/web` link with a 30-day hashed token and `/web revoke`, the Today and History pages in plain JS, uk/en. Plan approved; built as part 0 then two parallel parts.
2026-12-17: M5b done. #29 brought parts 2 to 5 to `main`; the owner ran the whole day on the phone in Docker and accepted it.
2026-12-17: #24 to #28 were merged into each other's branches, so only part 1 (#23) reached `main`. One more PR brings the rest.
2026-12-17: M5b review findings fixed (the PR after #27): lost messages, text typed for a changed question, corrected texts.
2026-12-17: M5b in review: part 5 adds `/stats`, least-recently-answered ordering and the report. Part 4 is #26.
2026-12-17: M5b part 4: open answers are graded by the AI after submit, without blocking the bot. Part 3 is #25.
2026-12-17: M5b part 3: the whole quiz in the chat, also on a day without cards. Open answers show the reference answer; AI grading is part 4. Part 2 is #24.
2026-12-17: M5b part 2: quiz questions and results as Telegram messages, not wired to the bot yet. Part 1 is #23.
2026-12-17: M5b started; plan approved. Part 1: `quiz.py`, the quiz logic shared by the bot and the web (no AI yet).
2026-12-15: Owner replaced the notes deploy key and made its Docker copy; both open items closed.
2026-12-15: M5a done (#18, #19, #20 merged). `/verify M5a`: all five Accept items met; idle memory 200.2 MiB in Docker (target 200, limit 512).
2026-12-13: M5a part 3: `recholl serve` and the daily reminder. 169 MiB idle in Docker. Part 2 (#19) is merged.
2026-12-13: M5a part 2: owner-only bot, `/start`, `/settings`, uk/en texts, token masking. Part 1 (#18) is merged.
2026-12-13: M4b done (#17 merged). M5a started; plan approved.
2026-12-07: M4b in review: FSRS scheduling (days only) and `build_day`; `recholl today --date` previews any day.
2026-12-07: M4a done. M4a-1 (#12), M4a-2 (#13) and M4a-3 (#14) are merged; `/verify M4a` passed on #14. Notes repo setup rewritten step by step in `docs/dev.md`. The deploy key works: the first real `recholl sync` cloned the notes repo (56 notes, 224 cards, 0.16 s).
2026-12-06: M4a-3 in review: `recholl sync` imports `.recholl/questions/` with the `validate` rules and marks stale ones; all five M4a Accept items have evidence. M4a-2 (#13) is merged.
2026-12-06: M4a-2 in review: `recholl sync` pulls the notes repo with the read-only key and keeps card progress through renames, deletes, merges and splits. M4a-1 (#12) is merged. Questions come in M4a-3.
2026-12-06: M4a-1 in review: SQLite store for §3 (stdlib `sqlite3`, owner's choice), and AI spending now survives a restart. M4a is split in two PRs.
2026-12-06: M3 done. M3a (#9) and M3b (#10) are merged; 9 of 10 grades match the owner's, $0.006 for 60 gradings a month. Earlier the same day: M2 done. M2a (#4) and M2b (#6, #7) are merged; the owner accepted the delegated 30-question check (30/30 ok from 24 notes).

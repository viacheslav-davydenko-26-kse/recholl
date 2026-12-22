# Recholl

Recholl is a self-hosted, single-user, MIT-licensed tool that turns your Markdown (Obsidian) notes into a daily routine: read 1–3 cards, then take a ~10-question quiz. Scheduling uses FSRS. It works through a Telegram bot and a "Today" web page. Notes come from a git repo, pulled with a read-only key. Questions come from the owner's local agent (skill → `.recholl/`) or from the server through a cheap AI model. Python 3.12, FastAPI, aiogram, SQLite, one Docker image.

## Commands
- setup: `uv sync` (installs Python 3.12 and all dependencies into `.venv`)
- checks (lint + tests): `scripts/check.sh`
- run: `uv run --env-file .env recholl serve` (API, bot and daily reminder; then `curl localhost:8000/health`)
- docker: `docker compose up -d --build` (stop with `docker compose down`)

## Hard rules
- **Money:** AI spending has a hard limit, $2/month by default. Once it is reached, paid calls stop and the owner is notified, never silently.
- **Privacy:** notes and answers go only to the chosen AI provider. No telemetry or analytics.
- **Secrets:** Telegram token, AI key and deploy key live only in env. Never in git, logs or test output.
- **Read-only notes:** the server's git key is read-only. Nothing (server or skill) edits note files; errors go only to the report. Only the git wrapper may call git.
- **Access:** the bot answers only `OWNER_CHAT_ID`; the web page needs a bot-issued token.
- **Never commit:** `.env`, `.local/` (private plan), keys, `data/`, exports.
- **Limits:** ≤ 512 MB RAM. No paid service is required apart from an AI key.

## Workflow
- **Milestones:** `/milestone M<n>` plans, builds and hands over, one PR at a time, and continues a half-done milestone. If asked for a milestone prompt, answer with that command.
- **Small fixes** use the same order: read `docs/status.md` → branch from an up-to-date `main` → plan → approval → build → draft PR → `reviewer` agent → fixes → PR ready.
- **Approval, in any permission mode:** change nothing except the plan and `desk.md` until the owner approves the plan and has answered every open question.
- **PR size:** about 400 changed lines of code, without tests, docs and lock files. Above 600, stop and ask.
- `docs/status.md` changes in the same PR as the work. A milestone's last PR already says "done"; there is no separate PR for that.
- CI must be green **on the PR**. The owner merges.

## The owner's desk
The owner reads `desk.md`, not long chat replies. Everything the owner has to decide, do or know goes there through the `desk` skill, in Ukrainian. The chat reply is then at most 3 lines.

Cheap to undo: decide, then log it in `docs/decisions.md`. Expensive to undo (data model, scope, money, accounts, dependencies, targets): ask the owner on the desk first.

## Never
Never change `docs/design.md`, add a dependency or move a target or threshold without asking.

## Lessons
When something breaks, commit the fix or rule the same day: here, in `docs/dev.md`, or as a test helper or script. If advice would be repeated in a second prompt, it belongs in the repo.

## Sessions
Don't stop or rebuild shared services (Docker, DB) without checking whether another session uses them. Parallel sessions use separate worktrees, compose project names and ports.

## Read on demand
- `docs/design.md`: scope, data model, stack, §7 milestones with Accept items (§M0 … §M9), §8 Done means
- `docs/decisions.md`: why things are the way they are
- `docs/dev.md`: setup and gotchas
- `tests/fixtures/`: real sample notes, notes with known errors, and the question quality bar

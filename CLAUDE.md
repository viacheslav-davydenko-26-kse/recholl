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
1. Read `docs/status.md`.
2. Branch from an up-to-date `main`.
3. Plan first.
4. Build.
5. `/verify M<n>`.
6. Run the `reviewer` agent.
7. Open a PR listing each Accept item with its evidence (`.github/pull_request_template.md`).
8. The owner merges.

Update `docs/status.md` and the milestone report (`docs/milestones/TEMPLATE.md`) in the same PR. CI must be green **on the PR**.

## Decisions
Ask in this format:
- **Context:** two plain lines.
- **Options:** what each changes (cost, time, what becomes hard later).
- **Recommendation** and why.
- **Reversibility.**

Cheap to undo: decide, then log it in `docs/decisions.md`. Expensive to undo (data model, scope, money, accounts, dependencies, targets): ask the owner first.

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

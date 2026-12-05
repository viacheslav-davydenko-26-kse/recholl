# Decisions

Each entry gives the decision, the options considered, why, and who decided. Newest at the bottom. Decisions that are cheap to undo are logged here after the fact; decisions that are expensive to undo are asked first (see `CLAUDE.md`).

## 2026-12-05: Decided in the plan (owner)
1. **Progress lives in SQLite on the server**, with export through the CLI and `/export`.
   - Options: SQLite / files in the notes repo.
   - Why: the server's git key is read-only.
2. **Quizzes include new cards**, not only due ones, because the notes may change daily.
3. **Generation default: the owner's local agent** (skill). `server_api` is optional.
4. **`generation_timing`** (`batch_on_pull` / `daily`) applies to `server_api` only.
5. **Missed days are carried over, not piled up:** the usual volume, overdue first.
6. **One "Today" web page**, plus history and statistics.
7. **MIT license.**
8. **No deadline.**
9. **Telegram Mini App comes after the MVP.**
10. **Open-answer grading:** immediate if an AI key is set; otherwise the reference answer now and the grade after the next agent run.
11. **`server_api` content is stored in SQLite**; export writes it in `.recholl/` format.
12. **`local_agent` mode reminders:** the bot asks for generation when supply is < 3 days or a note has no questions.
13. **Interface in uk and en**; ≤ 512 MB RAM; `check_note_errors` off by default.
14. **Note-issue statuses** ("not an error", etc.) are stored in SQLite.

## 2026-12-05: Stack (owner, plan §11)
- **Choice:** Python 3.12 + uv, FastAPI, aiogram 3, SQLite, APScheduler, `fsrs`, an own AI adapter (Anthropic and OpenAI-compatible), git CLI, Docker and compose, pytest and ruff. The frontend is HTML with no build step.
- **Why:** one language for everything, small memory use, zero-admin storage.
- **Open items:** the ORM (M4a), the Markdown parser (M1), HTMX vs plain JS (M6) and the default model (M3) are decided in those milestones.

## 2026-12-05: Commit the sample notes as test fixtures (owner)
- **Options:**
  - commit the real notes as fixtures
  - synthetic fixtures only
  - real notes that CI skips
- **Decided:** commit copies of `.local/assets/` to `tests/fixtures/`.
- **Why:** CI can run the real cases (card splitting, ignore rules, the known-errors check). The notes are course material with no personal data.

## 2026-12-05: Defaults chosen at bootstrap (Claude, cheap to change)
- **Single process:** uvicorn, aiogram polling and APScheduler share one asyncio loop.
  - Options: separate containers.
  - Why: the 512 MB limit and a single image.
- **Telegram long polling, not a webhook.**
  - Why: it needs no public IP; only the web page needs a tunnel or public IP.
- **Config split:** secrets and deploy-time settings live in env/`.env`; settings the owner changes in the bot live in SQLite.
- **Card size:** reading speed is assumed to be 200 words/min, so ≤ 400 words a card and ≤ 400 words a day; the target is 80–250.
- **Card ID:** the note identity (followed through git renames) plus the heading path. A text edit keeps the ID and progress and marks the card's questions stale. The final rule is set in M1.
- **Grading agreement:** the same bucket 0 / 0.5 / 1 after rounding.
- **Error-check false positive:** a finding on a line that is unchanged between `notes-with-errors/` and the fixed notes.
- **Skill location:** the skill source is in `skill/recholl/`; `recholl init` installs it into the notes repo.
- **The 7-day reminder soak is measured in M9** on a deployed server; M5a uses a frozen-clock test.

## 2026-12-05: M0 defaults (Claude, cheap to change)
- **`src/` layout**, package `recholl`, built with hatchling. Why: tests run against the installed package, not the working tree by accident.
- **Version from package metadata** (`importlib.metadata`); `pyproject.toml` is the only place it is written.
- **Plain `uvicorn`, without `[standard]` extras.** Why: smaller image and memory; uvloop/httptools aren't needed for one user.
- **Container runs `uvicorn recholl.api.app:app`** for now. M5a replaces it with the single entrypoint (API + bot + scheduler).
- **Images:** build with `ghcr.io/astral-sh/uv:python3.12-bookworm-slim`, run on `python:3.12-slim-bookworm` as uid 10001. Measured: 210 MB image, 35 MiB idle.
- **compose binds `127.0.0.1` only** and sets `mem_limit: 512m`. Why: nothing should be public until the web page has token auth (M6); the limit makes the 512 MB target visible early.
- **CI** runs on `pull_request` only: job `check` (`scripts/check.sh`) and job `docker-build`. The owner protects `main` with the `check` job.
- **ruff checks Python files only and excludes `tests/fixtures/`.** Why: ruff formats code blocks inside Markdown and would rewrite `docs/design.md` and the owner's notes.
- **Dependencies (owner approved the M0 plan):** runtime `fastapi`, `uvicorn`; dev `pytest`, `ruff`, `httpx2` (needed by FastAPI's `TestClient`; the owner chose it over `httpx`, which Starlette deprecates for the test client); build backend `hatchling`.

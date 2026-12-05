# Development notes

Setup steps and gotchas. Add a lesson here the same day something breaks.

## Setup
- Tools: `uv` (it installs Python 3.12), `docker` with the compose plugin, `git`, `gh` (authenticated with `gh auth login`).
- `uv sync`, then `cp .env.example .env` and fill in the keys.
- Commands: see `CLAUDE.md` → Commands.
- Port in use (another session or the container)? Dev server: add `--port 8001`; compose: set `RECHOLL_PORT` in `.env` and use `docker compose -p <name>`.
- `scripts/preflight.sh` runs at the start of every Claude session and reports the repo state; run it by hand at any time.

## Test data
- `tests/fixtures/notes/`: the owner's real sample notes (fixed).
- `tests/fixtures/notes-with-errors/`: the same notes with known errors. The answer key is in `docs/design.md` §M7. Never "fix" these files.
- `tests/fixtures/questions.md`: the quality bar for generated questions.

## Gotchas
- **ruff formats Python code blocks inside Markdown.** `pyproject.toml` limits ruff to Python files (`include`) and also excludes `tests/fixtures/`. Never remove either, or `ruff format .` would rewrite `docs/design.md` and the owner's notes.
- `fastapi.testclient` warns that `httpx` is deprecated in favour of `httpx2`. Harmless for now; see `docs/milestones/m0.md` §6.

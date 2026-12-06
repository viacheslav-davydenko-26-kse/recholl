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

## Running with the AI key
- The app doesn't read `.env` itself (compose passes it in). For the CLI use `uv run --env-file .env recholl grade --question tests/fixtures/grading/cases.json --id list-slice --answer "…"`.
- `scripts/grade_eval.py` (M3 measurement) is run the same way and spends cents.
- Spending is kept in `$DATA_DIR/recholl.sqlite3` (default `./data/`), so the monthly limit holds across runs. To look: `sqlite3 data/recholl.sqlite3 'select * from ai_usage'`.

## Gotchas
- **Tests must not write `./data/`.** `tests/conftest.py` points `DATA_DIR` at a temp folder for every test (autouse). A CLI test once created `data/recholl.sqlite3` in the checkout before that fixture existed.
- **`main` is protected** (ruleset `protect main`): no direct pushes, force-pushes or deletion; merge only through a PR whose `check` and `docker-build` CI jobs pass. If a CI job is renamed, update the ruleset in the same PR, or every PR waits for a check that no longer exists.
- **ruff formats Python code blocks inside Markdown.** `pyproject.toml` limits ruff to Python files (`include`) and also excludes `tests/fixtures/`. Never remove either, or `ruff format .` would rewrite `docs/design.md` and the owner's notes.
- **File names are compared in Unicode NFC.** macOS stores names decomposed (NFD), so `й.md` can be two different byte strings. `notes/ignore.py` and card IDs normalise paths to NFC; do the same anywhere a note path is compared or hashed.

# Development notes

Setup steps and gotchas. Add a lesson here the same day something breaks.

## Setup
- Tools: `uv` (it installs Python 3.12), `docker` with the compose plugin, `git`, `gh` (authenticated with `gh auth login`).
- `cp .env.example .env` and fill in the keys (`.env.example` arrives in M0).
- Commands: see `CLAUDE.md` → Commands (filled in by M0).
- `scripts/preflight.sh` runs at the start of every Claude session and reports the repo state; run it by hand at any time.

## Test data
- `tests/fixtures/notes/`: the owner's real sample notes (fixed).
- `tests/fixtures/notes-with-errors/`: the same notes with known errors. The answer key is in `docs/design.md` §M7. Never "fix" these files.
- `tests/fixtures/questions.md`: the quality bar for generated questions.

## Gotchas
- (none yet)

# Recholl

Recholl turns your Markdown (Obsidian) notes into a short daily routine: read 1–3 cards, then take a ~10-question quiz. Spaced repetition (FSRS) decides what comes back and when. It is self-hosted, single-user, and reaches you through a Telegram bot and a "Today" web page.

**Status:** early development. Only the scaffolding exists so far (a `/health` endpoint). See `docs/status.md`.

## Quick start (development)
```sh
uv sync                        # install Python 3.12 and dependencies
scripts/check.sh               # lint, format check, tests
docker compose up -d --build   # run the container
curl localhost:8000/health     # {"status":"ok"}
```

More: `docs/design.md` (what and why), `docs/dev.md` (setup and gotchas).

## License
MIT, see `LICENSE`.

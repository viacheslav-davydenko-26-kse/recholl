#!/usr/bin/env bash
# Lint, format check and tests. Stops at the first failure. Used locally and in CI.
set -euo pipefail
cd "$(dirname "$0")/.."

echo "== ruff check =="
uv run --locked ruff check .
echo "== ruff format --check =="
uv run --locked ruff format --check .
echo "== only sync/git.py runs subprocesses (git) =="
# Read-only notes: every git call goes through the wrapper's allowlist.
# `subprocess` also matches asyncio.create_subprocess_*; posix_spawn and pty.spawn too.
if grep -rnE 'subprocess|\bos\.(system|popen|exec[a-z]*|spawn[a-z]*|posix_spawn[a-z]*)\b|\bpty\.spawn' \
    src --include='*.py' \
    | grep -v '^src/recholl/sync/git.py:'; then
    echo "error: process calls outside src/recholl/sync/git.py (listed above)" >&2
    exit 1
fi
echo "== pytest =="
uv run --locked pytest

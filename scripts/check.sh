#!/usr/bin/env bash
# Lint, format check and tests. Stops at the first failure. Used locally and in CI.
set -euo pipefail
cd "$(dirname "$0")/.."

echo "== ruff check =="
uv run --locked ruff check .
echo "== ruff format --check =="
uv run --locked ruff format --check .
echo "== pytest =="
uv run --locked pytest

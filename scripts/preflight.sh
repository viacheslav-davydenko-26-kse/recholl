#!/usr/bin/env bash
# Session preflight: reports repo and environment state. Never fails the session.
set +e
cd "$(dirname "$0")/.." 2>/dev/null || exit 0

echo "== Recholl preflight =="

branch=$(git symbolic-ref --short HEAD 2>/dev/null || git rev-parse --short HEAD 2>/dev/null)
echo "branch: ${branch:-unknown}"

if git remote get-url origin >/dev/null 2>&1; then
  timeout 5 git fetch --quiet origin 2>/dev/null || echo "origin: fetch failed or timed out (offline?)"
  if git rev-parse --verify --quiet origin/main >/dev/null; then
    behind=$(git rev-list --count main..origin/main 2>/dev/null)
    ahead=$(git rev-list --count origin/main..main 2>/dev/null)
    echo "main vs origin/main: behind ${behind:-?}, ahead ${ahead:-?}"
    [ "${behind:-0}" != "0" ] && echo "  WARNING: main is behind origin; run: git checkout main && git pull"
  else
    echo "origin/main: not found (not pushed yet?)"
  fi
else
  echo "origin: no remote"
fi

changes=$(git status --porcelain 2>/dev/null)
if [ -n "$changes" ]; then
  echo "uncommitted changes: $(printf '%s\n' "$changes" | wc -l)"
  printf '%s\n' "$changes" | head -10 | sed 's/^/  /'
else
  echo "uncommitted changes: none"
fi

if command -v gh >/dev/null 2>&1; then
  if gh auth status >/dev/null 2>&1; then echo "gh: authenticated"; else echo "gh: NOT authenticated (run: gh auth login)"; fi
else
  echo "gh: not installed"
fi

echo "tools:"
for t in uv python3 git docker; do
  if command -v "$t" >/dev/null 2>&1; then
    echo "  $t: $("$t" --version 2>&1 | head -1)"
  else
    echo "  $t: missing"
  fi
done
if command -v uv >/dev/null 2>&1 && [ -f pyproject.toml ]; then
  echo "  project python: $(uv run --quiet python --version 2>/dev/null || echo 'not set up (uv sync)')"
fi

if command -v docker >/dev/null 2>&1 && { [ -f compose.yaml ] || [ -f docker-compose.yml ]; }; then
  echo "services (docker compose ps):"
  timeout 10 docker compose ps --format '  {{.Name}}: {{.State}} {{.Ports}}' 2>/dev/null || echo "  (docker not reachable)"
else
  echo "services: no compose file yet"
fi

if [ -f .env.example ]; then
  missing=""
  for key in $(grep -E '^[A-Za-z_][A-Za-z0-9_]*=' .env.example | cut -d= -f1); do
    grep -qE "^${key}=." .env 2>/dev/null || missing="$missing $key"
  done
  if [ -n "$missing" ]; then echo ".env missing or empty keys:$missing"; else echo ".env: all keys from .env.example set"; fi
else
  echo ".env.example: not created yet"
fi

echo "next: read docs/status.md"
exit 0

#!/usr/bin/env bash
# M7 Accept 1, skill half: a fresh Claude Code session checks the two notes with known errors,
# then the scorer runs. Uses your Claude Code plan (not the API key), about 90 s.
#   scripts/skill_check_run.sh [model]
# The session sees only a new repo in a temp folder: the notes, the installed skill without
# question-examples.md (its examples come from the fixed notes) and an installed `recholl`.
# After it, read the log for file paths outside that repo.
set -euo pipefail
project="$(cd "$(dirname "$0")/.." && pwd)"
model="${1:-claude-opus-5-6}"
work="$(mktemp -d)"
export UV_TOOL_DIR="$work/tools" UV_TOOL_BIN_DIR="$work/bin" PATH="$work/bin:$PATH"
uv tool install -q --python 3.12 --reinstall "$project"
git init -q --bare -b main "$work/remote.git"
git clone -q "$work/remote.git" "$work/notes" 2>/dev/null
cd "$work/notes"
cp "$project"/tests/fixtures/notes-with-errors/*.md .
recholl init . >/dev/null 2>&1
rm .claude/skills/recholl/question-examples.md .recholl/skill/question-examples.md
find "$work/tools" -name question-examples.md -delete
git add -A
git commit -q -m "notes"
git push -q origin HEAD
echo "log: $work/log.jsonl"
timeout 540 claude -p "check my notes with recholl" --model "$model" \
    --setting-sources project --strict-mcp-config --no-session-persistence \
    --tools "Bash,Read,Write,Edit,Glob,Grep,Skill" \
    --allowedTools "Bash(git:*)" "Bash(recholl:*)" Read Write Edit Glob Grep Skill \
    --output-format stream-json --verbose </dev/null >"$work/log.jsonl"
echo "absolute paths outside the repo named in the log (expect none):"
grep '"type":"tool_use"' "$work/log.jsonl" | grep -oE '/(home|tmp|etc|usr|var|root)/[^" \\]*' \
    | grep -vF "$work/notes" | sort -u || true
echo "files in the last commit:"
git show --name-only --format= HEAD
cd "$project"
uv run python scripts/eval_note_errors.py --report "$work/notes/.recholl/reports/note-issues.json"

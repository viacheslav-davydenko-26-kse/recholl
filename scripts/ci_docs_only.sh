#!/usr/bin/env bash
# CI helper: prints docs_only=true when a PR changes only docs and Claude Code files.
# Compares a PR's merge commit with its base, so the checkout needs fetch-depth: 2.
# README.md, skill/ and scripts/ are not on the list: the image, tests or CI use them.
set -euo pipefail

changed=$(git diff --name-only HEAD^1 HEAD)
if [ -n "$changed" ] && ! grep -qvE '^(docs/|\.claude/|CLAUDE\.md$|\.github/pull_request_template\.md$)' <<<"$changed"; then
    echo "docs_only=true"
else
    echo "docs_only=false"
fi

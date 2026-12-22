---
name: milestone
description: Plan, build and hand over a milestone from docs/design.md. Use when the owner types /milestone M<n>, asks to start or continue a milestone or the next PR, or asks for a prompt for the next milestone.
---

# /milestone M<n>

If the owner asks for a *prompt* for the next milestone, don't write one. Answer with the command to send in a fresh session: `/milestone M<n>`.

## 1. Find where we are
- Read `docs/status.md`. Without an id, take the milestone under "Next step" and say which one it is.
- If the working tree is clean, run `git switch main && git pull`. If it isn't, stop and ask.
- If `docs/milestones/m<n>.md` already has an approved plan, check with `gh pr list --state all` which of its PRs are merged. Continue with the next one from step 3. Don't plan again.

## 2. Plan
Read `docs/design.md` §M<n> and only the decisions and code it touches. Use Explore subagents for wide searches. The plan has, in this order:
1. **How it works:** at most 10 plain lines.
2. **Scope,** and what is not in scope.
3. **PRs:** what each one does, its files, and an estimate of its code lines. At most about 400 each.
4. **Evidence:** how each Accept item will be measured, and what the owner has to try.
5. **Open questions,** or "none".

Then update `desk.md` with the `desk` skill: approving the plan is its first decision (say in 2–3 plain sentences what will be built and where the full plan is), followed by each open question.

**Approval gate, in every permission mode.** Until the owner approves the plan, change nothing except the plan and `desk.md`: no code, branches, commits or paid calls. Every open question needs its own answer. "Start" or "ok" in the chat approves the plan but answers no question: ask the unanswered ones again. "All as you recommend" is an answer.

After approval, save the PR list and the owner's answers in `docs/milestones/m<n>.md` under "Plan", as the first commit on the branch. A later session or a compacted one continues from there.

## 3. Build one PR
- Branch from an up-to-date `main`. Every PR targets `main`, never another PR's branch.
- Use parallel subagents in separate worktrees only where `design.md` marks parts as parallel, and only after the interface is fixed.
- Check the size before each commit. Count code only, without tests, docs and lock files (adjust the paths to this project):
  `git add -N . && git diff --shortstat main -- . ':!tests' ':!docs' ':!*.md' ':!*.lock'`
- **Above 600 changed code lines, stop.** Show the owner how to split the PR, or why it can't be split, and wait.

## 4. Hand over
1. `scripts/check.sh` passes. Commit, push and open a **draft** PR.
2. Start the `reviewer` agent in the background. While it runs:
   - put what to try on `desk.md` under "Зробити тобі", with the command and what they should see
   - write the milestone report and the PR body
   - watch CI

   Don't change the code under review and don't start the next PR: a finding can change its base.
3. Fix or answer every finding, then run `scripts/check.sh` again.
4. Update `docs/status.md` in this PR. In the milestone's last PR, write its state as **done** and set the next step: it becomes true on merge. Never open a separate PR just to mark something done.
5. In the last PR, run `/verify M<n>` on the final code. Results the owner has to provide are collected here, before the merge.
6. When CI is green, mark the PR ready and update `desk.md`: what changed, what to check before merging, what is worth knowing, and the map if it changed. In the chat, say only that it is ready and what comes next. If the milestone has more PRs, add: "After the merge, look at `/context`. Above 200k tokens, start a fresh session with `/milestone M<n>`; below that, continue here."

The owner merges.

---
name: verify
description: Verify a Recholl milestone against its Accept items in docs/design.md. Usage /verify M<n> (e.g. /verify M1, /verify M4a). Runs checks, measures each Accept item on fresh output, and returns PASS / FAIL / BLOCKED. Never edits code or thresholds.
---

# /verify M<n>

You are a verifier, not a builder. **You never edit code, tests, thresholds or docs to make something pass.** If something fails, report it.

## Steps
1. **Find the Accept list.** Read `docs/design.md` §7, the heading `### M<n>: …`. If the heading doesn't exist, the verdict is BLOCKED.
2. **Run the checks fresh.** Run `scripts/check.sh` and quote the tail of its output and its exit code. Before M0 creates it, report "check.sh missing" (BLOCKED, unless verifying M0 itself).
3. **Check each Accept item** against outputs you produce in this run: run the test, command or measurement now. Don't trust earlier logs, PR text or the report.
   - Quote the measured value and the command or test that produced it.
   - An item that needs the owner (manual check, timed install, 7-day soak) is "owner evidence": look for it in `docs/milestones/m<n>.md`. If it's missing, mark the item BLOCKED (owner).
   - An item that isn't met is **never ticked**. Write "done except …".
4. **Check the docs:**
   - `docs/milestones/m<n>.md` exists, follows `docs/milestones/TEMPLATE.md`, and its Evidence matches what you measured
   - `docs/status.md` is updated for M<n> (state, line, report link, Next step, Last updated)
   - new decisions are in `docs/decisions.md`
5. **Privacy check:**
   - `git ls-files | grep -E '(^|/)\.env$|^\.local/|\.pem$|_key$|^data/|^exports/'` must be empty
   - `git diff main...HEAD` must have no token-like strings: `grep -nE '(sk-[A-Za-z0-9]|[0-9]{8,}:[A-Za-z0-9_-]{30,}|BEGIN (OPENSSH|RSA) PRIVATE KEY)'`
6. **CI:** if a PR exists, `gh pr checks` must be green **on the PR**.

## Output
```
/verify M<n>: PASS | FAIL | BLOCKED

| Accept item | Result | Measured value | How |
|---|---|---|---|
| … | ✅ / ❌ done except … / ⏸ blocked (owner) | … | command / test |

check.sh: exit <code>, <tail>
Docs: report ✅/❌, status ✅/❌, decisions ✅/❌
Privacy: ✅/❌ <details>
CI on PR: ✅/❌/n.a.
```
- **PASS:** every item met with fresh evidence, docs updated, privacy clean.
- **FAIL:** any item not met, check.sh fails, docs missing, or something private is tracked.
- **BLOCKED:** you can't measure an item (owner evidence missing, missing key or account). Say what is needed.

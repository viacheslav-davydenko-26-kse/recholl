## Milestone
M<n>: <title>. Report: `docs/milestones/m<n>.md`

## Accept items → evidence
| Accept item | Evidence (measured value, test name, CI link) |
|---|---|
| | |

Not-met items say "done except …".

## How to try it
```
<commands>
```

## Risky files touched
<Data model, git wrapper, budget guard, auth, secrets handling, CI. Or "none".>

## Reviewer findings
| Finding | Handled (fixed in … / answered: …) |
|---|---|
| | |

## Checklist
- [ ] `scripts/check.sh` passes; CI green **on this PR**
- [ ] `/verify M<n>` verdict: PASS (only the milestone's last PR; earlier ones list the Accept items still open)
- [ ] `docs/status.md` and the milestone report updated
- [ ] Decisions logged in `docs/decisions.md`
- [ ] Nothing private tracked (`.env`, `.local/`, keys)

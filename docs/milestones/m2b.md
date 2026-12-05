# M2: Local-agent generation and `.recholl/` format v1 (spike)

> Written for the owner. Plain words first; evidence at the end.
> This report covers M2b (the skill and `recholl init`). M2a (format, `recholl validate`,
> `recholl cards --write`) adds its part when the two branches are merged.

## 1. What you can do now
```
uv tool install --reinstall /path/to/recholl
recholl init /path/to/notes-repo
```
What you should see: one line per file, e.g. `created: .claude/skills/recholl/SKILL.md`.
A second run prints `up-to-date:` for every file. Then, inside the notes repo, ask Claude Code
to "generate with recholl" (see "Owner check" below).

## 2. How it works
- `recholl init <notes-repo>` copies the skill (`SKILL.md` and the JSON Schemas) to
  `.claude/skills/recholl/` (where Claude Code finds it) and to `.recholl/skill/` (a copy kept
  with the data). It writes `.recholl/version` (`1`) and, only if missing, a `.recholl-ignore`
  that holds comments only. It touches nothing else and never runs git.
- A skill file you edited is kept and reported as `changed-kept` (exit 1); `--force` replaces
  it. Your `.recholl-ignore` is never changed, even with `--force`.
- The skill tells your agent to: pull, run `recholl cards . --write` (card snapshots) and
  `recholl validate . --json` (which cards need questions), read the card texts from
  `recholl cards . --json`, keep fresh questions unchanged, write 2 choice + 1 open questions
  per card (3 + 1 for cards of 120 words or more) by the quality bar in
  `tests/fixtures/questions.md`, run `recholl validate .` until it passes, commit only
  `.recholl/` and check that with `recholl validate . --commit HEAD`.
- The installed tool finds the skill inside the wheel (`recholl/_skill`); a source checkout
  uses `skill/recholl/` directly.

## 3. Changed files
| File | Why |
|---|---|
| `skill/recholl/SKILL.md` | the agent's instructions, with one choice and one open example |
| `src/recholl/init.py` | `init_repo`: what to copy, keep or replace; symlink refusal |
| `src/recholl/cli.py` | `recholl init <repo> [--force]` |
| `pyproject.toml` | ship `skill/recholl` inside the wheel as `recholl/_skill` (no new dependency) |
| `tests/test_init.py` | init behaviour, the SKILL.md examples, the wheel contents |
| `docs/decisions.md`, this file | decisions below, report and review sheet |

## 4. Decisions made without you
Each one is also in `docs/decisions.md` ("M2b skill and init").
- An existing `.recholl-ignore` is reported as `up-to-date`, whatever it holds: it is yours, so
  `init` has nothing to update and should not fail (exit 1) because of it. Cheap to undo: one
  line in `init.py`.
- Symlinks: before writing anything, `init` checks every target path and the folders on its way;
  if any is a symlink it stops with an error and writes nothing. The notes folder itself may be
  a symlink. Cheap to undo: one function.
- The examples in `SKILL.md` use real card IDs and hashes from `tests/fixtures/notes`, and a test
  checks they are valid questions, so the example can't drift from the format.

## 5. Evidence
| Accept item (from `docs/design.md` §M2) | Measured value | How measured |
|---|---|---|
| `recholl init` installs the skill and the default `.recholl-ignore`, touching nothing else | exactly 8 new files; every existing file byte-identical; second run all `up-to-date`; edited file kept (exit 1) unless `--force`; existing `.recholl-ignore` never changed | `tests/test_init.py` |
| `recholl validate` passes on agent output for `tests/fixtures/notes` | to be filled after merge with M2a | run the skill on a copy of `tests/fixtures/notes`, then `recholl validate .` |
| The agent's commit changes only `.recholl/` | to be filled after merge with M2a | `recholl validate . --commit HEAD` |
| The owner checks 30 questions from ≥ 20 real notes: ≥ 27 correct | BLOCKED (owner) | review sheet below |

Not-met items are written as "done except …", never ticked.

## Owner check
Run these once M2a and M2b are both merged:
```
uv tool install --reinstall /path/to/recholl      # puts `recholl` on PATH
recholl init /path/to/notes-repo
cd /path/to/notes-repo
claude "generate with recholl for these notes: <≥ 20 note paths>"
recholl validate .
recholl validate . --commit HEAD
```
Both `recholl validate` commands should exit 0 and print no problems.

**How to pick the 30 questions.** Open the files in `.recholl/questions/`. Take at most two
questions from any one note, so the 30 come from at least 20 notes. Take about 20 choice and
10 open questions, and include both Ukrainian and English notes. Pick without reading the
answers first, e.g. the first question of each file, then the last one of ten more.

**Verdicts.** `ok`: correct, the answer follows from the note, the language matches.
`wrong`: the marked answer or the rubric is wrong, or more than one option is right.
`off-note`: it relies on facts that are not in the note.

| # | note › heading | question | verdict (ok / wrong / off-note) | comment |
|---|---|---|---|---|
| 1 | | | | |
| 2 | | | | |
| 3 | | | | |
| 4 | | | | |
| 5 | | | | |
| 6 | | | | |
| 7 | | | | |
| 8 | | | | |
| 9 | | | | |
| 10 | | | | |
| 11 | | | | |
| 12 | | | | |
| 13 | | | | |
| 14 | | | | |
| 15 | | | | |
| 16 | | | | |
| 17 | | | | |
| 18 | | | | |
| 19 | | | | |
| 20 | | | | |
| 21 | | | | |
| 22 | | | | |
| 23 | | | | |
| 24 | | | | |
| 25 | | | | |
| 26 | | | | |
| 27 | | | | |
| 28 | | | | |
| 29 | | | | |
| 30 | | | | |

Notes covered: __ (need ≥ 20)

ok: __ / 30 (need ≥ 27)

## 6. Not done / known risks
- The skill was not yet run end to end: `recholl validate` and `recholl cards --write` come
  from M2a, built in parallel. The run on `tests/fixtures/notes` is filled in after the merge.
- The skill's quality depends on the model you run it with; the 30-question check is the
  measure.
- `docs/status.md` is updated when M2a and M2b are merged, to avoid two edits of the same lines.

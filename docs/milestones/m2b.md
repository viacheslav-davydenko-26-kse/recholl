# M2b: Agent skill, `recholl init` and your 30-question check

> Written for the owner. Plain words first; evidence at the end.
> M2a (format, `recholl validate`, `recholl cards --write`) is `docs/milestones/m2a.md`, PR #4.
> This PR is based on it.

## 1. What you can do now
```
uv tool install --reinstall /path/to/recholl
recholl init /path/to/notes-repo
```
What you should see: one line per file, e.g. `created: .claude/skills/recholl/SKILL.md`.
A second run prints `up-to-date:` for every file. Commit the new files (`init` prints the
command), then, inside the notes repo, ask Claude Code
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
| `Dockerfile` | copy `skill/` into the build stage, which the wheel now needs (risky file: reviewer finding) |
| `tests/test_init.py` | init behaviour, the SKILL.md examples, the wheel contents |
| `tests/data/m2/agent-output/`, `tests/test_agent_output.py` | the skill's real output on the fixtures, validated in a test |
| `src/recholl/format/validate.py`, `src/recholl/cli.py` | `validate --json` also gives each note's language (`languages`), so the agent never guesses it; clearer `cards` help |
| `docs/decisions.md`, this file | decisions below, report and review sheet |

## 4. Decisions made without you
Each one is also in `docs/decisions.md` ("M2b skill and init").
- An existing `.recholl-ignore` is reported as `up-to-date`, whatever it holds: it is yours, so
  `init` has nothing to update and should not fail (exit 1) because of it. Cheap to undo: one
  line in `init.py`.
- Symlinks: before writing anything, `init` checks every target path and the folders on its way;
  if any is a symlink it stops with an error and writes nothing. The notes folder itself may be
  a symlink. Cheap to undo: one function.
- The examples in `SKILL.md` use placeholder IDs and hashes (the first version used real ones,
  which an agent could paste in), and a test checks they are valid questions, so the example
  can't drift from the format.
- After the trial run below, `SKILL.md` now: takes each note's language from `validate --json`;
  cites the heading a fact is really under (a merged card's `heading` is only its first
  section); deletes questions of removed notes; says that todo cards alone don't fail
  `validate`, that stderr carries a summary line, and to use halves and quarters in rubrics.

## 5. Evidence
| Accept item (from `docs/design.md` §M2b) | Measured value | How measured |
|---|---|---|
| `recholl init` adds only the skill, `.recholl/version` and a missing `.recholl-ignore`; no note changes; a changed file is never overwritten without `--force` | exactly 8 new files; every existing file byte-identical; second run all `up-to-date`; edited file kept (exit 1) unless `--force`; existing `.recholl-ignore` never changed | `tests/test_init.py` |
| The skill's output for `tests/fixtures/notes` passes `recholl validate` | 41 questions (29 choice, 12 open) over all 12 cards: `problems=0 todo=0`, exit 0; `validate . --commit HEAD` exit 0 (the agent's commit touched only `.recholl/`) | a Claude Code agent (claude-sonnet-5-5) followed `SKILL.md` on a git copy of the fixtures; output in `tests/data/m2/agent-output/`; `test_agent_output_passes_validate`, `test_agent_output_follows_the_supply_rule` |
| The owner checks 30 questions from ≥ 20 real notes: ≥ 27 correct | BLOCKED (owner) | review sheet below |

The agent ran every "what does this print" question in Python and all answers matched. I also read all 41 questions against the notes; none was wrong. That is not your check, which uses your real notes.

Not-met items are written as "done except …", never ticked.

## Owner check
Run these once M2a and M2b are both merged:
```
uv tool install --reinstall /path/to/recholl      # puts `recholl` on PATH
recholl init /path/to/notes-repo
cd /path/to/notes-repo
git add .claude/skills/recholl .recholl .recholl-ignore && git commit -m "chore: install recholl skill"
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
- The trial run used Sonnet 5.5 on the 3 fixture notes. Your vault (206 cards) will give
  about 780 questions, which is a long agent run; you can name notes to do it in parts.
- The skill's quality depends on the model you run it with; the 30-question check is the
  measure.
- `validate` doesn't check JSON formatting (indent, key order): the format is the data, not the
  layout.

## 7. Reviewer findings
| Finding | Handled |
|---|---|
| Docker build broke: the wheel needs `skill/`, which the Dockerfile didn't copy | fixed: `COPY skill ./skill`; `docker build` passes locally and the packaged skill is found in the image; CI `docker-build` on the PR |
| Owner steps lacked a commit after `init`, so the skill's clean-state check would stop | fixed: `init` prints the commit command; added to §1 and "Owner check" |
| Skill step 9 could commit the owner's staged files | fixed: step 2 requires nothing staged, the commit uses `-- .recholl`, and a failed `--commit` check means stop and tell you |
| `init` could half-install when a folder sat where a file goes | fixed: checked before the first write (`test_wrong_kind_in_the_way_is_refused_before_any_write`) |
| The sheet is in `m2b.md`, but `docs/design.md` §M2b says `m2.md` | answered: your call; I didn't change `design.md` |
| Wheel test skipped when offline | fixed: builds online now, so CI runs it |
| Nit: `--force` writes into a hard-linked file | answered: accepted; very unlikely |

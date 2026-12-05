# M2a: `.recholl/` format v1 and the validator

> Written for the owner. Plain words first; evidence at the end. The skill, `recholl init` and your 30-question sheet are M2b (its own PR, based on this one).

## 1. What you can do now
```
uv sync
mkdir /tmp/try && cp -r tests/fixtures/notes/. /tmp/try/ && cp -r tests/data/m2/good/.recholl /tmp/try/
uv run recholl validate /tmp/try            # problems=0, exit 0
uv run recholl validate /tmp/try --json     # problems, todo (cards needing questions), counts
uv run recholl cards /tmp/try --write       # refresh .recholl/cards/ (writes only there)
uv run recholl validate /path/to/notes-repo --commit HEAD   # did the commit touch only .recholl/?
```
What you should see: `questions=20 cards=12 todo=0 problems=0` on stderr. A broken file gives a line like `.recholl/questions/…/x.json: line 2 col 1: bad JSON: …` and exit 1.

## 2. How it works
- `format/models.py` defines the format as pydantic models: a cards file and a questions file per note. The JSON Schemas in `skill/recholl/schemas/` are generated from it, and a test fails if they drift.
- `format/layout.py`: `a/b.md` ↔ `.recholl/{cards,questions}/a/b.json`.
- `format/validate.py` `validate_repo` recomputes the cards from the notes (M1 code), then checks:
  - the version
  - the cards snapshot
  - every questions file: schema; missing, ignored, merged or stale cards; language; duplicates
  - It also lists `todo`: the cards with no valid, fresh question.
- `format/lang.py`: a note is `uk` if at least half of its letters outside code are Cyrillic, otherwise `en`. A question's `language` must equal the note's. Its prompt is checked loosely: a `uk` prompt needs ≥ 20 % Cyrillic (Python names are often written without backticks), and an `en` prompt fails only at ≥ 70 % Cyrillic.
- `sync/git.py`: the only code that runs git. It runs only read commands from an allowlist. `--commit` lists a commit's paths with `--no-renames`, so a move shows both paths.
- `Card.sections` (your decision 0) lists the sections merged into a card. M1 IDs are unchanged.
- `.claude/` is now always skipped like `.obsidian/`, so the installed skill is never read as a note.

## 3. Changed files
| File | Why |
|---|---|
| `src/recholl/format/{models,layout,schema,lang,validate}.py` | format v1, validator, `cards --write` |
| `src/recholl/sync/git.py` | read-only git wrapper (M4a extends it) |
| `src/recholl/notes/{model,cards,ignore}.py` | `Card.sections`; `.claude` excluded; `is_excluded()` |
| `src/recholl/cli.py` | `cards --write`, `validate [--json] [--commit]`; `--json` now prints `sections` |
| `skill/recholl/schemas/*.schema.json` | generated JSON Schemas for the agent |
| `tests/test_format_*.py`, `tests/test_git.py`, `tests/gitrepo.py`, `tests/data/m2/good/` | Accept items and edge cases; 20 hand-written good questions |
| `pyproject.toml`, `uv.lock` | `pydantic` declared directly (you approved; already installed via FastAPI, 0 MB more) |
| `.gitignore` | `!tests/data/`: the `data/` rule hid test inputs |
| `docs/design.md` | M2 split into M2a/M2b, Card `sections`, final layout (you approved) |
| `docs/decisions.md`, `docs/status.md`, this file | |

Size: 569 lines added in `src/` and `pyproject.toml` (108 of them are the models, and 50 the git wrapper that M4a needed anyway). That's over the ~400 guide. Splitting further would have separated the validator from the format it checks.

## 4. Decisions made without you
Each one is also in `docs/decisions.md` ("M2a build details").
- A questions file for a missing or ignored note gets one problem, not one per question. A schema error makes the whole file invalid, so its cards stay in `todo`.
- A missing or changed snapshot under `.recholl/cards/` is an error that says "run `recholl cards . --write`".
- `cards --write` refuses to write through a symlink that points outside `.recholl/cards/`.
- The git wrapper refuses options before the command (`-c`, `-C`, `--git-dir`…) and options that write files or run programs (`--output`, `--upload-pack`, `-u`, `--config`, `--ext-diff`…). It passes `--end-of-options`, so a "rev" can't be an option.
- `--commit` requires the notes folder to be the top of its git repo, so paths compare correctly; otherwise it reports one clear problem.
- The prompt-language check is one-sided (≥ 20 % Cyrillic for `uk`, < 70 % for `en`), not the 0.5 note rule. The reviewer showed `Що повертає list.sort() у Python?` reads only 44 % Cyrillic.
- Test helpers in `tests/` may run `git commit` to build temporary repos. The only-the-wrapper rule covers `src/` (`test_only_sync_git_runs_subprocesses`).

## 5. Evidence
| Accept item (from `docs/design.md` §M2a) | Measured value | How measured |
|---|---|---|
| `recholl validate` passes on agent output for `tests/fixtures/notes`, and rejects a broken file with a clear message | 20 questions over 12 cards: `problems=0`, exit 0; a broken file gives `file: line 2 col 1: bad JSON: …`, exit 1 | `test_good_repo`, `test_broken_json`, `test_missing_field`, `test_correct_not_an_option`, `test_rubric_must_sum_to_one`, `test_cli_validate`; manual run above |
| Rejects any question whose card is missing, ignored or stale | each rejected, with the card ID in the message | `test_missing_card`, `test_merged_card`, `test_missing_note`, `test_ignored_note`, `test_stale_question_after_note_edit` |
| Question language matches the note: en for ENG121, uk for CS101/CS201 | ENG121 → `en` (share 0.22), CS → `uk` (0.91–1.00); mismatches rejected | `test_fixture_notes_languages`, `test_language_field_mismatch`, `test_english_prompt_on_uk_note` |
| The agent's commit changes only `.recholl/`; `validate --commit HEAD` checks it | a `.recholl/`-only commit passes; a note edit, a move into `.recholl/` and a bad rev are each reported; root commit handled | `test_commit_touching_only_recholl_passes`, `test_commit_editing_a_note_is_reported`, `test_moving_a_note_into_recholl_is_caught`, `test_root_commit_is_handled`, `test_cli_validate_commit` |

`scripts/check.sh`: exit 0, `119 passed`.

The good questions are hand-written by Claude. The skill's own output on the fixtures is checked in M2b.

## 6. Not done / known risks
- **Progress carry-over when merging changes is M4a's job.** M2a only publishes `sections`, and the validator says "card X was merged into Y; regenerate".
- The language rule knows only uk/en: Russian text reads as `uk`. A frontmatter `lang:` override waits for your vault run to show a need.
- A stale question fails `validate`, which is right before the agent commits. The M4a server import will mark stale questions instead of rejecting them.
- `--commit` compares a merge commit with its first parent only, and handles a root commit only in SHA-1 repos (git's default).

## 7. Reviewer findings
| Finding | Handled |
|---|---|
| `cards --write` could delete `.json` files through a symlinked `.recholl/cards` | fixed: refuses a symlinked folder and checks each delete (`test_write_cards_refuses_a_symlinked_cards_folder`) |
| Prompt check rejected Ukrainian prompts with Latin terms | fixed: one-sided thresholds (`test_uk_prompt_with_latin_terms_is_accepted`, `test_en_prompt_quoting_ukrainian_is_accepted`) |
| `--commit` wrong when the notes folder is below the repo top | fixed: clear error (`test_notes_root_below_the_repo_top_is_refused`) |
| Wrapper allowed options that write or run programs | fixed: option denylist, `GIT_CONFIG_NOSYSTEM=1` (`test_wrapper_refuses_writing_or_running_options`) |
| NFD note names reported as missing | fixed (`test_note_stored_with_an_nfd_name_is_found`) |
| Links to `m2b.md`, which isn't on this branch | fixed |
| Nits: card from another note, `--json --write`, non-JSON in `cards/` | fixed (tests added) |
| Nit: SHA-256 repos and the root commit | answered: documented; git's default is SHA-1 |

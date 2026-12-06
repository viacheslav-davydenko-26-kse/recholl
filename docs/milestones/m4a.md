# M4a: storage and git sync

> Written for the owner. Plain words first; evidence at the end.
> **State: M4a-1 (store, #12) and M4a-2 (git sync, #13) merged; M4a-3 (question import) in review.** M4a was split in three PRs to keep each about 400 lines.

## 1. What you can do now
Once the notes repo and its read-only key exist (see `docs/dev.md` → "Notes repo"):
```
uv run --env-file .env recholl sync
```
What you should see: `commit=… notes: active=N ignored=N deleted=N renamed=N cards=N questions=N stale=N problems=N time=…s`. Each question that wasn't imported is printed above it as `problem: <file>: questions[i]: <reason>` (the reasons `recholl validate` gives). Run it again after you rename, delete or edit notes: renames are followed and progress stays with the cards; questions on edited cards count as `stale` until your agent regenerates them.

Spending (M4a-1):
```
uv run --env-file .env recholl grade --question tests/fixtures/grading/cases.json --id list-slice --answer "…"
sqlite3 data/recholl.sqlite3 'select date, model, cost from ai_usage'
```
What you should see: each grading is a row in `data/recholl.sqlite3`. The monthly $2 limit now counts every run, not only the current one, and the "memory only" warning is gone.

## 2. How it works
- `store/sqlite.py` keeps everything in one SQLite file, `$DATA_DIR/recholl.sqlite3` (default `./data/`, never committed). It uses Python's built-in `sqlite3`, with no new package (your choice).
- The schema is `store/migrations/001_init.sql`: every table in design §3, plus `notice` (budget notices, once per kind and month) and `sync_state`. On open, any migration newer than the file's version is applied in one transaction.
- The rest of the app talks to two small interfaces: `Store` (notes, cards, progress, sync state) and M3's `UsageStore` (spending and notices). Sync (M4a-2) and the daily session (M4b) will use only these interfaces.
- A note's identity is a number (`note.id`). A rename updates its `path`, so its history stays attached.

### Sync (M4a-2)
- The git wrapper (`sync/git.py`) is still the only code that runs git. It uses the deploy key through `GIT_SSH_COMMAND` (`IdentitiesOnly`, `BatchMode`, host key recorded on first contact in `$DATA_DIR/known_hosts`), allows only `ssh`, `https` and `file` remote URLs, and never shows the key path in an error.
- `recholl sync` (`sync/run.py`):
  1. clone on the first run, then `pull --ff-only` (a rewritten upstream history fails loudly; there is no reset)
  2. `diff --break-rewrites --find-renames` since the last synced commit → the note row gets its new `path` and keeps its identity (a swap of two notes counts as two renames). If that commit no longer exists (history rewritten, checkout cloned again), renames since then are skipped with a warning.
  3. scan the checkout with the ignore rules: each note is `active`, `ignored` or `deleted`
  4. cards of each active note, with progress carried from **that note's cards as they were before this sync**: a renamed note's text is split again under its old path, so its old cards line up with the new ones; your merge (first section's) and split (copy to each) rules apply. Card IDs come from the path, so a renamed note can land on IDs that hold another note's old history (a deleted note at that path, or the other half of a swap): its own progress wins, and if it had none it starts new. A restored note with no previous cards keeps the history stored under its IDs.
  5. all store writes are one transaction: a failed sync changes nothing
- A note that becomes ignored has its card text, heading and title wiped; IDs and progress stay. A never-seen ignored note gets no row at all, not even its path.
- `recholl sync --no-pull` imports the checkout as it is.
- An ssh URL without a deploy key is refused (no fallback to your own keys). A missing or empty key file is refused with a clear message.
- A note that can't be read as UTF-8 keeps no active cards (a warning is printed).

### Questions (M4a-3)
- For each active note, sync reads `.recholl/questions/<note>.json` and checks each question with the same function `recholl validate` uses (`question_problems`, moved out of `validate_repo`). Duplicates and a wrong `note_path` are reported the same way too.
- A valid question is stored `active`; one whose cards changed since it was written is stored `stale` (M4b won't ask it); an invalid one (wrong card, wrong language, bad JSON or schema) is not imported and is listed as a problem.
- A question that is no longer in its file, whose file is broken, or whose note is deleted becomes `retired`. Its row stays, so answers (M5) can still point at it. Restoring the note brings its questions back.
- Questions files of ignored notes are never read. When a note becomes ignored, its stored questions are wiped (prompt, options, answer, explanation, rubric) and retired, along with its card text and title. This also covers a note deleted earlier whose path is ignored now.
- Renamed notes' questions are not remapped: your agent rewrites them (your decision).

## 3. Changed files
M4a-3:
| File | Why |
|---|---|
| `src/recholl/sync/run.py` | question import, stale and retired questions, wiping for ignored notes, problems in the report |
| `src/recholl/format/validate.py` | `question_problems()` shared by `validate` and sync |
| `src/recholl/store/protocol.py`, `src/recholl/store/sqlite.py` | `QuestionRow`, `questions()`, `save_question()` |
| `src/recholl/cli.py` | `recholl sync` prints each problem |
| `tests/test_sync.py` | Accept 4 and 5 with questions; stale, retired, restored and bad questions |

M4a-2:
| File | Why |
|---|---|
| `src/recholl/sync/git.py` | deploy key (`Ssh`), protocol allowlist, `clone`, `pull`, `head`, `renames`, `tracked_blobs` |
| `src/recholl/sync/run.py` | `recholl sync`: renames, statuses, cards, progress carry |
| `src/recholl/cli.py` | `recholl sync [--no-pull]` |
| `scripts/check.sh` | grep: no process calls outside `sync/git.py` |
| `Dockerfile`, `compose.yaml` | `git` + `openssh-client`; the server's key copy as a compose secret; `NOTES_DIR=/data/notes` |
| `.env.example`, `docs/dev.md` | `NOTES_REPO_URL`, `NOTES_DEPLOY_KEY_PATH`, `NOTES_DEPLOY_KEY_DOCKER_PATH`, `NOTES_DIR`; key setup |
| `tests/test_sync.py` | Accept 1, 2, 4, 5, plus: merge, split, split after merge, swap (different and same headings), rename onto a deleted note's path, rename back, missing last commit, unreadable note, failed pull, key checks |

M4a-1:
| File | Why |
|---|---|
| `src/recholl/store/migrations/001_init.sql` | §3 schema, version 1 |
| `src/recholl/store/sqlite.py` | the SQLite store: migrations, transactions, notes/cards/progress, spending |
| `src/recholl/store/protocol.py` | the `Store` interface and its row types |
| `src/recholl/ai/usage.py` | `MemoryUsageStore` removed; the protocol stays |
| `src/recholl/cli.py` | `recholl grade` saves spending in SQLite |
| `tests/test_store.py`, `tests/conftest.py` | store tests; every test gets its own `DATA_DIR` |
| `tests/test_ai_*.py`, `tests/test_grading.py` | run the guard on the SQLite store; spending kept between CLI runs |
| `Dockerfile`, `compose.yaml` | `DATA_DIR=/data` on the named volume `recholl-data`, so the database survives a rebuild |
| `scripts/grade_eval.py` | uses the SQLite store, so eval spending counts against the month |
| `.env.example`, `docs/*` | `DATA_DIR`; decisions; status |

## 4. Decisions made without you
Each one is also in `docs/decisions.md` (2026-12-06, M4a storage and M4a sync).
- The server splits notes into cards itself, with the same code as the agent, instead of reading `.recholl/cards/`. Why: the ignore rules are applied on the server, so privacy doesn't depend on the agent's snapshot. Cheap to undo: one function.
- Renames use `--break-rewrites` too, so swapping two notes is seen as two renames.
- Host keys: recorded on first contact (`accept-new`), refused if they change later.
- A never-seen ignored note gets no row; a note that becomes ignored keeps only IDs and progress.
- Questions have three statuses: `active`, `stale` (a card changed; M4b skips it) and `retired` (dropped from its file, its file is broken, or its note is deleted or ignored). Rows are never deleted, so answers (M5) can keep pointing at them.
- An invalid question is not imported and is reported; the sync still succeeds. A broken questions file retires that note's questions until it is fixed.
- If the same question ID turns up under another note (possible after renames, since card IDs come from the path), the question moves to that note.
- No `renamed→path` note status: the integer `note.id` is the identity, and a rename changes `path`. Cheap to undo: one CHECK constraint.
- One store class serves both interfaces and shares one connection between threads behind a lock. Cheap to undo: callers see only the interfaces.
- Money is stored as text and summed as `Decimal`, never float.

## 5. Evidence
| Accept item (from `docs/design.md` §M4a) | Measured value | How measured |
|---|---|---|
| 1. A renamed card keeps `reps`, `due`, `stability` | after `git mv`: same note id; the card (same text and `content_hash`) has `reps=3`, the same `due`, `stability=4.25`. Its ID changes with the path (M1 decision 4: "M4a moves progress from old IDs to new IDs"), so "the same card ID" is read as "the same card". | `tests/test_sync.py::test_accept1_git_mv_keeps_reps_due_and_stability` |
| 2. A delete keeps history; a restore brings it back | `status=deleted`, ReviewState kept (`reps=5`); after re-adding: same note id, same card ID, `reps=5` | `test_accept2_delete_keeps_history_and_restore_brings_it_back` |
| 3. The wrapper refuses push/commit/reset; grep in check.sh | refused (`not allowed`); `scripts/check.sh` exits 1 when a `src/` file outside `sync/git.py` imports `subprocess` (checked with a throwaway file); the pattern also catches `asyncio.create_subprocess_*`, `os.posix_spawn` and `pty.spawn` | `tests/test_git.py::test_wrapper_refuses`, check.sh step "only sync/git.py runs subprocesses" |
| 4. An ignored path → 0 cards, 0 questions | a note and its questions file added under `private/` (in `.recholl-ignore`): 0 more cards, 0 more questions, no note row, and its questions file is not read (0 problems) | `test_accept4_an_ignored_path_imports_no_cards_or_questions` |
| 5. The 20-file vault syncs in < 10 s | **0.14 s** clone + sync (0.12–0.14 s across runs): 20 notes, 60 cards, 100 questions, 0 problems. The vault is the 4 fixture notes copied into 5 folders with their M2 questions re-keyed (your choice). | `pytest -s tests/test_sync.py -k accept5` |

M4a-2 extra evidence:
| Item | Measured value | How measured |
|---|---|---|
| In the container | `recholl sync` twice from a `file://` repo: 4 notes, 12 cards; 35 MB max RSS | `docker compose -p m4a2check run …` (then `down -v`) |
| Image size | 343 MB (was 214 MB): Debian's `git` brings perl and curl. RAM is unaffected. | `docker image ls recholl:local` |
| The key works for uid 10001 | `ssh-keygen -y` reads `/run/secrets/notes_deploy_key` when the copy is owned by 10001 (mode 400); with no copy set, `recholl sync` says "the deploy key file … is missing or empty" | dummy key, `compose run` |

M4a-1 scope (not Accept items, from the brief):
| Item | Measured value | How measured |
|---|---|---|
| Spending survives a restart | the sum is exact after close and reopen; the notice is stored once per month across reopen | `tests/test_store.py::test_spending_and_the_monthly_notice_survive_a_restart` |
| `recholl grade` keeps spending between runs | 2 runs → 2 rows, $0.000170 | `tests/test_grading.py::test_cli_grade_spending_is_kept_between_runs` |
| Memory of the store | 5.6 MB traced peak (import + open + migrate) | `tracemalloc` one-liner, 2026-12-06 |
| Spending survives a container restart | 0.01 written in one `compose run` → 0.01 read in the next; image 214 MB (was 210 MB) | `docker compose -p m4a1check run --rm recholl python -c …`, then `down -v` |

## 6. Not done / known risks
- A rename together with a large edit (git similarity below 50 %) counts as delete + add: that card's progress starts over. So does a note deleted in one sync and re-added at another path later.
- A new note (not a rename) created at a deleted note's path takes over that note's row and history, as a restore would: git can't tell the two apart.
- Renames made between a lost synced commit and now (rewritten history) aren't followed.
- Renaming a heading gives new card IDs (decision 4 of M1), so its progress starts over.
- After a rename, the note's questions wait for your agent to rewrite them (your decision).
- The image is 129 MB bigger because of `git`.
- A note that was deleted, whose path is ignored later, is wiped on the next sync, not at the moment you change `.recholl-ignore` (sync runs on a schedule from M5a).
- In Docker the server needs its own key copy owned by uid 10001 (compose ignores secret `uid`/`mode` outside Swarm). Steps in `docs/dev.md`.
- Never call the AI inside a store transaction: the usage methods raise there on purpose, so spending is never rolled back.
- Running `recholl grade` on the host from different folders without `DATA_DIR` set uses a different `./data` each time, so each one gets its own budget. Set `DATA_DIR` in `.env` to an absolute path to avoid it.

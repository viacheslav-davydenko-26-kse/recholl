# M4a: storage and git sync

> Written for the owner. Plain words first; evidence at the end.
> **State: part 1 of 2 (M4a-1) in review.** Part 2 (M4a-2: git sync) fills in the Accept evidence.

## 1. What you can do now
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

### Plan for M4a-2 (next PR)
- The git wrapper uses the deploy key through `GIT_SSH_COMMAND`. Only `ssh`, `https` and `file` remote URLs are allowed.
- `recholl sync`:
  1. clone or `pull --ff-only`
  2. `diff --find-renames` → update the note's `path`
  3. scan the notes with the ignore rules
  4. carry card progress (rename, your merge and split rules)
  5. import the questions; mark the stale ones
- Docker gets `git` and `ssh`. The five Accept tests come with it.

## 3. Changed files (M4a-1)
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
Each one is also in `docs/decisions.md` (2026-12-06, M4a storage).
- No `renamed→path` note status: the integer `note.id` is the identity, and a rename changes `path`. Cheap to undo: one CHECK constraint.
- One store class serves both interfaces and shares one connection between threads behind a lock. Cheap to undo: callers see only the interfaces.
- Money is stored as text and summed as `Decimal`, never float.

## 5. Evidence
| Accept item (from `docs/design.md` §M4a) | Measured value | How measured |
|---|---|---|
| 1. A renamed card keeps `reps`, `due`, `stability` | M4a-2 | — |
| 2. A delete keeps history; a restore brings it back | M4a-2 | — |
| 3. The wrapper refuses push/commit/reset; grep in check.sh | refusal test exists since M2a; grep: M4a-2 | `tests/test_git.py::test_wrapper_refuses` |
| 4. An ignored path → 0 cards, 0 questions | M4a-2 | — |
| 5. The 20-file vault syncs in < 10 s | M4a-2 | — |

M4a-1 scope (not Accept items, from the brief):
| Item | Measured value | How measured |
|---|---|---|
| Spending survives a restart | the sum is exact after close and reopen; the notice is stored once per month across reopen | `tests/test_store.py::test_spending_and_the_monthly_notice_survive_a_restart` |
| `recholl grade` keeps spending between runs | 2 runs → 2 rows, $0.000170 | `tests/test_grading.py::test_cli_grade_spending_is_kept_between_runs` |
| Memory of the store | 5.6 MB traced peak (import + open + migrate) | `tracemalloc` one-liner, 2026-12-06 |
| Spending survives a container restart | 0.01 written in one `compose run` → 0.01 read in the next; image 214 MB (was 210 MB) | `docker compose -p m4a1check run --rm recholl python -c …`, then `down -v` |

## 6. Not done / known risks
- M4a-2 work: everything about git and sync (see the plan above).
- Never call the AI inside a store transaction: the usage methods raise there on purpose, so spending is never rolled back.
- Running `recholl grade` on the host from different folders without `DATA_DIR` set uses a different `./data` each time, so each one gets its own budget. Set `DATA_DIR` in `.env` to an absolute path to avoid it.

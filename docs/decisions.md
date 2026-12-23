# Decisions

Each entry gives the decision, the options considered, why, and who decided. Newest at the bottom. Decisions that are cheap to undo are logged here after the fact; decisions that are expensive to undo are asked first (see `CLAUDE.md`).

## 2026-12-05: Decided in the plan (owner)
1. **Progress lives in SQLite on the server**, with export through the CLI and `/export`.
   - Options: SQLite / files in the notes repo.
   - Why: the server's git key is read-only.
2. **Quizzes include new cards**, not only due ones, because the notes may change daily.
3. **Generation default: the owner's local agent** (skill). `server_api` is optional.
4. **`generation_timing`** (`batch_on_pull` / `daily`) applies to `server_api` only.
5. **Missed days are carried over, not piled up:** the usual volume, overdue first.
6. **One "Today" web page**, plus history and statistics.
7. **MIT license.**
8. **No deadline.**
9. **Telegram Mini App comes after the MVP.**
10. **Open-answer grading:** immediate if an AI key is set; otherwise the reference answer now and the grade after the next agent run.
11. **`server_api` content is stored in SQLite**; export writes it in `.recholl/` format.
12. **`local_agent` mode reminders:** the bot asks for generation when supply is < 3 days or a note has no questions.
13. **Interface in uk and en**; ≤ 512 MB RAM; `check_note_errors` off by default.
14. **Note-issue statuses** ("not an error", etc.) are stored in SQLite.

## 2026-12-05: Stack (owner, plan §11)
- **Choice:** Python 3.12 + uv, FastAPI, aiogram 3, SQLite, APScheduler, `fsrs`, an own AI adapter (Anthropic and OpenAI-compatible), git CLI, Docker and compose, pytest and ruff. The frontend is HTML with no build step.
- **Why:** one language for everything, small memory use, zero-admin storage.
- **Open items:** the ORM (M4a), the Markdown parser (M1), HTMX vs plain JS (M6) and the default model (M3) are decided in those milestones.

## 2026-12-05: Commit the sample notes as test fixtures (owner)
- **Options:**
  - commit the real notes as fixtures
  - synthetic fixtures only
  - real notes that CI skips
- **Decided:** commit copies of `.local/assets/` to `tests/fixtures/`.
- **Why:** CI can run the real cases (card splitting, ignore rules, the known-errors check). The notes are course material with no personal data.

## 2026-12-05: Defaults chosen at bootstrap (Claude, cheap to change)
- **Single process:** uvicorn, aiogram polling and APScheduler share one asyncio loop.
  - Options: separate containers.
  - Why: the 512 MB limit and a single image.
- **Telegram long polling, not a webhook.**
  - Why: it needs no public IP; only the web page needs a tunnel or public IP.
- **Config split:** secrets and deploy-time settings live in env/`.env`; settings the owner changes in the bot live in SQLite.
- **Card size:** reading speed is assumed to be 200 words/min, so ≤ 400 words a card and ≤ 400 words a day; the target is 80–250.
- **Card ID:** the note identity (followed through git renames) plus the heading path. A text edit keeps the ID and progress and marks the card's questions stale. The final rule is set in M1.
- **Grading agreement:** the same bucket 0 / 0.5 / 1 after rounding.
- **Error-check false positive:** a finding on a line that is unchanged between `notes-with-errors/` and the fixed notes.
- **Skill location:** the skill source is in `skill/recholl/`; `recholl init` installs it into the notes repo.
- **The 7-day reminder soak is measured in M9** on a deployed server; M5a uses a frozen-clock test.

## 2026-12-05: M0 defaults (Claude, cheap to change)
- **`src/` layout**, package `recholl`, built with hatchling. Why: tests run against the installed package, not the working tree by accident.
- **Version from package metadata** (`importlib.metadata`); `pyproject.toml` is the only place it is written.
- **Plain `uvicorn`, without `[standard]` extras.** Why: smaller image and memory; uvloop/httptools aren't needed for one user.
- **Container runs `uvicorn recholl.api.app:app`** for now. M5a replaces it with the single entrypoint (API + bot + scheduler).
- **Images:** build with `ghcr.io/astral-sh/uv:python3.12-bookworm-slim`, run on `python:3.12-slim-bookworm` as uid 10001. Measured: 210 MB image, 35 MiB idle.
- **compose binds `127.0.0.1` only** and sets `mem_limit: 512m`. Why: nothing should be public until the web page has token auth (M6); the limit makes the 512 MB target visible early.
- **CI** runs on `pull_request` only: job `check` (`scripts/check.sh`) and job `docker-build`. The owner protects `main` with the `check` job.
- **ruff checks Python files only and excludes `tests/fixtures/`.** Why: ruff formats code blocks inside Markdown and would rewrite `docs/design.md` and the owner's notes.
- **Dependencies (owner approved the M0 plan):** runtime `fastapi`, `uvicorn`; dev `pytest`, `ruff`, `httpx2` (needed by FastAPI's `TestClient`; the owner chose it over `httpx`, which Starlette deprecates for the test client); build backend `hatchling`.

## 2026-12-05: M1 notes → cards (owner approved the M1 plan)
1. **Markdown parser: a hand-written line scanner** (`notes/parse.py`), not `markdown-it-py`.
   - Why: cards keep raw Markdown, so only block boundaries matter (headings, fences, tables, paragraphs). Obsidian syntax isn't CommonMark anyway. No dependency.
   - Cost later: rare CommonMark cases (setext headings, indented code) aren't handled. Switching touches `parse_note()` only.
2. **Frontmatter: a minimal parser** (`key: value`, `key:` + `- item` lists, `[a, b]`), not PyYAML.
   - Only `title`, `program` (course) and `tags` are read. Odd YAML costs only the title.
3. **Ignore matcher: `pathspec`** (new runtime dependency, owner OK).
   - Why: exact gitignore semantics; a wrong ignore can leak a private note.
   - Measured: 57 KB wheel, 228 KB installed, ~3 MB peak traced memory on import and first match.
   - An undecodable `.recholl-ignore` stops the run (fail closed) instead of being treated as empty, which would read notes meant to stay out.
   - A file symlink counts only if its target would itself be read (inside the root, not ignored, not excluded).
   - Rules: only the root `.recholl-ignore` is read. `.obsidian/`, `.trash/`, `.git/`, `.recholl/` at any depth are skipped before the patterns, so `!` can't re-include them. Excluded folders are pruned, so (as in git) a file can't be re-included under an excluded folder. Folder symlinks aren't followed. Paths are matched in Unicode NFC.
4. **Card ID = hash of the current note path + heading path + occurrence + part:** `c_` + first 16 hex of sha256.
   - Why: the local agent (M2) and the server compute the same IDs with no shared state. On a git rename, M4a moves progress from old IDs to new IDs.
   - Repeated identical heading paths get occurrence 2, 3…; split parts get part 2, 3…; a merged card takes its first section's ID. Renaming a heading gives a new ID (its progress starts over).
   - `content_hash` = sha256 of the card text after NFC, `\n` line ends, right-trimmed lines and collapsed blank lines, so whitespace-only edits don't change it.
5. **Numbers the §6 rules didn't give:**
   - A section that had an embed or image and has ≤ 10 words left gives no card; a section of only links gives none.
   - A single code block or table over 400 words stays whole as one card, with a warning on stderr (never split).
   - Words are counted as `\w+` tokens (`'`, `’` and `-` join words), so table pipes and `---` rows don't count.
6. **Splitting details (Claude, cheap to change, constants in `notes/cards.py`):**
   - A section over 250 words is cut between blocks; a last part under 80 words joins the part before it if the total stays ≤ 400 (otherwise Vocabulary left a 9-word card).
   - A merged group still under 80 words joins the previous related group if the total stays ≤ 250 (otherwise `Очищення` was an 8-word card).
   - Small H1 sections merge with neighbouring H1s (they are siblings under the note).
   - Code fences are recognised at any indent, so fences inside tab-indented list items stay whole.
   - `[text][ref]` becomes `text` only when `ref` is defined in the note, so `a[i][j]` is left alone.   - Like Obsidian, a note starting with `---` has frontmatter up to the next `---`, even if a horizontal rule was meant.
   - Embeds inside code fences are kept: inside code they are text, not embeds.
   - **Known limit of the ID rule (open for the owner before M2):** merging depends on neighbours' sizes. If an edit moves a section across the 80-word line, a neighbour can join or leave a merged card, so that neighbour's own card ID appears or disappears. Text can also move between the parts of a split section. A plain edit that crosses no threshold keeps every ID.

## 2026-12-06: M2 format v1 (owner approved the M2 plan)
0. **Card IDs under merging: a members list.** The ID formula is unchanged. `Card.sections` lists the ID of every section or part merged into a card; the first is `id`.
   - Options: (a) accept the limit; (b) per-section IDs with merging only for display (questions and FSRS per section); (c) members list.
   - Why: progress and questions stay per card. When an edit changes which sections merge, M4a can carry progress from the old card whose ID is in the new card's `sections`, as it does for renames. No M1 ID changes.
1. **Schema validation: pydantic v2** (already installed through FastAPI; 0 MB more in the image). The JSON Schemas in `skill/recholl/schemas/` are generated from `format/models.py`, and a test fails if they drift.
2. **Language: Cyrillic share** of letters outside code, per note: ≥ 0.5 → `uk`, otherwise `en`. Fixtures: CS101/CS201 cards 0.91–1.00, ENG121 0.22. v1 allows only `uk` and `en`. A question's `language` must equal the note's, and its prompt (≥ 10 letters, without code) must agree.
3. **Layout: one file per note** in `.recholl/cards/` and `.recholl/questions/`, mirroring the note path (`a/b.md` → `a/b.json`).
   - **Question ID** = `q_` + 16 hex of sha256(sorted card IDs, type, NFC prompt). It is derived and never written, so an unchanged question keeps its ID across regeneration.
   - `choice`: 3–6 unique options, and `correct` is the option text, not an index. `open`: a reference answer in `correct` and a rubric whose points add up to 1.
4. **Git wrapper now** (`sync/git.py`): read-only command allowlist; `--commit` uses `git diff --no-renames`, so a rename is reported under both of its paths.
5. **Supply per card:** 2 choice + 1 open for cards under 120 words, otherwise 3 + 1. The skill fills only new or stale cards.
6. **`recholl init`** writes only the skill copies, `.recholl/version` and a missing `.recholl-ignore`. **`.claude` joins the always-excluded folders**, so the installed `SKILL.md` never becomes a note.

## 2026-12-06: M2a build details (Claude, cheap to change)
- A questions file for a missing or ignored note gets one problem, not one per question. A schema error invalidates the whole file, so its cards stay in `todo`.
- A missing or different `.recholl/cards/` snapshot is an error ("run `recholl cards . --write`"). `cards --write` refuses to write through a symlink.
- The git wrapper refuses options before the command and passes `--end-of-options` to `rev-parse`. `--commit` compares a merge commit with its first parent.
- Test helpers in `tests/` may run `git commit` for temporary repos. The only-the-wrapper rule covers `src/` and is checked by `test_only_sync_git_runs_subprocesses`.
- `.gitignore` re-includes `tests/data/`, which the `data/` rule had hidden.
- **Prompt language is checked loosely** (reviewer finding): a `uk` prompt needs ≥ 20 % Cyrillic and an `en` prompt fails at ≥ 70 %. Ukrainian prompts name Python methods without backticks (`Що повертає list.sort() у Python?` is 44 % Cyrillic). The `language` field must still equal the note's language, which is decided by the 0.5 rule.
- The git wrapper also refuses options that write files or run programs (`--output`, `--upload-pack`, `-u`, `--config`, `--ext-diff`…). `--commit` requires the notes folder to be the top of its repo.

## 2026-12-06: M2b skill and init (Claude, cheap to change)
1. **An existing `.recholl-ignore` is reported `up-to-date`** whatever it holds, so `recholl init` never fails or offers `--force` because of the owner's own file.
2. **`init` refuses symlinks, or a file or folder of the wrong kind, on the way to any file it writes**, checked before the first write, so nothing is half-installed. The repo folder itself may be a symlink.
3. **The skill ships in the wheel** as `recholl/_skill` (hatch `force-include`); a source checkout falls back to `skill/recholl/`. The `SKILL.md` examples are checked against the models by a test.
4. **`validate --json` reports each note's language** (`languages`), so the agent copies it instead of guessing. Found when an agent ran the skill on the fixtures.
5. **The `SKILL.md` examples use placeholder IDs and hashes**, so an agent can't paste the quality-bar questions in as its own.

## 2026-12-06: M2b owner check (owner)
- **The owner delegated the 30-question check to Claude and accepted its result** as the M2b owner evidence: 30/30 ok from 24 notes, sampled at random from 684 questions. The questions were also written by a Claude model, so the check is not independent; this is recorded in `docs/milestones/m2b.md`.
- **The sheet lives in `docs/milestones/m2b.md`** (`docs/design.md` §M2b updated), matching the report name `/verify` looks for.

## 2026-12-06: M3 AI adapter and budget guard (owner approved the plan)
1. **Dependency: no AI SDKs.** The provider clients (M3b) are thin and use `httpx2`, which moves from dev to runtime dependencies. The owner chose this over the `anthropic` SDK and over both SDKs.
   - Why: one transport for both providers, mockable with `MockTransport`, no new package.
   - Cost later: we keep two small request/reply mappers. Cheap to undo: only `ai/anthropic.py` and `ai/openai_compat.py` touch the transport.
2. **Split in two PRs (owner approved).** M3a: interface, prices, store, guard, redaction, env vars. M3b: providers, grading, `recholl grade`, the 10-answer fixtures and the real-API measurement.
3. **Default model: `claude-haiku-5-5`** (cheapest current Haiku-class). Checked 2026-12-06 in the platform docs ([models](https://platform.claude.com/docs/en/models/haiku-5-5/overview), [pricing](https://platform.claude.com/docs/en/about-claude/pricing)):
   - **$0.10 per MTok in, $0.50 per MTok out** for prompts up to 100,000 tokens; **$0.50 / $2.50** above that. Batch is half.
   - Fixed ID with no date suffix. Released 2026-10-07, retirement not before 2027-10-07.
   - Haiku 4.5 (`claude-haiku-4-5`, $1 / $5) is the legacy model; Haiku 5.5 is cheaper and newer, so it is the default. Its tokenizer counts about 30 % more tokens for the same text.
   - It thinks by default, and thinking tokens count toward `max_tokens` and cost. M3b sends a low `output_config.effort`, omits `temperature`/`top_p`/`top_k`, sends no assistant prefill and handles `stop_reason: "refusal"`.
4. **The adapter is synchronous** (`Adapter.complete`). The bot (M5) calls it with `asyncio.to_thread`. Why: the CLI and tests stay simple and need no async test plugin (a new dependency). Cheap to undo: one protocol and two small clients.
5. **Money is `Decimal`**, never float, so "spent + estimate > budget" has no rounding surprises.
6. **Worst-case estimate** = prompt tokens + `max_tokens` at the output price. Prompt tokens are over-counted as 1 per UTF-8 byte plus 64 (a token is never shorter than a byte, so this holds for any script). Over a 100,000-token prompt the higher Haiku tier is used.
7. **Unknown model → refuse** (`AiError`). An unpriced call could not be counted against the budget. Add its price in `ai/pricing.py`. (Free local models via Ollama get a price entry of 0 when someone needs one.)
8. **The notice is stored once per kind and month** (`UsageStore.add_notice`) and logged. Sending it to Telegram is M5a; M3 only creates it.
9. **A failed call is not logged as spend.** Known gap (reviewer): a timeout after the request was sent, or a refusal, can still be billed. M3b lets `AiError` carry token usage so the guard can log it. The guard wraps any non-`AiError` exception in `AiError`, so no raw HTTP error leaks.
10. **Secrets:** a key is registered when `AiConfig.from_env` loads it. `AiError` scrubs its own message; `install_logging_redaction()` wraps the log-record factory, so every record from any logger or later-added handler (and its traceback) is scrubbed. Key shapes (`sk-…`, `Bearer …`, `x-api-key`) are scrubbed too, for keys nobody registered.
11. **The budget month is the UTC month**, on every host. Why: Docker hosts are usually UTC and the provider bills in UTC. Cheap to change: one function (`guard.utc_today`).
12. **Calls in flight are reserved.** The guard holds a lock while it checks, and adds each call's worst-case estimate to a reserved total until the call ends, so two threads can't both pass the check and overshoot.
13. **Redaction installs itself** in `AiConfig.from_env` (loading a key is when it can first leak); a `AI_BASE_URL` with `user:pass@` is registered as a secret too.
14. **Env names:** `AI_PROVIDER` (`anthropic` | `openai_compat`), `AI_API_KEY`, `AI_MODEL`, `AI_BASE_URL`, `AI_MONTHLY_BUDGET_USD`. Added to `.env.example`.

## 2026-12-06: M3b providers, grading and the CLI (Claude, cheap to change)
1. **`httpx2` is now a runtime dependency** (owner approved in the M3 plan). Import name `httpx2`.
2. **One factory:** `ai/factory.build_adapter(config, store)` is the only way to get an adapter and always returns a `GuardedAdapter`. A test fails if a module outside `ai/` imports a provider module. This closes the reviewer's "the guard is only a convention".
3. **Billed failures are counted:** `AiError` can carry `(tokens_in, tokens_out)`. A refusal or a reply cut off by `max_tokens` is logged as spend by the guard. A timeout before any reply is not (no usage to read); the retry limit is 2.
4. **Anthropic request:** `thinking: {"type": "disabled"}` (Haiku 5.5 thinks by default and thinking is billed as output); no `temperature`/`top_p`/`top_k`; no prefill; content picked by block `type`; `anthropic-version: 2026-10-21` (the value in the platform docs, checked 2026-12-06).
5. **OpenAI-compatible request:** `/chat/completions` with `max_tokens` and a system + user message; `Authorization` only when a key is set (a local Ollama needs none).
6. **Price override for other models:** `AI_PRICE_IN_PER_MTOK` and `AI_PRICE_OUT_PER_MTOK` (both or neither; USD per MTok). Without a price the guard refuses the call, so a model that isn't in the table can't be used by mistake. Ollama: set both to 0.
7. **Retries:** 429 and 5xx (incl. 529) up to 2 more times, waiting 1 s then 2 s. Other 4xx are not retried. An error never carries headers, URLs or the request object (an `httpx` exception holds the request, and with it the key header).
8. **Grading prompt:** English instructions; the question, reference, rubric and answer are fenced in tags and the answer is declared data, not instructions. The reply is one JSON object `{"score", "feedback"}`; feedback is in the note's language. `max_tokens` 400; answers are cut at 4,000 characters.
9. **Bucket rule for Accept 1:** below 0.25 → 0, below 0.75 → 0.5, otherwise 1.
10. **`recholl grade --question FILE --answer TEXT [--id ID]`:** FILE is a `.recholl/questions/*.json` (`--id` is the derived `q_…`), a list of cases or one case. `.env` is not read by the app; use `uv run --env-file .env recholl grade …`. The CLI warns that spending is kept in memory only until M4a.
11. **Reviewer notes, accepted as they are:** one reservation covers a call's retries (up to 3 HTTP attempts, about $0.0005 each, so negligible against $2); an answer can no longer close its own `<answer>` tag (a `</answer>` inside it is escaped); `AI_PRICE_*` replacing a built-in price logs a warning; the CLI's spending is per run until M4a.
12. **The 10 answers** in `tests/fixtures/grading/` were drafted by Claude (5 questions from the M2 fixtures, 5 new ones from the fixture notes; 7 uk, 3 en). Claude's answers are fixtures only: the grades that count are the owner's, in `owner-grades.json`. `scripts/grade_eval.py` refuses to run until all 10 are filled in.

## 2026-12-06: M4a storage (owner decided the questions; the rest is Claude, cheap to change)
1. **Storage: stdlib `sqlite3`, no ORM (owner).** Numbered SQL migrations (`store/migrations/NNN_*.sql`) are applied above `PRAGMA user_version`, each in one transaction.
   - Options: plain `sqlite3`; SQLAlchemy Core + Alembic; SQLModel + Alembic.
   - Measured 2026-12-06 (Python 3.12, traced memory): `sqlite3` 0 MB of image, 0.5 MB. SQLAlchemy 2.1.9: 18 MB installed, 28 MB for an ORM round trip. Adding Alembic 1.20.1 (+ Mako, MarkupSafe, about 1.9 MB): 39 MB.
   - Why: one user, one process, about 13 small tables. An ORM saves little and costs most of a tight memory budget.
   - Cost later: SQL and row mapping by hand. Callers use the `Store` / `UsageStore` protocols, so a switch rewrites `store/sqlite.py` only.
2. **Card progress through merges and splits (owner, extends decision 0 of M2):**
   - **Merge:** a new card keeps the progress of the first section (in `sections` order) that had its own history.
   - **Split / a part moves:** every new card whose ID was a member of an old card gets a copy of that old card's ReviewState.
3. **Accept 5 vault (owner):** the "20-file fixture vault" is built by the test from the 4 fixture notes copied into 5 folders. No new private notes are committed.
4. **A note's identity is `note.id`** (an integer). A rename updates `path` in place, so §3's `renamed→path` status isn't needed: the statuses are `active`, `ignored` and `deleted`.
5. **One `SqliteStore` implements both protocols** (`Store` and M3's `UsageStore`). It shares one connection between threads behind a lock (the AI guard runs in worker threads). WAL mode, foreign keys on.
6. **Money stays `Decimal`:** `ai_usage.cost` is TEXT and `spent()` sums in Python, because SQLite's `SUM` goes through float.
7. **`MemoryUsageStore` is gone.** Tests use `SqliteStore(":memory:")` or a temp file; `tests/conftest.py` gives every test its own `DATA_DIR`.
8. **`DATA_DIR`** (default `./data`, made absolute) holds `recholl.sqlite3`; `recholl grade` writes its spending there. The image sets `DATA_DIR=/data` (owned by uid 10001) and compose mounts the named volume `recholl-data` there, so spending survives a rebuild.
9. **Reviewer fixes (M4a-1):**
   - AI usage (`add`, `spent`, `add_notice`) refuses to run inside a store transaction. A rollback would otherwise erase a call that was paid for, and `spent` raises before the call is made. Rule: never call the AI or `await` inside `transaction()`.
   - A deleted note keeps its path. Live paths are unique through a partial index (`WHERE status != 'deleted'`), so a new or renamed note can take a deleted note's path.
   - Cards have a `position`, and writes are UPSERTs, not `INSERT OR REPLACE`, so a re-save keeps both the order and the row.
   - Migrations take the write lock (`BEGIN IMMEDIATE`) and re-read `user_version` inside it, so two processes opening a new database don't both migrate. A failed migration rolls back completely.

## 2026-12-06: M4a sync (owner decided the first item; the rest is Claude, cheap to change)
1. **Renamed notes' questions are not remapped (owner).** They wait for the agent to rewrite them under the new path.
2. **M4a is split into three PRs.** M4a-2 (git sync of notes and cards) went over about 450 lines, so the question import moves to M4a-3, as the plan allowed.
3. **The server makes cards itself** (`split_cards`, the agent's code) and doesn't read `.recholl/cards/`. Why: the ignore rules are applied on the server, so privacy doesn't depend on the agent's snapshot.
4. **Progress carry reads a snapshot taken before the sync writes anything:** each note's active cards and their ReviewState. A card takes a copy from the first of its sections that was in one of *its own note's* previous cards with history. That gives the owner's merge and split rules, and a renamed note's text is split again under the old path so its old cards line up (the split doesn't depend on the path). Card IDs come from the path, so after a rename an ID can hold another note's history (a deleted note at that path, the other half of a swap, an older visit to the same path): the note's own progress wins, and a renamed note with none starts new instead of inheriting it. A note with no previous active cards (restored) keeps the history stored under its IDs. Reviewer finding; cases tested.
5. **Renames are found with `--break-rewrites --find-renames`**, so a swap (a↔b) counts as two renames. Below git's 50 % similarity a rename is delete + add. If the last synced commit is gone (rewritten history, re-clone), renames since then are skipped with a warning instead of failing every sync.
6. **Ignored notes:** a never-seen one gets no row (not even its path); a note that becomes ignored keeps only card IDs and progress, with its text, heading and title wiped.
7. **The wrapper:** `GIT_ALLOW_PROTOCOL=ssh:https:file` (no `ext::`). Clone URLs can't start with `-`. ssh uses `IdentitiesOnly`, `BatchMode` and `StrictHostKeyChecking=accept-new` with `$DATA_DIR/known_hosts`. The key path is replaced by `<deploy key>` in errors.
8. **Pull is fast-forward only:** if the notes history is rewritten, sync fails and changes nothing (no `reset`, which the wrapper refuses).
9. **Docker:** `git` and `openssh-client` from Debian (the image grows from 214 to 343 MB; the stack's "git CLI" needs them). The key is a compose secret from `NOTES_DEPLOY_KEY_DOCKER_PATH`: a copy owned by uid 10001, mode 400, because compose ignores secret `uid`/`mode` outside Swarm and ssh refuses a key its owner shares. The host's `NOTES_DEPLOY_KEY_PATH` stays the owner's own copy.
10. **No key, no ssh:** an ssh URL without `NOTES_DEPLOY_KEY_PATH` is refused, so sync never uses the user's own (writable) keys. A missing or empty key file is refused by name.
11. **An unreadable note** (not UTF-8) keeps no active cards; `read_note` prints a warning. Its progress stays.
12. **`deleted=` in the report** counts deleted paths that no live note uses, not every historical row.

## 2026-12-06: M4a-3 question import (Claude, cheap to change)
1. **One rule set:** sync checks each question with `format.validate.question_problems`, the function `recholl validate` uses. Sync also reports duplicates and a wrong `note_path` as `validate` does (the file's place decides the note). Problems name `questions[i]` and list every reason, not only the first.
2. **Statuses:** `active`; `stale` (a card's `content_hash` differs from the question's `card_hashes`; kept for M4b to skip); `retired` (gone from its file, its file is broken, or its note is deleted or ignored). Rows are never deleted, so answers (M5) can keep pointing at them. A restored note's questions come back.
3. **An invalid question** (wrong card, language mismatch, bad JSON or schema) isn't imported; sync lists it as a problem and still succeeds. A broken file retires that note's questions until it's fixed.
4. **Ignored notes:** their questions files are never read. A note that becomes ignored has its stored questions' text wiped (prompt, options, answer, explanation, rubric) and retired. On every sync, any non-active note whose path the current rules exclude is wiped too (cards, questions, title), so a note deleted earlier whose path becomes ignored doesn't keep its text (reviewer finding).
5. **A question ID that turns up under another note moves to it** (the UPSERT updates `note_id`). This can only happen after renames, because card IDs come from the path. Revisit in M5 if answers need the old note.
6. **Questions files are not read through a symlink that leaves the notes repo**, as `write_cards` refuses to write through one.

## 2026-12-07: M4b FSRS and the daily session (owner decided 1–4; the rest is Claude, cheap to change)
1. **FSRS: days only, no fuzz (owner).** `fsrs` 6.3.4 (approved in design §4; 108 KB installed, its only dependency `typing-extensions` was already installed, ~6 MB traced on import of `srs`). No learning or relearning steps and no interval fuzzing: each review gives at least one day, schedules are deterministic, and `review_state` needs no new columns (a reviewed card is always in FSRS's Review state).
2. **Every "Read it" is a review rated Good (owner).** The first one starts a card's schedule; reading a due card again moves it on, so a shown card can't stay due. (Originally only the first reading counted; the reviewer showed the same two cards coming back for days, and the owner chose this on 2026-12-07.) "New" means never read.
3. **Each graded answer is its own review (owner),** applied at once, for every card the question is about **that has been read**: score ≥ 0.8 Good, ≥ 0.5 Hard, < 0.5 Again. FSRS-6 handles same-day reviews. `lapses` counts Again after the first review. An answer about a card never read is practice only (owner, after the reviewer showed such cards skipping the reading order): the card stays new and is read in note order.
4. **"Today" follows `Settings.timezone`, default `Europe/Kyiv` (owner).** A card is due on a day if its due time is before the next local midnight.
5. **Card order:** due cards by due time (oldest first), then new cards in note order (note path, then position in the note). A card that would push the day past 400 words is skipped for a smaller one; the first card is always allowed.
6. **Quiz pools, in order:** one question on each of today's cards first (owner: each read card gets an answer), then due cards, more of today's cards (at most half the quiz in all), new cards, then other reviewed cards only when those run out (owner: Accept 3's "the rest are due or new" holds while they suffice; a test checks "other" appears only then). Within a pool, questions go round-robin over cards (one per card, then a second…), seeded order within a card. Types: `round(0.2 × n)` open, the rest choice; if one type runs short, the other fills.
7. **A question counts against today's half if any of its cards is one of today's**, so a two-card question can't slip past the limit.
8. **Open NoteIssues block** the card whose text contains the issue's `quote`; if the quote is in none of the note's cards, the whole note is blocked (fail safe). `fixed` and `dismissed` issues block nothing.
9. **Only `active` questions whose cards are all selectable** are asked (stale and retired never; a question on a blocked or deleted card never).
10. **No "least recently asked" ordering yet:** no quiz has been stored until M5. Revisit when quizzes exist.
11. **Determinism:** the seed is `"<date>#<seed>"` for `random.Random`; `build_day` is read-only.
12. **Settings are checked:** `cards_per_day` is clamped to 1–3 (design §3) and `questions_per_day` to 0–50; a value that isn't a number, or an unknown time zone, falls back to the default with a warning.
13. **`fsrs>=6.3.4,<7`:** a major release could change scheduling.

## 2026-12-13: M5a plan (owner approved, all recommended options)
1. **Libraries:** `aiogram` 3.34 and `APScheduler` 3.11 (both approved in design §4). APScheduler 4 is still a pre-release.
2. **Env keys:** `TELEGRAM_BOT_TOKEN` and `OWNER_CHAT_ID`. Without a token the process serves only the API and warns; with a token but no chat ID it refuses to start the bot.
3. **Data model:** migration 002 adds `daily_session.sent_at`, so a restart can't send a day twice and M9 has a send log.
4. **API access before M6:** closed by default. The routes check the `web_token` table; nothing issues tokens until M6 `/web`. `/health` stays open.
5. **Sync before the daily send (scope):** the daily job pulls the notes first; if that fails it sends from stored notes and logs why. The git wrapper gets a time limit.
6. **M5a is split into three PRs:** API and shared day logic; bot setup; reminder and single process.

## 2026-12-13: M5a-1 API and the shared day (Claude, cheap to change)
1. **One module for the day** (`daily.py`), used by the API and the bot. The day and its quiz are stored once chosen; `GET /api/today` never writes.
2. **A day is stored if it has cards or questions** (all cards read and none due gives a quiz only). With neither, nothing is stored. A day stored before its questions were imported keeps no quiz.
3. **A stored day is filtered on every load:** cards no longer selectable, and questions that are stale, retired or about such a card, are left out.
4. **"Read it" counts once per day.** It skips cards reviewed after that day or already today, so tapping an older message doesn't review a card twice.
5. **`/docs`, `/redoc` and `/openapi.json` are off.**

## 2026-12-13: M5a-2 bot setup (Claude, cheap to change)
1. **Owner check:** an outer middleware on every update, ahead of the dialog state: private chat, and both chat and sender are `OWNER_CHAT_ID`. A negative (group) ID is refused at startup.
2. **Dialog state in memory** (aiogram's default storage): a restart only means sending `/start` again.
3. **Setup saves once, at the end** (time, time zone, language). `/settings` changes one value at a time; both validate with the API's `SettingsPatch`.
4. **Own message catalogs** (`i18n.py`, two dicts), no gettext or Fluent dependency.

## 2026-12-13: M5a-3 reminder and single process (Claude, cheap to change)
1. **A minute tick, not a job per time:** APScheduler runs `tick` at second 0 of every minute; `daily.due_day` compares the owner's wall clock with `notify_time`. A time skipped by a DST change is sent right after the jump, a repeated one once. APScheduler 3 cron triggers at local times are never used.
2. **Missed and moved times:** a server that was down sends later the same day. A time (or zone) changed to one already past today starts tomorrow (`notify_set_at` setting).
3. **A send is recorded after it succeeds** (`daily_session.sent_at`), so a failure is retried every minute. Delivered messages are counted (`sync_state.reminder_progress`), so a retry resumes where it stopped. A day with no cards gets one short message; its empty row only records the send, so notes that arrive later still fill the day.
4. **Sync once per day before the send**, in a thread; on failure the stored notes are sent. The send waits at most 40 s for it, so it stays on time. Git time limits: 30 s pull/fetch, 300 s clone, 60 s other; the whole process group is stopped, also on shutdown. Compose: `init: true`, `stop_grace_period: 30s`.
5. **Cards:** each day starts with a header message with the date, so it stands apart from earlier days in the chat (owner, live test). Markdown is turned into Telegram HTML (`bot/markdown.py`, no dependency): headings, bold, italic, code, links, lists, quotes and callouts; tables as `<pre>`; the live test showed raw marks. Code as `<pre>`, link previews off (Telegram would fetch links from notes), split at 3800 characters, plain text if Telegram rejects the HTML.
6. **Unsent owner notices** (AI budget) go out on the same tick.
7. **No uvicorn access log:** its formatter fails on records the secret filter has rewritten (confirmed: `TypeError`), and M6 request lines will carry tokens.
8. **The bot failing stops the process**, so Docker restarts it.

## 2026-12-17: M5b plan (owner approved)
1. **A choice is scored and applied to FSRS at the tap; an open answer when it is graded, after submit.** Right or wrong is shown only at submit. The first tap is final.
   - Options: everything at submit (an unfinished quiz would teach nothing); everything at once (waiting for the AI mid-quiz).
   - Why: it fits both "applied at once" (M4b) and "submit → results" (§M5b). Reviews already made can't be cleanly undone.
2. **The place in the quiz is the first question without an answer**, read from the database; no migration. An open answer not yet confirmed is kept in memory only.
3. **Starting a newer quiz submits the older unfinished one;** its unanswered questions are dropped. Only the newest quiz can be started. A question that goes stale is skipped; an answer already given stays.
4. **A failed or refused grading keeps the answer with `score = null`** and offers "Grade again"; there are no automatic paid retries.
5. **"Least recently asked" ordering comes now** (M4b put it off until quizzes exist).
6. **The quiz HTTP routes come in M6.** `quiz.py` is the shared quiz API they will wrap.
7. **M5b is split into five PRs** (four planned; the bot part went over about 400 lines): quiz logic; quiz messages; the quiz in the bot; AI grading; `/stats`, ordering and docs.

## 2026-12-17: M5b-1 quiz logic (Claude, cheap to change)
1. **Options are shuffled when shown** (`quiz.shown_options`, seeded by date and question, so the bot and the API agree). The agent wrote the right option first in all 486 choice questions.
2. **`_outside_transaction` checks under the store's lock.** Without it, a sync writing in another thread made recording a paid call fail.

## 2026-12-17: M5b-3 the quiz in the chat (Claude, cheap to change)
1. **Options are listed in the text and the buttons hold numbers,** because a button cuts a long option off.
2. **A button carries a short check of the question's options.** If a sync changed them since, the tap saves nothing and the question is asked again.
3. **Typed text is an answer only while an open question is the current one.** An open `/settings` question takes it first; tapping in the quiz closes that question.
4. **The quiz is offered again when "Read it" is tapped again,** so a failed send can't hide it. A real double tap can show the offer twice; starting twice is harmless.

## 2026-12-17: M5b-4 AI grading (Claude, cheap to change)
1. **Choice results first, grades after:** the AI is asked in a worker thread once the results are in the chat. Closing an older quiz grades it after the new one's first question.
2. **One grading per quiz at a time** (`quiz.grade_pending`); a second caller is turned away without a call. The score and its FSRS review are one transaction, and only an answer with no score gets one.
3. **The first budget refusal stops the round; another AI error goes on to the next answer.**
4. **The AI is on when a key is set,** or an `openai_compat` base URL (Ollama needs no key). Invalid `AI_*` settings stop `recholl serve` at the start, as bad bot settings do.

## 2026-12-17: M5b-5 stats and ordering (Claude, cheap to change)
1. **`/stats` prints `daily.stats`,** the function behind `GET /api/stats`; accuracy is a rounded percent.
2. **"Least recently asked" means answered:** within a card, never-answered questions first, then the one answered longest ago; ties keep the seeded order. A question shown but not answered doesn't count.

## 2026-12-17: M5b review fixes (Claude, cheap to change)
1. **A lost Telegram message never stops the next step.** Replies to taps and status messages are best effort. If the results can't be sent, the grading still runs and a "Show results" button is offered.
2. **Typed text counts only for the open question last shown.** If a sync changed the current question, or after a restart, the bot asks the current question again instead of guessing.
3. **A text corrected in Telegram before Confirm is saved as corrected.**
4. **Options are shown as typed,** except for code in backticks, so `__init__` and `init` can't look alike.
5. **An answer may start with "/".** Only the bot's own commands are taken as commands.
6. **A model without a price stops `recholl serve` at the start,** because the budget guard would refuse every call.

## 2026-12-19: M6 plan (owner approved)
1. **Plain JS, not HTMX** (the open §4 item). The page draws a JSON API that the bot parity test and a later Mini App need anyway; HTMX would add Jinja2 (a dependency) and a vendored script. Cheap to change: only `web/` would change, the API stays.
2. **The link is `/login#<token>`.** The token is in the `#` part, so it never reaches a request line, a log or a `Referer`. The page posts it to `/api/session`, which sets an HttpOnly, SameSite=Strict cookie holding the token. Pages and `/api` accept the cookie or a Bearer header.
3. **M6 is built in parallel after a fixed interface** (design §M6 "Parallel"): part 0 the quiz, history and page routes; part A the page (`web/`); part B `api/web_auth.py` and `/web`.

## 2026-12-19: M6-0 routes (Claude, cheap to change)
1. **`POST /api/today` stores the day,** as the reminder does, so a day opened first on the web is the same day the bot sends later. `GET` stays read-only.
2. **Results are 409 until the quiz is submitted,** so the right answers can't be read mid-quiz from the API.
3. **Grading after a web submit runs as a background task in a worker thread** (`quiz.grade_pending`, one caller per quiz); the page polls the results while `grading` is true.
4. **Markdown reaches the page as escaped HTML** (`*_html` fields) made by the bot's converter (`bot/cards.markdown_html`); every other string is put on the page as text.
5. **Formatted options:** the API sends `options_html` beside `options`; the page shows the first and sends back the exact text of the second.
6. **Grading is claimed before the submit answers** (`quiz.reserve_grading`), so the page's first poll sees `grading` and never offers "Grade again" too early. A blank answer is a 422, not a 500.

## 2026-12-19: M6-A page (Claude, cheap to change)
1. **ES modules from `/static`, a strict CSP in each page, no inline scripts.** Only `rich()` in `app.js` uses `innerHTML`, and only with the server's `*_html` fields (a test checks both).
2. **The page resumes where the day is:** submitted → results; in progress → the current question; cards not read → cards; else the quiz offer.
3. **The expired-link message is static and in both languages,** because the texts themselves need a token.

## 2026-12-19: M6-B tokens and `/web` (Claude, cheap to change)
1. **Each `/web` adds a token; older ones stay valid** (several devices). `/web revoke` turns off all of them.
2. **Cross-site check:** a cookie-authenticated POST/PATCH/DELETE with a foreign `Origin` gets 403; the Origin must be the request's Host or `WEB_BASE_URL` (a proxy may rewrite Host). `/api/session` checks it too. Bearer requests are exempt.
3. **The cookie** is HttpOnly, SameSite=Strict, Path=/, lives until the token expires, and is Secure when `WEB_BASE_URL` is https.
4. **`WEB_BASE_URL`** defaults to `http://127.0.0.1:$RECHOLL_PORT`; a bad value stops `recholl serve`. A path prefix is accepted but the page uses absolute `/static` paths, so a prefixed proxy doesn't work yet.
5. **Logs:** `recholl_token=…` and `/login#…` are masked, and each issued token is registered as a secret. Still no access log.
6. **`api/auth.py` is now `api/web_auth.py`,** as the design names it.

## 2026-12-19: M6 review fixes (Claude, cheap to change)
1. **Accuracy is rounded once on the server** (`accuracy_percent`, Python rounding), and the bot and the page both print it.
2. **A grading claim expires after 15 minutes** (`quiz.STALE_AFTER`), so a background task that never ran can't block "Grade again" until a restart. Each web grading task catches its own error.
3. **The last grading failure per quiz is kept in memory** and shown on the page; a restart forgets it.
4. **Quiz rules shared by the bot and the page live in `quiz.py`:** `startable`, `mark`, `choice_right`.
5. **Pages send `X-Frame-Options: DENY`.** A Mini App will need Telegram's origin allowed.

## 2026-12-22: M7 plan (owner approved)
1. **Database (M7c):** `note_issue` gets the line text, the last-seen commit and the notified time; a small `note_check` table records which notes were checked. Matching by quote alone fails when the fix contains the old text.
2. **The server writes its report to `DATA_DIR/reports/`** (M7c/M7d), not into its checkout, where a new file can make a later `git pull` fail. `recholl check <dir>` and the skill write `.recholl/reports/`.
3. **Dismissals and the agent:** an issue has `status: open | dismissed` in the report, and the owner tells the agent. Syncing them comes with the agent API in M8b.
4. **Four PRs:** M7a format, server checker, eval; M7b skill; M7c import; M7d bot.
5. **Two calls per note (owner, after 8 scored runs):** one for all kinds of error, one for spelling only. One call found 6 or 7 of 8 and never the misspelled word. Cost: about twice as much, $0.12 for the whole vault once.

## 2026-12-22: M7a build details (Claude, cheap to change)
1. **Thinking is on for checking** (`Request.thinking`), off for everything else. Without it the model listed 9 correct lines as errors. A reply may take up to `max_tokens / 40` seconds, because a call that times out can be billed without being counted.
2. **The model's line number only chooses between equal quotes.** The code finds the quote and grows it until it occurs once in the note.
3. **Private-use characters and U+FFFD are found by code.**
4. **`recholl check` is a command the owner runs, so it ignores the `CHECK_NOTE_ERRORS` switch,** which will control the server's own checks (M7c, M7d).
5. **An unreadable reply is asked for once more;** after that the note stays unchecked until the next run. A refused or empty reply skips only that note. A budget, key or connection error stops the run. The report is saved after each note, and a note that couldn't be checked keeps its old entry.
6. **An unreadable report file stops the run,** so the dismissals in it are never overwritten. A dismissed issue is kept while its text is in the note, whether or not the new check reports it.
7. **A read timeout is never retried, for any AI call** (it was, twice). It may be billed and can't be counted, so a retry could spend past what the budget knows.

## 2026-12-22: M7b build details (Claude, cheap to change)
1. **The check instructions are a separate file, `check-notes.md`,** in the same skill, and the example questions moved to `question-examples.md`. The examples come from the fixed notes, so an agent that checks notes shouldn't read them.
2. **`recholl issues . --write` finishes what the agent wrote:** lines, unique quotes, broken characters, `note-issues.md`. If a quote isn't in the note, nothing is written. It compares with the last commit and puts back a dismissal the agent lost. Only exact repeats are merged. Without `--write` it only lists the open issues.
3. **A changed note is not a `validate` problem,** only listed in `to_check`, as `todo` does for questions. An open issue whose text is gone blocks nothing.
4. **Cards with an open issue leave `todo`** and are listed in `blocked`. `validate` and the daily selection share one rule (`check/report.blocked_cards`).
5. **The agent checks notes only when asked;** that request is the opt-in on the agent's side. `CHECK_NOTE_ERRORS` is for the server (M7c).
6. **The rule against reporting foreign words and accepted word forms stays (owner).** It was written after seeing the false positives on the two test notes; without it, 2 of 3 skill runs met the target instead of 3 of 3.

## 2026-12-22: M7c build details (Claude)
1. **Database version 3** as the owner approved in the plan, plus one more column, `note_issue.reopened`, so the bot can say "still there" instead of showing an old issue as new. Hard to undo once it holds data; the column can be ignored.
2. **The switch controls import and reopening.** With it off, issues already stored still block their cards, still follow renames and still close when their line changes. Otherwise they would block for good.
3. **An edited line closes its issue** (cheap to change). If the error is still in the edited line, the next check opens it again. Until then the card can be read, but its old questions are stale and not asked.
4. **"Fixed" is tested against commits, not time:** the same commit never reopens an issue; a later commit that still has the line does, even if that commit was about another note.
5. **An open issue that a new check doesn't report stays open** (approved in the plan), because one check can miss an error. If the owner then marks it fixed, it stays fixed, unless a later check reports it again.
6. **Lines are compared with their indentation,** since in code that can be the error.
7. **Quotes and cards are compared a second time without brackets, link targets and embeds, and with the card's heading.** Before, a quote with a link or in a heading blocked the whole note.
8. **From a report entry for an older version of a note only the dismissals count;** `recholl validate` already lists the note as due.

## 2026-12-22: M7d build details (Claude)
All cheap to undo.
1. **One message for all new issues,** with the first five and `/issues` for the rest. It is sent on the first minute after the check has ended, not once for each note.
2. **Both buttons have an undo.** "Not an error" is permanent, so a wrong tap would otherwise need a database edit.
3. **"Fixed" a second time is final** until a check of a changed note finds the issue again. Otherwise an error fixed on another line would come back with every commit. The plan promised one "still there" message.
4. **`/issues` works with the switch off,** because issues found earlier still block their cards.
5. **The check starts only after a reminder was sent,** once a day. A restart later that day doesn't start it again.
6. **`DATA_DIR/reports/` is also rewritten after each sync** if it exists, so an ignored note leaves no quote there.
7. **One bad note doesn't stop the check.** It goes on to the next note and stops only after two in a row without an answer (then it is the key or the connection). A note that failed is tried last, and after 3 days it waits until it changes; the owner gets a notice.
8. **"Fixed" doesn't change a dismissed issue.** Only undo does, so an older message can't reverse the decision.

## 2026-12-22: M8 plan (owner approved, all recommended options)
1. **Database (M8a-2):** a column `question.origin` (`repo` / `server`), version 4. Sync retires every question that isn't in `.recholl/questions/`; without the column it would retire the server's questions at each pull and they would be paid for again. Guessing from `generated_by` was refused: the agent writes that text.
2. **Pass mark for the sample of server questions: 27 of 30,** as in M2b.
3. **Agent token (M8b-2):** one token, its hash in `sync_state`, valid until revoked or replaced.
4. **Deferred grading (M8b-2):** an API, `GET /api/agent/pending` and `POST /api/agent/grades`. No bot-file fallback for now.
5. **When questions run out (M8b):** the agent channel lists the used-up cards and the skill adds questions for them.
6. **Four PRs:** M8a-1 generator and measurement; M8a-2 storage, sync, job, switch, grading reserve; M8b-1 supply reminder; M8b-2 agent channel.

## 2026-12-22: Server questions accepted at 26 of 30 (owner)
- **The sample missed its pass mark of 27** (24, then 26 with a stricter prompt and the owner's ruling on five arguable questions). The owner accepted 26 for M8a-1. The mark stays 27 for later samples.
- Why: the difference is within chance for 30 questions, and server generation is off by default.
- Tried and not used: a second checking call (caught 4 of 11 bad questions). Not tried: `claude-sonnet-5-6`, about $4.40 to $10.50 a month against the $2 target.
- To undo: change the prompt in `generate/generator.py` and take a new sample.

## 2026-12-22: M8a-2 build details (Claude, cheap to change)
1. **A server question belongs to its card's text,** not to its ID: after a rename the question is copied to the new card ID and the old row is retired (answers point at it).
2. **Failures and "teaches nothing" are kept in `sync_state` by the hash of the card's text,** so renames cost nothing. A changed text starts again.
3. **The 90% limit is in the budget guard,** by the call's purpose, so callers don't have to know it (a call without a purpose counts as grading). The pause after a refusal is remembered with the limit it happened at; a higher limit ends it.
4. **Only the "nearly used up" notice comes from generation.** "Limit reached" now means that grading stopped too.
5. **Questions are saved even if their card changed during the call,** because they were paid for; they are used if the text comes back. If the note was ignored meanwhile, nothing is saved.
6. **New issues are announced after the check, not after generation,** which can take an hour the first time.
7. **Days without any answer are counted apart, and 7 of them give a card up** (3 if other cards got answers). When one failing card is all that is left, it can't be told from an outage; without this rule it was tried every day for good. The same now holds for the note check (M7), because generation waits for it.
8. **Notices about given-up cards come once per day at most, and "nearly used up" once per limit,** not once a month: a second one in the same month was never announced.
9. **`server_api` without a key stops the start.** `local_agent` stays the default.

## 2026-12-22: M8a-1 build details (Claude, cheap to change)
1. **One call per card,** so one bad card can't spoil or block others. 2 choice + 1 open under 120 words, otherwise 3 + 1, as in the skill.
2. **The model writes only content.** Code adds IDs, hashes, language, commit and the `note › heading` citation. The right option is written once, so it can't differ from its copy among the options.
3. **An open question has equal points per idea.** With points in nested objects, 2 of 26 replies (runs 2 and 3) were not valid JSON; after the change, none of 44.
4. **Thinking is on.** Without it the questions more often repeated the card's own examples and definitions. It costs about twice as much.
5. **Good questions are kept when others in the reply are bad.** Only a reply with no usable question is asked for once more. A refusal is not repeated.
6. **A card that teaches nothing gets no questions,** and that isn't a failure. In the first vault sample a card with only a shell command got three questions made up from general knowledge.
7. **Sentences like "the third option is…" are removed from explanations by code.** Options are shuffled when shown, so they point at the wrong one. The prompt forbids them and code catches the common forms, not all. Before that, 2 of 112 questions had one.

## 2026-12-22: M8b-1 build details (Claude, cheap to change)
1. **"Unused" means never answered and not in today's quiz.** The reminder fires below 3 × `questions_per_day`. Questions of skipped quizzes count as unused.
2. **It is checked in the tick after the daily reminder,** once the day's sync has finished, so questions that were just pulled count. The date is kept in `sync_state`.
3. **Silent with 0 questions a day,** and for notes whose cards all wait for an open note issue: new questions wouldn't help. A note whose only questions wait for an issue isn't named either.
4. **A note without questions is named every day** until it has some or is ignored, as the plan says. The message explains how to ignore it.

## 2026-12-22: M8b-2, the agent channel
Approved by the owner in the M8 plan: two endpoints (`GET /api/agent/pending`, `POST /api/agent/grades`) with no bot-file fallback; one agent token, its hash in `sync_state`, valid until revoked or replaced; the agent writes more questions for used-up cards.

Build details (Claude, cheap to change):
1. **An undone "not an error" is remembered until the agent's report agrees** (`sync_state`, `issues_undone`). Otherwise the next sync would read the old dismissal in the report and bring it back. `issues_told` keeps what the last pull delivered, so a report from before a dismissal isn't taken for agreement with its undo.
2. **A decision only changes an issue that the report has.** An issue only the server found isn't added.
3. **When questions run out, cards with few unused questions are listed too,** enough for about 7 days. A small vault is low before any card is used up, and the reminder must always have a remedy.
4. **The graded message names only a count.** Notices stay in the database, and an ignored note's text must not.
5. **`recholl agent login` works only in a terminal,** so an agent can't run it and see the token.
6. **Reviews are dated when the grade arrives,** as with the AI's grades.
7. **Answers the AI is grading are left out of a pull, and the AI skips what the agent graded meanwhile.** One call already under way can still be paid for in vain; the first grade counts.
8. **One decision changes one issue,** the same quote in the same place first, then an overlapping one.
9. **Grades go through a file that the command deletes once sent.** In the first trial run Claude Code's permissions refused a long shell command, and the agent left a file behind that would have blocked the next run.
10. **The client uses a proxy only for https to another computer:** over plain http the proxy would see the token.
11. **A 422 reply no longer repeats the refused value** (all routes): `NaN` in it caused a 500.

## 2026-12-23: Workflow after M8 (owner approved)
Based on a check of PRs #1 to #41 and their sessions:
1. **`/milestone` replaces the pasted milestone prompt.** The template was never in this repo, so later sessions wrote prompts without it.
2. **The PR limit counts code only** (`docs/design.md` §7 changed): about 400 lines, stop at 600. Nearly every code PR was over the old limit, and almost half of the lines were tests.
3. **The last PR of a milestone marks it as done.** Seven PRs did nothing else.
4. **A draft PR opens before the review,** so CI, the report and the owner's test run at the same time.
5. **Within a milestone, a fresh session after a merge** only when the context is above 200k tokens.
6. **The owner decides in `desk.md`** (git-ignored, Ukrainian). Decisions still end up here.
7. **CI skips its heavy steps when only docs and Claude Code files change** (Claude, cheap to change). The list is in `scripts/ci_docs_only.sh`.

## 2026-12-23: The two notes without questions (owner)
The owner's agent writes questions for `Командний рядок.md` and `ENG121-English_for_Professional.md`; they are not added to `.recholl-ignore`.

## 2026-12-23: M9 plan (owner approved)
Three PRs: export and import, installing, proof. The full plan is in `docs/milestones/m9.md`.
1. **Up to $0.10 of AI calls** for the memory measurement.
2. **The `cloudflared` profile is included, off by default.** The owner will test it with a real domain.
3. **The 7-day reminder check runs on another, always-on computer,** not on the laptop. The server moves there with the new export after M9a, so the 7 days start later.

## 2026-12-23: M9a, export and import
Build details (Claude, cheap to change):
1. **Import reads only `progress.json`,** which holds every row. The `.recholl/` files are the content in use now, for reading or committing to a notes repo; stale and retired questions are only in `progress.json`, because `validate` would refuse them.
2. **The rows go through the usual migrations** in a temporary in-memory database at the archive's version, so an old archive keeps working after the tables change. A newer archive is refused.
3. **Access tokens are left out,** also as hashes, and the new server's own tokens survive an import.
4. **An import never lowers the month's AI spending:** the calls in the archive and on the server are joined, and a call in both counts once. Otherwise restoring a backup would give the budget back.
5. **Import refuses a server with answers or reviews** unless `--replace` is given. Whatever was there, also only settings, is first saved to `$DATA_DIR/exports/`; that copy is made without parsing the rows, so `--replace` can repair a damaged database.
6. **`recholl export` never overwrites a file.**
7. **A new table fails a test** until it is exported or listed as left out.
8. **Every value the server parses is checked before an import** (JSON, dates, numbers, costs ≥ 0), and an archive must have exactly the tables of its database version. Reviewer finding: SQLite alone took a cost of -100 and an archive without answers.
9. **`serve` holds a lock on the data folder** (`server.lock`), so an import refuses to run next to a server, and a second server on the same folder refuses to start.
10. **Answers to an ignored note's questions are blank in the archive,** because they may quote it. The server itself keeps them as before.

## 2026-12-23: The two notes without questions are ignored (owner)
Replaces the decision of the same day above. The owner adds `Командний рядок.md` and `ENG121-English_for_Professional.md` to `.recholl-ignore`, so their cards leave the daily reading too.

## 2026-12-23: M9b, installing
Build details (Claude, cheap to change):
1. **The README uses one deploy key, given to uid 10001,** instead of a second copy. The copy is only for people who also sync without Docker.
2. **`cloudflared` starts with `COMPOSE_PROFILES=cloudflared` in `.env`,** so the usual `docker compose up -d` includes it. It gets only its own token, not the whole `.env`.
3. **Its version is pinned** and its memory limited to 128 MB, on top of the server's 512 MB.
4. **The arm64 job isn't a required check** until the owner adds it to the ruleset.
5. **An `https://` notes repo needs no deploy key,** also in Docker. A password or token in the address is refused, because git repeats it in errors and it could allow writing.
6. **The API refuses request bodies over 1 MB,** because it reads them before checking the token and the tunnel opens it to the internet.
7. **The owner's chat ID comes from their own bot** through `scripts/chat_id.sh` (owner's request), not from a third-party bot that would see their account details.

## 2026-12-23: The timed install is repeated once (owner)
The first install from the README took 15 min 31 s, 31 s over the target. About 5 minutes went to a second folder named `recholl`, which opened the old server's data. The README now warns about it, and the owner times the install once more. The target stays 15 minutes.

## 2026-12-23: M9c, proof
Build details (Claude, cheap to change):
1. **A README warning, not a unique volume name.** A fixed or generated name in `compose.yaml` would detach the servers already running from their data.
2. **`scripts/reminder_log.py` reads an export,** so nothing new is stored or logged on the server.
3. **The memory check runs the real server with only Telegram faked,** and takes the quiz while questions are being written, which is the heaviest moment.

## 2026-12-23: M9 closes without the 7 days of reminders (owner)
The reminder already works, so the owner doesn't wait a week to merge. The item is recorded as "done except", not as met, and the target in `design.md` stays. If the owner sends an export after 7 mornings, `scripts/reminder_log.py` measures it.

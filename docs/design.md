# Recholl: design

> This is the versioned plan. Don't change it without the owner's approval (see `CLAUDE.md`). A change of scope, data model, stack or target is a PR that names the decision in `docs/decisions.md`.

## 1. Why

Notes people work hard on get forgotten. Recholl turns your own Markdown notes into a short daily routine:
1. a few cards to **read**, delivered like a feed
2. then a **mini-quiz**, mostly on other material
3. the results feed a spaced-repetition schedule

**Who it's for:** anyone with notes, but mostly university and school students.

**What makes it valuable:**
1. It adapts fully to *your* notes.
2. It's free and Open Source (MIT) and easy to self-host with one `docker compose up`.
3. It costs $0 apart from an optional cheap AI key, or $0 with a local model or a local agent.
4. It reaches you where you already are: a Telegram bot, plus a simple "Today" web page.

### User stories
1. The owner sets up the reminder time (and time zone) in the Telegram bot.
2. Every day at that time 1–3 cards arrive; the owner reads them and taps "Read it".
3. The owner starts the quiz:
   - multiple-choice questions come as buttons
   - open questions are answered as text and confirmed or edited
   - the web page offers the same flow
4. When the owner submits the quiz, the results arrive at once. Open answers are graded by AI with an explanation of what was wrong, or later by the local agent if no AI key is set.
5. At any time the owner can see results, statistics and progress, in the bot and on the web.

## 2. Scope

### MVP
- One user per instance (self-hosted) and one notes repository.
- **Source:** Markdown (Obsidian syntax), respecting `.recholl-ignore`.
- **Two interfaces over one API:** a text Telegram bot and one "Today" web page (today plus history and statistics).
- **Daily:**
  - 1–3 cards, ≤ 2 min reading in total
  - "Read it"
  - a quiz of about 10 questions (≈ 8 multiple-choice, 2 open)
  - 5–10 min in total
- **Quiz mix:** today's cards, cards due for review and new cards.
- **Missed days don't pile up:** the next day has the usual volume, and overdue cards go first.
- **Language:** quiz in the language of the note; interface in Ukrainian and English.
- **`check_note_errors`** (off by default) finds factual errors, broken code examples, typos and broken characters (PDF private-use characters):
  - the result is a report in `.recholl/reports/note-issues.md` plus a bot message
  - notes are never edited
  - fragments with open issues get no questions
- **Open-answer grading:** immediate if an AI key is set. Otherwise the reference answer is shown and the grade arrives after the next agent run.
- **Spaced repetition:** FSRS.
- **Generation modes:**
  - `local_agent` (default): the agent skill commits to `.recholl/`
  - `server_api`: the AI adapter writes to SQLite, and `generation_timing` is `batch_on_pull` or `daily`
- **Generation reminder** (`local_agent`): the bot reminds the owner when unused questions last < 3 days or a note has no questions.
- **Export:** CLI and `/export` produce `.recholl/`-format content plus progress JSON. Import restores both.
- **Sync:** `git pull` with a read-only key, with rename tracking.
- **Statistics:** in the bot and on the web.
- **Packaging:** a single Docker image.

### Later (not MVP)
- Telegram Mini App (the Today page inside Telegram)
- PDF, then OCR, images and diagrams
- multiple users and shared notes
- email, Discord and push notifications
- streaks, gamification and an activity heatmap
- export to Anki
- exam mode
- public note sets

### Non-goals
- No accounts, sign-up, multiple users or public service.
- The server never edits notes and never pushes to the notes repo (read-only).
- No notes editor.
- No PDF, scans, OCR, handwriting or images in questions in the MVP.
- No native mobile app.
- No payments, subscriptions, ads or telemetry.
- Sync only through git.

### Hard rules
- AI spending has a hard limit, $2/month by default (configurable). Once it is reached, paid calls stop and the owner is notified, never silently.
- Notes and answers go nowhere except the chosen AI provider. No analytics or telemetry.
- Keys (Telegram token, AI key, git deploy key) live only in env/secrets, never in git or logs.
- The server's git key is read-only.
- Neither the server nor the agent skill changes note files. Errors go only into the report.
- The bot answers only the owner's `chat_id`. The web page requires a token link issued by the bot.
- MIT license. No paid service is required apart from an AI key of the user's choice.
- Runs in ≤ 512 MB RAM (Raspberry Pi or the cheapest VPS).

## 3. Data model

Fields are a starting point. The final schema is decided in M4a.

| Entity | Fields | Stored in |
|---|---|---|
| **Note** | `path`, `git_blob_hash`, `content_hash`, `last_commit`, `status` (active / ignored / deleted / renamed→path), `title`, `course` (from frontmatter) | SQLite |
| **Card** | `id`, `note_path`, `heading` (heading path), `text`, `content_hash`, `words`, `sections` (IDs of the sections merged into it; first = `id`) | `.recholl/` (local_agent) or SQLite (server_api), mirrored in SQLite |
| **Question** | `id`, `card_ids`, `type` (choice / open), `prompt`, `options`, `correct`, `explanation`, `rubric`, `language`, `generated_by`, `source_commit`, `card_hashes` (to detect stale questions) | same as Card |
| **ReviewState** | `card_id`, `due`, `stability`, `difficulty`, `reps`, `lapses`, `last_review` | SQLite |
| **DailySession** | `date`, `shown_card_ids`, `read_at`, `quiz_id` | SQLite |
| **Quiz** | `id`, `date`, `question_ids`, `status` (new / in_progress / submitted) | SQLite |
| **Answer** | `quiz_id`, `question_id`, `given`, `score` (0..1, null = pending), `feedback`, `answered_at`, `graded_by` | SQLite |
| **Settings** (owner, changed in the bot) | `notify_time`, `timezone`, `cards_per_day` (default 2, range 1–3), `questions_per_day` (default 10), `language` (uk/en) | SQLite |
| **Config** (deploy-time, env) | `generation_mode` (local_agent / server_api), `generation_timing` (batch_on_pull / daily), `check_note_errors` (default off), `ai_provider`, `ai_model`, `monthly_budget` (default 2.00 USD), secrets | `.env` |
| **NoteIssue** | `note_path`, `line`, `quote`, `kind` (fact / code / typo / broken_char), `suggestion`, `status` (open / fixed / dismissed), `found_at_commit` | report in `.recholl/reports/`; statuses in SQLite |
| **AiUsage** | `date`, `purpose` (generate / grade / check), `model`, `tokens_in`, `tokens_out`, `cost` | SQLite |
| **WebToken** | `token_hash`, `created_at`, `expires_at`, `revoked` | SQLite |

**Card ID policy (default, final rule decided in M1):**
- A card's ID is derived from the note's stable identity and its heading path.
- The note's identity follows git renames: the server keeps a `note_id` and updates `path` on rename.
- Editing the text under the same heading changes `content_hash`, keeps the ID and progress, and marks the card's questions stale.

**`.recholl/` layout (v1, finalised in M2):**
- `.recholl/version` (`1`)
- `.recholl/cards/<note path without .md>.json`: one file per note, written by `recholl cards --write`
- `.recholl/questions/<note path without .md>.json`: one file per note
- `.recholl/reports/note-issues.md` plus `note-issues.json`
- `.recholl/skill/` (a copy of the agent skill)
- The JSON Schemas are in `skill/recholl/schemas/`. A question's ID is derived from its cards, type and prompt, and is never written in the file.

The export archive uses the same layout plus `progress.json`.

## 4. Stack

| Part | Choice | Status |
|---|---|---|
| Language and tooling | Python 3.12, uv | decided |
| API | FastAPI | decided |
| Bot | aiogram 3, long polling (no public IP needed) | decided |
| Storage | SQLite | decided |
| ORM and migrations | SQLModel or plain SQLAlchemy; Alembic or a simple versioned schema | **decide in M4a, with justification** |
| Markdown parsing | markdown-it-py or a hand-written heading splitter | **decide in M1, with justification** |
| Scheduler | APScheduler (time-zone aware) | decided |
| Spaced repetition | `fsrs` library | decided |
| AI adapter | own thin interface; Anthropic SDK and OpenAI-compatible (OpenAI, OpenRouter, Ollama) | decided; the default model (cheapest Haiku-class) is **decided in M3** against current docs |
| Web frontend | server-rendered HTML with HTMX or plain JS, no build step, ready to become a Mini App | **decide in M6, with justification** |
| Git | git CLI through subprocess, behind a wrapper that only allows read commands | decided |
| Packaging | Docker, docker compose; optional `cloudflared` profile for the web | decided |
| Quality | pytest, ruff; GitHub Actions CI on pull requests | decided |

Approving this design approves the dependencies above. Any other dependency needs the owner's OK.

**Runtime:** one process runs FastAPI (uvicorn), the aiogram polling loop and APScheduler on one asyncio loop. This keeps memory within 512 MB.

## 5. How it works

**Data flow**
1. The owner writes notes in Obsidian and pushes them to the **notes repo**, which is separate from this app repo.
2. The **local agent** (the `recholl` skill) runs the `recholl` CLI to split the notes into cards. It writes questions to `.recholl/`, and an error report too if that's on. Then it commits and pushes, touching only `.recholl/`.
3. The **server** runs as one Docker container. On a schedule it runs `git pull` with a read-only key. It tracks renames through `git diff --find-renames` and applies `.recholl-ignore`. Then it imports cards and questions into SQLite. In `server_api` mode it generates them itself through the AI adapter, within the budget.
4. At `notify_time` the scheduler builds the **DailySession**:
   - 1–3 cards (≤ 2 min reading): overdue cards first, then new ones
   - a quiz of about 10 questions (8 multiple-choice, 2 open) on today's cards, cards due for review and new cards
5. The **Telegram bot** sends the cards, then "Read it", then the quiz. The **Today web page**, opened through a token link from the bot, shows the same session through the same API.
6. Multiple-choice answers are graded at once. Open answers are graded by the AI adapter if there is a key and budget left. Otherwise the owner sees the reference answer, and the grade comes from the next agent run.
7. Each grade updates the card's **FSRS ReviewState**, which sets when the card comes back.
8. Statistics, history and export (`recholl export`, `/export`) all read from SQLite.

**Main parts**
- one Python package `recholl`:
  - `notes`: parser, ignore rules, cards
  - `sync`: git
  - `store`: SQLite
  - `srs`: FSRS and the daily session
  - `ai`: adapter, budget guard, prompts
  - `api`: FastAPI
  - `bot`: aiogram
  - `web`: Today page
  - `cli`
- `skill/recholl/`: the agent skill. `recholl init <notes-repo>` copies it to `.claude/skills/recholl/` and `.recholl/skill/` in the notes repo.

## 6. Note handling rules

These come from the owner's real notes in `tests/fixtures/notes/`.
- **YAML frontmatter** (`title`, `program`, `tags`, `urls`): take the title and course from it; never put it in cards.
- **Embeds** `![[…]]` are removed. A section made only of images and links produces no card; a note made only of images produces no cards.
- **Empty notes** or notes tagged `todo` produce nothing.
- **Default ignore rules**, added to `.recholl-ignore`:
  - only `*.md` files are read
  - `.obsidian/`, `.trash/`, `.git/` and `.recholl/` are always excluded
  - `.recholl-ignore` uses gitignore syntax
- **Card size:**
  - reading speed is assumed to be 200 words/min, so ≤ 400 words of cards per day
  - each card is ≤ 400 words (target 80–250): long sections are split at paragraph boundaries, never inside a code block or table, and short sibling sections are merged
- **Errors in notes** must not become "correct" answers. That is what `check_note_errors` (M7) is for.

## 7. Milestones

Every milestone has these properties:
- it is a vertical slice that ends in something the owner can run
- it changes about 400 lines of code per PR at most, not counting tests, docs and lock files (bigger work is split into `a`/`b`)
- it has a testable **Accept** list, and each item says how it is measured
- it is done when `/verify Mn` passes, the reviewer's findings are handled, and its last PR is ready with the report and `status.md` updated

The spikes (M1–M3) come first because they are the biggest risks.

### M0: Scaffolding
**Goal:** a runnable empty app with checks and CI.

**Scope:**
- uv project (Python 3.12)
- package `recholl` with a `recholl --version` CLI
- FastAPI app with `GET /health`
- ruff and pytest, with one test
- `scripts/check.sh` (ruff check, ruff format --check, pytest)
- GitHub Actions workflow on `pull_request`
- `Dockerfile` (slim, multi-stage, non-root) and `compose.yaml` with `restart: unless-stopped`
- `.env.example`
- `LICENSE` (MIT, "Recholl contributors")
- a short README stub
- fill in **Commands** in `CLAUDE.md`

**Owner can then:** run `scripts/check.sh`, and `docker compose up` followed by `curl localhost:8000/health`.

**Accept:**
- [ ] `scripts/check.sh` exits 0 locally (quote its output).
- [ ] CI runs on the PR and is **green on the PR**. "Green on the pushed branch" does not count; link the run.
- [ ] `docker compose up -d --build`, then `curl -fsS localhost:8000/health` returns 200 with `{"status":"ok"}`.
- [ ] Idle container memory is measured with `docker stats --no-stream` and recorded as the baseline. Target: < 150 MB.
- [ ] `CLAUDE.md` Commands are filled in, and each command was run once.
- [ ] `git ls-files` shows no `.env`, `.local/` or key files.

**Parallel:** sequential.

### M1: Notes → cards (spike)
**Goal:** split any vault into good, stable cards.

**Scope:**
- frontmatter parsing
- heading tree
- removal of embeds and images
- code-block- and table-aware splitting
- size rules from §6
- `.recholl-ignore` matcher with defaults
- deterministic card IDs (decide the final ID rule, see §3)
- `recholl cards <dir> [--json]`
- decide the Markdown parser

**Owner can then:** run `recholl cards tests/fixtures/notes`, or point it at their own vault, and read the cards.

**Accept:**
- [ ] `Системи числення.md` (frontmatter and `todo` tag only) → 0 cards (test).
- [ ] `Present and Past tenses.md` → only Vocabulary card(s); the image-only Grammar section → 0 cards (test).
- [ ] No card text contains frontmatter keys or `![[` (test over all fixtures).
- [ ] Every card is ≤ 400 words, and no code fence or table is split (test).
- [ ] With `.obsidian/x.md`, `a.pdf` and a `.recholl-ignore` that lists `private/`, those paths produce 0 cards (test).
- [ ] Two runs give identical card IDs. Editing a paragraph keeps the IDs and changes `content_hash` (test).
- [ ] The owner runs `recholl cards` on their real vault and records the card count, min/median/max words and time taken in the report.

**Parallel:** the parser/splitter (`notes/parse.py`, `notes/cards.py`) and the ignore matcher (`notes/ignore.py`) touch disjoint files behind `iter_notes(root) -> Iterable[Path]`.

### M2a: `.recholl/` format v1 and the validator (spike)
**Goal:** the server can trust what the owner's agent writes.

**Scope:**
- `.recholl/` format v1 (JSON schemas, `version` file)
- `recholl cards --write`
- `recholl validate [repo]`, with `--json` and `--commit <rev>`
- the read-only git wrapper (the part `--commit` needs)

**Owner can then:** run `recholl validate` on a `.recholl/` folder and read clear messages.

**Accept:**
- [ ] `recholl validate` passes on agent output for `tests/fixtures/notes`, and rejects a broken file with a clear message (tests).
- [ ] The validator rejects any question whose card is missing, ignored or stale (tests).
- [ ] The question language matches the note: English for ENG121, Ukrainian for CS101 and CS201 (validator check plus test).
- [ ] The agent's commit changes only paths under `.recholl/`. `recholl validate --commit HEAD` checks this.

**Parallel:** the validator (`recholl/format/`) ∥ the M2b skill text, once the JSON schemas are fixed.

### M2b: Agent skill, `recholl init` and the owner's check (spike)
**Goal:** the owner's agent produces good questions.

**Scope:**
- `recholl init <notes-repo>`, which installs the skill and the default `.recholl-ignore`
- `skill/recholl/SKILL.md`:
  - it uses `recholl cards --json` as its input
  - it follows the quality bar in `tests/fixtures/questions.md`
  - the question language matches the note
  - it has a choice/open ratio and writes only to `.recholl/`
- the owner's 30-question check, as a review sheet

**Owner can then:**
1. Run `recholl init` in the notes repo.
2. Ask their agent to "generate with recholl".
3. Run `recholl validate`.
4. Review the questions.

**Accept:**
- [ ] `recholl init` adds only the skill, `.recholl/version` and a missing `.recholl-ignore`; no note changes, and a changed file is never overwritten without `--force` (tests).
- [ ] The skill's output for `tests/fixtures/notes` passes `recholl validate` (test over the committed output).
- [ ] **The owner checks 30 questions from ≥ 20 real note files: ≥ 27 are correct and match the notes.** The sheet is recorded in `docs/milestones/m2b.md`.

**Parallel:** `recholl init` ∥ `skill/recholl/SKILL.md`.

### M3: AI adapter, open-answer grading, budget guard (spike)
**Goal:** cheap and correct grading that never overspends.

**Scope:**
- `ai.Adapter` interface with Anthropic and OpenAI-compatible implementations
- price table
- AiUsage logging
- budget guard: before each call, estimate the worst-case cost (input tokens plus `max_tokens`). If spent plus the estimate is over the budget, refuse and notify once.
- grading prompt with the rubric → score 0..1 plus feedback in the note's language
- `recholl grade --question … --answer …`
- choose the default model and confirm prices against the provider's docs
- a secret-redacting log filter

**Owner can then:** grade a sample answer from the CLI and see its cost.

**Accept:**
- [ ] **AI grades agree with the owner's in ≥ 8 of 10 open answers.** "Agree" means the same bucket 0 / 0.5 / 1 after rounding. The 10 answers are in `tests/fixtures/grading/` and the table goes in the report.
- [ ] With the budget at $0.01 already spent, a call raises `BudgetExceeded`, makes **0 HTTP requests** (mocked transport counter) and creates one notice (test).
- [ ] The API key never appears in captured logs or in exception text (test).
- [ ] Average tokens and cost per grading are measured over the 10 cases. The projection for 60 gradings a month is recorded and must be ≤ $0.50.

**Parallel:** after `ai/adapter.py` (the interface) is fixed, `ai/anthropic.py` ∥ `ai/openai_compat.py`.

### M4a: Storage and git sync
**Goal:** the server mirrors the notes repo safely and keeps progress through renames.

**Scope:**
- SQLite schema for §3 (decide ORM and migrations)
- git wrapper that allows only `clone`, `fetch`, `pull`, `diff`, `log`, `rev-parse`, `show` and `ls-files`, using `GIT_SSH_COMMAND` with the deploy key
- `recholl sync`:
  - pull
  - diff with `--find-renames` → update `Note.path`
  - import `.recholl/` content
  - apply ignore rules
  - mark stale questions

**Owner can then:** point `.env` at the notes repo and run `recholl sync`, which reports counts of notes, cards and questions.

**Accept:**
- [ ] In a temporary repo, a card with review history is renamed with `git mv`; after sync, the same card ID keeps `reps`, `due` and `stability` (test).
- [ ] Deleting a note sets `status=deleted` and keeps its history; restoring it brings the progress back (test).
- [ ] The git wrapper raises on `push`, `commit` and `reset` (test). No code calls `subprocess` with git outside the wrapper (grep in check.sh).
- [ ] A file added under an ignored path → 0 cards and 0 questions imported (test).
- [ ] Syncing the 20-file fixture vault takes < 10 s (timed in a test, value quoted).

**Parallel:** `store/` (schema) and `sync/git.py` (wrapper) are disjoint behind the `Store` protocol; the import step is sequential after both.

### M4b: FSRS and the daily session
**Goal:** a correct daily selection and correct scheduling.

**Scope:**
- FSRS updates from answer scores: score ≥ 0.8 → Good, 0.5 → Hard, < 0.5 → Again
- `build_day(date)`:
  - cards: overdue first, then new, capped by `cards_per_day` and 400 words
  - quiz: `questions_per_day` questions, ≈ 80/20 choice/open, from today's cards, due cards and new cards, with most questions **not** on today's cards
- exclude cards with open NoteIssues
- `recholl today --date YYYY-MM-DD`

**Owner can then:** see what tomorrow would look like.

**Accept:**
- [ ] After skipping 1 or 3 days, the next day has exactly `cards_per_day` cards and `questions_per_day` questions (if supply allows), with overdue cards first (test).
- [ ] For two identical cards, the one answered wrong is due before the one answered right (test).
- [ ] Questions on today's shown cards are ≤ 50% of the quiz; the rest are due or new (test).
- [ ] Cards with an open NoteIssue are never selected (test).
- [ ] The same date and seed always produce the same day (test).

**Parallel:** sequential.

### M5a: One process with API, bot setup and the daily reminder
**Goal:** the reminder arrives on time in Telegram.

**Scope:**
- a single entrypoint that runs uvicorn, aiogram polling and APScheduler
- an owner-only middleware that drops every update not from `OWNER_CHAT_ID`
- `/start` setup: time, time zone and language (default from Telegram `language_code`)
- `/settings`
- the daily job sends the cards with a "Read it" button
- uk/en message catalogs
- API endpoints for today, settings and stats

**Owner can then:** set 09:00 Europe/Kyiv in the bot and get the cards then.

**Accept:**
- [ ] An update from a non-owner chat gets no reply and no state change (test).
- [ ] With a frozen clock, the job fires at `notify_time` in the configured time zone within ± 1 min, including across a DST change (test).
- [ ] Every message key exists in both `uk` and `en` (test).
- [ ] Idle memory of the full process in Docker (`docker stats`) is ≤ 512 MB. Target ≤ 200 MB; the value is quoted.
- [ ] The token never appears in logs (reuses the M3 log filter test).

**Parallel:** after the API schemas are fixed, `bot/` ∥ `api/` routes.

### M5b: Quiz in the bot
**Goal:** the full daily flow in Telegram.

**Scope:**
- quiz start button
- choice questions as inline buttons
- open questions answered by text, with Confirm/Edit
- submit → results:
  - with an AI key: graded with feedback
  - without: reference answer and "pending"
- FSRS update
- `/stats` (cards learned, accuracy, due today, streak-free summary)

**Owner can then:** do the whole day in Telegram.

**Accept:**
- [ ] A scripted test with a mocked Bot API completes a 10-question quiz; the Answer rows match the choices (test).
- [ ] An open answer can be edited before confirming; only the confirmed text is stored (test).
- [ ] Without an AI key, open answers show the reference answer and stay `score=null`, with no AI call (test).
- [ ] `/stats` numbers equal `GET /api/stats` (test).

**Parallel:** sequential (it builds on the M5a bot).

### M6: Today web page
**Goal:** the same day in the browser, ready to become a Mini App later.

**Scope:**
- `/web` in the bot issues a link with a token. The token is random and stored hashed; it lasts 30 days and is revocable with `/web revoke`.
- the Today page: cards → Read it → quiz → results
- history and statistics
- uk/en
- no build step; decide HTMX vs plain JS
- no Telegram-specific assumptions, so it can later be a Mini App

**Owner can then:** open the link on a phone and do the day there.

**Accept:**
- [ ] A missing, wrong, expired or revoked token → 401 on the page and the API (tests).
- [ ] A quiz started in the bot and finished on the web → one Quiz, one Answer per question, and identical stats in `/stats` and on the page (test).
- [ ] Initial page weight is ≤ 100 KB (measured with curl, sum of assets).
- [ ] Usable at 360 px width (a screenshot in the report).

**Parallel:** `web/templates` and static files ∥ `api/web_auth.py` behind the fixed quiz API.

### M7: Note-error checking
**Goal:** find errors in notes without ever changing them.

**Scope:**
- the `check_note_errors` switch
- an error-check section in the skill and a server prompt through the adapter
- `.recholl/reports/note-issues.md` (file, line, quote, suggestion) plus `note-issues.json`
- import into NoteIssue
- a bot message listing the issues, with "not an error" and "fixed" buttons
- generation and selection skip fragments with open issues
- `scripts/eval_note_errors.py`, which scores a report against the answer key below

**Owner can then:** turn the switch on, read the report, and dismiss false alarms in the bot.

**Accept:**
- [ ] On `tests/fixtures/notes-with-errors/`, **≥ 7 of the 8 known errors are found with ≤ 2 false positives**, scored by `scripts/eval_note_errors.py`. This is measured once through the server adapter and once through the skill, and both are recorded.
- [ ] With the switch off, a full sync and generation creates 0 AiUsage rows with `purpose=check` (test).
- [ ] After a check, `git status` of the notes repo shows no changes outside `.recholl/` (test).
- [ ] A question whose card has an open issue is never selected, and is selected again after "not an error" (test).

**Known-errors answer key.** Lines are in `tests/fixtures/notes-with-errors/`.

| # | Error | File:line |
|---|---|---|
| 1 | "Linus Torvald" (should be Torvalds) | `Системи контролю версій.md:27` |
| 2 | `st = [1, 2]`, then `lst.append` (undefined variable) | `Списки.md:160` |
| 3 | `reverse()` output shown as `2, 1, 3]` | `Списки.md:194` |
| 4 | negative index written `1` instead of `-1` | `Списки.md:87` |
| 5 | lost `*` (repetition operator) | `Списки.md:90` |
| 6 | broken private-use characters instead of `—` / `)` | `Списки.md:19, 50, 111, 168` (any one counts) |
| 7 | unclosed quote `'banana` | `Списки.md:55` |
| 8 | "завжде" (typo of "завжди") | `Списки.md:169` |

**False positive:** a finding on a line that is unchanged in the `diff` between `notes-with-errors/` and the fixed copies in `notes/`. Findings on other changed lines (for example `Списки.md:12`, `263`, or `Системи контролю версій.md:23, 32, 39`) are neither hits nor false positives.

**Parallel:** after the report JSON schema is fixed, the skill section (`skill/`) ∥ the server checker and import (`recholl/check/`).

### M8a: `server_api` generation
**Goal:** the server can generate questions by itself, cheaply.

**Scope:**
- the generation prompt through the adapter, using the same JSON format and validator as M2
- `generation_timing`: `batch_on_pull` or `daily`
- only new or stale cards are generated
- results go to SQLite
- budget-aware: stop when the budget is reached, with one notice

**Owner can then:** set `GENERATION_MODE=server_api` and get questions without the agent.

**Accept:**
- [ ] Server output for `tests/fixtures/notes` passes the M2 validator (test, with a recorded response fixture).
- [ ] The projected monthly cost for the owner's vault is ≤ $2 with daily updates and grading included. It is computed from measured tokens × prices, and the table goes in the report.
- [ ] When the budget is reached, the owner gets exactly one bot notice and the adapter makes no further calls that month (test).
- [ ] Unchanged cards are not regenerated on the next pull: 0 calls (test).

**Parallel:** sequential.

### M8b: Supply reminder and deferred grading
**Goal:** `local_agent` mode stays fed and grades arrive without a key.

**Scope:**
- the supply check after each sync and daily:
  - if unused questions will last < 3 days at `questions_per_day`, or a non-ignored note has cards but no questions, send "run generation" (at most once a day)
- deferred grading: the agent fetches pending open answers and posts grades. The default mechanism is an authenticated API endpoint, with a bot file as fallback; **decide in M8b**.

**Owner can then:** get the reminder, run the agent, and see pending grades filled in.

**Accept:**
- [ ] The reminder fires when supply is < 3 days, fires when a note without questions appears, and stays silent otherwise (3 tests).
- [ ] It is sent at most once a day (test).
- [ ] Pending answers graded by the agent update Answer and ReviewState and show in stats (test).

**Parallel:** the supply reminder (`srs/supply.py`, `bot/`) ∥ deferred grading (`api/agent.py`, `skill/`).

### M9: Export and restore, packaging, README
**Goal:** anyone can install it in 15 minutes and move it safely.

**Scope:**
- `recholl export` and `/export`: an archive with `.recholl/`-format content plus `progress.json`
- `recholl import`
- README quickstart (BotFather, `chat_id`, deploy key, `.env`, `docker compose up`)
- arm64 image build
- optional `cloudflared` compose profile
- an end-to-end check of every "Done means" item in §8

**Owner can then:** install from scratch and back up or migrate the server.

**Accept:**
- [ ] Export → a fresh container → import gives identical stats, due dates and content (JSON diff is empty, test).
- [ ] **≤ 15 min from `git clone` to the first Telegram reminder by following the README.** The owner times this on a clean machine and records the time.
- [ ] `docker buildx build --platform linux/arm64` succeeds.
- [ ] Peak memory during sync, generation and the quiz is ≤ 512 MB (`docker stats`, value quoted).
- [ ] **For 7 days in a row the reminder arrives at the configured time ± 1 min.** A script over the server's reminder log shows the 7 timestamps.
- [ ] Every item in §8 is ticked with evidence, or written as "done except …".

**Parallel:** export/import (`recholl/export/`) ∥ README and packaging.

## 8. Done means (from the plan)

| # | Item | Measured in |
|---|---|---|
| 1 | The local agent generates via the skill and commits; after `git pull` the questions show up in the quiz | M2b, M4a, M5b; end to end in M9 |
| 2 | A skipped day brings the usual volume, not double | M4b |
| 3 | In `local_agent` mode, the bot asks for generation when supply is < 3 days or a note has no questions | M8b |
| 4 | Export restored on a clean server brings back content and progress | M9 |
| 5 | ≤ 15 min from clone to the first reminder with `docker compose up` | M9 |
| 6 | The reminder is on time (± 1 min) for 7 days | M5a (clock test), M9 (soak) |
| 7 | ≥ 27 of 30 generated questions correct on ≥ 20 real files | M2b (agent), M8a (server, re-check) |
| 8 | AI grading matches the owner in ≥ 8 of 10 | M3 |
| 9 | A rename or move keeps progress | M4a |
| 10 | `.recholl-ignore` content never reaches cards or questions | M1, M2a, M4a |
| 11 | Error check: ≥ 7 of 8 known errors, ≤ 2 false positives; off → no extra AI calls | M7 |
| 12 | The same quiz in the bot and the browser, with the same stats | M6 |
| 13 | A wrong card comes back sooner than a right one | M4b |
| 14 | ≤ $2 a month; after the limit no paid calls, and the owner is told | M3 (guard), M8a (projection and notice) |

## 9. Consistency pass

| Accept item | Needs | Provided by |
|---|---|---|
| M0 CI green on the PR | GitHub repo, `gh auth`, Actions enabled | owner (manual steps), M0 |
| M1 ignore rules | default ignore list and the fixture vault | §6, `tests/fixtures/notes` |
| M2b 30-question check | ≥ 20 real note files, the owner's time, an agent | owner; M1 `recholl cards --json` |
| M2a language check | note language detection | M1 (frontmatter and text), M2 |
| M3 8/10 grading | AI key in `.env`, 10 owner-graded answers | owner; `tests/fixtures/grading/` (M3) |
| M3 budget guard | price table, AiUsage table | M3 (AiUsage stored in SQLite from M4a; M3 uses an in-memory store behind the same interface) |
| M4a rename | Note identity, git wrapper, ReviewState | M4a; ReviewState fields written by M4b, seeded directly in the test |
| M4b skipped day | `cards_per_day=2`, `questions_per_day=10` defaults | §3 Settings |
| M4b open-issue exclusion | NoteIssue table | M4a schema (rows created by M7) |
| M5a reminder | bot token, `OWNER_CHAT_ID`, Settings | owner; M4a store |
| M5a/M9 ≤ 512 MB | single process | §4 runtime |
| M5b immediate grading | adapter and budget | M3 |
| M6 shared quiz | quiz API | M5a/M5b |
| M7 ≥ 7/8 | answer key and fixtures | §7 M7 table, `tests/fixtures/notes-with-errors` |
| M8a ≤ $2 | measured tokens per card (generation) and per grading | M3 (grading), M8a (generation) |
| M8b < 3 days | `questions_per_day`, unused-question count | §3, M4b |
| M9 7-day soak | deployed server, reminder log | owner; M5a logs each send with a timestamp |

**Number checks:**
- **Daily volume:** 2 cards ≤ 400 words is about 2 min of reading at 200 words/min, which fits "≤ 2 min". Ten questions take about 3–8 min, so the day is about 5–10 min. Consistent.
- **Grading cost:** 2 open answers/day × 30 = 60 gradings/month. M3 caps their projection at ≤ $0.50, which leaves ≥ $1.50 for `server_api` generation and checks within $2.
- **Supply:** < 3 days means fewer than 3 × `questions_per_day` = 30 unused questions.
- **Timing:** ± 1 min reminder: APScheduler `misfire_grace_time` ≥ 60 s; compose `restart: unless-stopped`.

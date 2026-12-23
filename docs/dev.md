# Development notes

Setup steps and gotchas. Add a lesson here the same day something breaks.

## Setup
- Tools: `uv` (it installs Python 3.12), `docker` with the compose plugin, `git`, `gh` (authenticated with `gh auth login`).
- `uv sync`, then `cp .env.example .env` and fill in the keys.
- Commands: see `CLAUDE.md` → Commands.
- Port in use (another session or the container)? Dev server: add `--port 8001`; compose: set `RECHOLL_PORT` in `.env` and use `docker compose -p <name>`.
- `scripts/preflight.sh` runs at the start of every Claude session and reports the repo state; run it by hand at any time.

## Test data
- `tests/fixtures/notes/`: the owner's real sample notes (fixed).
- `tests/fixtures/notes-with-errors/`: the same notes with known errors. The answer key is in `docs/design.md` §M7. Never "fix" these files.
- `tests/fixtures/questions.md`: the quality bar for generated questions.

## Running with the AI key
- The app doesn't read `.env` itself (compose passes it in). For the CLI use `uv run --env-file .env recholl grade --question tests/fixtures/grading/cases.json --id list-slice --answer "…"`.
- `scripts/grade_eval.py` (M3 measurement) is run the same way and spends cents.
- `scripts/eval_note_errors.py --server` (M7 measurement) costs under a cent; `--report <file>` scores a report for free. Results vary between runs: record every run in `docs/milestones/m7.md`.
- `scripts/eval_generation.py <notes> --out <folder>` (M8a measurement) writes real generated questions next to their cards; about $0.0012 a card. For your own notes use a folder under `.local/`, because the sheet holds their text. `--skip <earlier run folders>` leaves out cards those runs used. Record every run in `docs/milestones/m8a.md`.
- `scripts/skill_check_run.sh` measures the skill half of M7 in a fresh Claude Code session (your plan, about 90 s).
- The database upgrades itself at the start and can't go back to an older version of the code. To be able to return, copy `$DATA_DIR/recholl.sqlite3*` first.
- Spending is kept in `$DATA_DIR/recholl.sqlite3` (default `./data/`), so the monthly limit holds across runs. To look: `sqlite3 data/recholl.sqlite3 'select * from ai_usage'`.

## Notes repo (M4a)
The server reads your notes repo with its own key, which can only read. Do this once.

**1. Make the key** in `.local/` (git and Docker both ignore that folder; no passphrase, because the server runs unattended). Run it from the project folder:
```
mkdir -p .local
ssh-keygen -t ed25519 -N '' -f .local/recholl-notes-key
```
This makes two files: `.local/recholl-notes-key` (private: never share it, never paste it into a chat or an issue) and `.local/recholl-notes-key.pub` (public: this one goes to GitHub). If the private key was ever shared, make a new one and replace the deploy key on GitHub.

**2. Give GitHub the public key, read-only.** Open the notes repo on GitHub → **Settings** → **Deploy keys** → **Add deploy key**:
- Title: `recholl-server`
- Key: the single line in `.local/recholl-notes-key.pub` (`cat .local/recholl-notes-key.pub`)
- **Leave "Allow write access" unticked.**

**3. Point `.env` at the repo and the private key** (absolute path):
```
NOTES_REPO_URL=git@github.com:<you>/<notes>.git
NOTES_DEPLOY_KEY_PATH=/home/<you>/<path to recholl>/.local/recholl-notes-key
```
Leave `NOTES_DIR` empty: the checkout goes to `data/notes/`.

**4. First sync:**
```
uv run --env-file .env recholl sync
```
The first run clones the repo; later runs pull. Expect one line like `commit=… notes: active=… cards=… questions=… stale=… problems=… time=…s`. Lines starting with `problem:` name questions your agent should regenerate (`recholl validate` in the notes repo shows the same).

**If it fails:**
- `Permission denied (publickey)`: the key isn't added on GitHub.
- `Repository not found`: the URL has a typo, or the key was added to another repo.
- `NOTES_DEPLOY_KEY_PATH is not set`: sync refuses an ssh URL without its key. It never falls back to your own ssh keys, which can usually push.
- `Host key verification failed`: GitHub's host key changed since the first contact (kept in `data/known_hosts`). Check GitHub's published keys before you delete that file.

**Docker:** the container user (uid 10001) must own its own copy of the key. Compose can't change a secret's owner outside Swarm, and ssh refuses a key that others can read:
```
sudo install -o 10001 -g 10001 -m 400 .local/recholl-notes-key .local/recholl-notes-key.docker
```
Then set `NOTES_DEPLOY_KEY_DOCKER_PATH=/home/<you>/<path to recholl>/.local/recholl-notes-key.docker` in `.env` and run `docker compose run --rm recholl recholl sync`. The original stays yours, for syncing from the host. If you only use Docker, one key is enough: the README gives the original itself to uid 10001.

## Telegram bot (M5a)
1. In Telegram, open **@BotFather**, send `/newbot` and follow the questions. It gives you a token.
2. Open your new bot and press **Start**: a bot can't message you first.
3. Put the token in `.env` as `TELEGRAM_BOT_TOKEN`. With no server running on this bot, run `scripts/chat_id.sh`: it asks Telegram who wrote to the bot and prints your `OWNER_CHAT_ID`. Put it in `.env` too. Don't paste them into a chat or an issue. If the token leaks, send `/revoke` to @BotFather.

Only one running process can poll with a token, so don't start the bot in two sessions at once.

## Running the server (M5a)
- Docker: `docker compose up -d --build`, then `docker compose logs -f recholl`. Without Docker: `uv run --env-file .env recholl serve`.
- In the bot send `/start`. The reminder goes out at your time; the server pulls the notes just before.
- To try it now, pick a time a few minutes ahead: a time already past today starts tomorrow.
- Never run `docker compose config` or `docker inspect` where someone can see the output: both print the secrets from `.env`.
- To work on the API alone: `uv run uvicorn recholl.api.app:app --reload`.

## Trying the quiz (M5b)
1. `docker compose up -d --build`. With a new data volume, send `/start` and pick a time a few minutes ahead.
2. When the cards arrive, tap "Read it", then "Start quiz".
3. Answer a few questions and double-tap one. Run `docker compose restart`, then carry on from the same question.
4. On an open question: type, tap Edit, type again, tap Confirm.
5. Submit. The choice results arrive at once, the grades a few seconds later. Then send `/stats`.

Open answers are graded only with `AI_API_KEY` set (about $0.0001 each). Spending: see "Running with the AI key".

## The Today page (M6)
1. Set `WEB_BASE_URL` in `.env` to the address your phone will open (default `http://127.0.0.1:8000`, which only works on the server itself).
2. compose binds `127.0.0.1` only and M6 adds no tunnel. To reach it from another device, put your own reverse proxy (HTTPS) or VPN in front, or from a laptop: `ssh -L 8000:127.0.0.1:8000 <server>`, then open the link there.
   - **Tailscale (what the owner uses):** enable Serve for the tailnet once (the link `tailscale serve` prints), then `tailscale serve --bg 8000` and `WEB_BASE_URL=https://<machine>.<tailnet>.ts.net`. Only devices in your tailnet can open it (HTTPS on 443; port 80 is untouched). Check with `tailscale serve status`; turn off with `tailscale serve --https=443 off` (or `tailscale serve reset`). Never use `tailscale funnel`: it makes the page public.
3. In the bot send `/web`. Open the link: it logs the browser in for 30 days. `/web revoke` turns off every link and logged-in browser at once.
4. With HTTPS in `WEB_BASE_URL` the cookie is marked Secure. Behind a proxy, the proxy's address must equal `WEB_BASE_URL`, or posts from the page are refused as cross-site (403).
5. Page weight: `RECHOLL_TOKEN=<token> scripts/page_weight.sh http://127.0.0.1:8000` (limit 100 KB). The test `tests/test_web_page.py` checks the same.
6. For a 360 px screenshot: `chromium --headless --window-size=360,900 --virtual-time-budget=8000 --screenshot=out.png "http://127.0.0.1:8000/login#<token>"` (the login page sets the cookie, then goes to Today).

## The page on your own domain (Cloudflare Tunnel, M9)
Optional and off by default. It opens the Today page to the internet at your address, without open ports on your router. Only someone with a `/web` link or a token gets in, but anyone can reach the login page, and Cloudflare decrypts the traffic on its side, so it can technically read your cards and answers. For your own devices only, Tailscale (above) is the safer choice. You need a Cloudflare account and a domain on it.
1. In the Cloudflare dashboard create a tunnel of type **Cloudflared**. It shows an install command; copy only the long token from it. The token is a secret: whoever has it can run your tunnel.
2. Add a public hostname to the tunnel, for example `recholl.example.com`, with the service **HTTP** `recholl:8000`. That is the container's name and port, so `RECHOLL_PORT` doesn't matter here.
3. In `.env`:
   ```
   COMPOSE_PROFILES=cloudflared
   CLOUDFLARE_TUNNEL_TOKEN=<the token>
   WEB_BASE_URL=https://recholl.example.com
   ```
4. `docker compose up -d`, then `docker compose logs cloudflared`: it should say `Registered tunnel connection`.
5. Send `/web` to the bot and open the link on your phone with Wi-Fi off.

To turn it off: `docker compose stop cloudflared`, then remove `COMPOSE_PROFILES` and correct `WEB_BASE_URL`. The version is pinned in `compose.yaml`; it takes up to 128 MB on top of the server's 512 MB.

## Your agent as the grader (M8b)
Lets the agent in your notes repo grade open answers without an AI key, take over "not an error" decisions and write more questions where they run out.
1. Update both sides: `uv tool install --reinstall <recholl checkout>`, then `recholl init --force <notes repo>` and commit the skill files. `--force` overwrites your own edits to the skill.
2. Send `/agent` to the bot. On the computer with your notes run `recholl agent login` in your own terminal and paste the address and the token. Then delete the message.
3. Tell the agent "generate with recholl" (questions, decisions and grades) or "grade my recholl answers" (grades only).
- The address is `WEB_BASE_URL`. Plain http to another computer isn't encrypted: use it only inside a VPN.
- The token is saved in `~/.config/recholl/agent.json`, readable by you only. `/agent revoke` turns it off; `/agent` again replaces it.
- By hand: `recholl agent pull <notes repo>` prints what waits.

## Backup and moving to another computer (M9)
**Back up:** send `/export` to the bot, or on the server (this one doesn't go through Telegram):
```
docker compose exec -T recholl recholl export - > new.part && mv new.part recholl-$(date +%F).zip
```
The `.part` step matters: with `> backup.zip` alone, the shell empties an older backup of that name even when the export then fails. The file holds the text of your notes, so keep it private. `.recholl/` in it is the content, `progress.json` is everything (import reads only that). It has no `.env`, keys or access tokens.

**Move to another computer:**
1. On the old one, update and rebuild (`git pull && docker compose build`), because an older version has no `export`. Then stop the server and export, so no answer is lost in between:
   ```
   docker compose stop recholl
   docker compose run --rm -T recholl recholl export - > new.part && mv new.part recholl-move.zip
   ```
   Go on only if it said `exported … bytes`. Keep the old server stopped: two servers with one bot token break each other.
2. On the new one: clone this repo and copy over `recholl-move.zip`, `.env` and `.local/recholl-notes-key`. Make the Docker copy of the key again ("Notes repo", Docker) and correct the two key paths and `WEB_BASE_URL` in `.env`. If you installed by the README, there is one key and it belongs to uid 10001: copy it with `sudo`, then run `sudo chown 10001:10001 .local/recholl-notes-key` on the new computer. The path in `.env` stays the same.
3. Import before the first start:
   ```
   docker compose build
   docker compose run --rm -T recholl recholl import - < recholl-move.zip
   docker compose up -d
   ```
4. Send `/stats` to the bot: the numbers are the old ones. Then send `/web` and `/agent` again, because old links and tokens don't work there.
5. When that works, run `docker compose down` on the old computer. Its data volume stays until you remove it.

**Restore on the same server:** `docker compose stop recholl`, the import command with `--replace`, then `docker compose up -d`. Import refuses to run next to a running server.

- Import refuses a server that already has progress; `--replace` overwrites it. Whatever was there is first saved to `exports/` in the data folder, and importing that file undoes it.
- The month's AI spending is never lowered by an import.
- An archive from an older Recholl works; one from a newer version asks you to update first.

## Proving a milestone (M9)
**Reminder times:** send `/export` to the bot, then `uv run python scripts/reminder_log.py <file>.zip`. It prints when each of the last 7 reminders went out and how late it was. The time in the archive is the one set now; after a change use `--at HH:MM`. `--until <date>` checks the 7 days up to that date.

**Measuring memory:** `scripts/memory_check.py` runs the real server, notes repo and AI provider in a container of its own, with a made-up Telegram, and prints the peak for each stage. It takes one to two minutes; `CARDS=20` writes more questions (over 3 minutes). It never touches your data. **Paid:** about a cent, at most $0.05 a run, and your server's monthly limit doesn't count it.
```
docker build -t recholl:check .
( set -a; . ./.env; set +a
docker run --rm --init --memory 512m -v "$PWD/scripts/memory_check.py:/memory_check.py:ro" \
  -v "$NOTES_DEPLOY_KEY_DOCKER_PATH:/key:ro" -e NOTES_DEPLOY_KEY_PATH=/key -e NOTES_REPO_URL \
  -e AI_PROVIDER -e AI_MODEL -e AI_API_KEY -e AI_BASE_URL -e AI_PRICE_IN_PER_MTOK \
  -e AI_PRICE_OUT_PER_MTOK -e AI_MONTHLY_BUDGET_USD=0.05 -e CARDS \
  recholl:check python /memory_check.py )
```
The path in `NOTES_DEPLOY_KEY_DOCKER_PATH` must be absolute here. The brackets keep the secrets out of your shell.

## Gotchas
- **Two clones in folders with the same name share one data volume,** because compose names the project after the folder. The owner's timed install opened the old server's data and lost about 5 minutes. Use another folder name, or `COMPOSE_PROJECT_NAME` in `.env` (`-p <name>` works only if every command has it).
- **Stacked PRs: merging one puts it into its base branch, not into `main`.** GitHub moves the next PR's base to `main` only when the merged branch is deleted. M5b's #24 to #28 were all "merged", but only #23 reached `main`. After each merge, delete the branch and check that the next PR says "into `main`"; at the end, check `git diff origin/main <last branch>` is empty.
- **`pytest -q` hides the summary line** (`addopts` already has `-q`, so it becomes `-qq`): a grep for "failed" finds nothing even when tests fail. Check the exit code (`uv run pytest … && echo ok`) or use `scripts/check.sh`.
- **SQLite: switching to WAL doesn't wait for other connections** (`busy_timeout` doesn't apply), so two processes opening a new database together got "database is locked" (a flaky `test_two_processes_opening_a_new_database_together`). `SqliteStore._set_wal` retries for up to 5 s; the test now repeats 20 times.
- **A local test repo owned by another user is refused** by git (`detected dubious ownership`), e.g. a host folder mounted into the container (uid 10001). Real remotes (ssh/https) aren't affected; for a local check, copy the repo into the volume and `chown` it to 10001.
- **Tests must not write `./data/`.** `tests/conftest.py` points `DATA_DIR` at a temp folder for every test (autouse). A CLI test once created `data/recholl.sqlite3` in the checkout before that fixture existed.
- **`main` is protected** (ruleset `protect main`): no direct pushes, force-pushes or deletion; merge only through a PR whose `check` and `docker-build` CI jobs pass. If a CI job is renamed, update the ruleset in the same PR, or every PR waits for a check that no longer exists.
- **ruff formats Python code blocks inside Markdown.** `pyproject.toml` limits ruff to Python files (`include`) and also excludes `tests/fixtures/`. Never remove either, or `ruff format .` would rewrite `docs/design.md` and the owner's notes.
- **File names are compared in Unicode NFC.** macOS stores names decomposed (NFD), so `й.md` can be two different byte strings. `notes/ignore.py` and card IDs normalise paths to NFC; do the same anywhere a note path is compared or hashed.

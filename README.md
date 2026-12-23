# Recholl

Recholl turns your Markdown (Obsidian) notes into a short daily routine: read 1–3 cards, then take a ~10-question quiz. Spaced repetition (FSRS) decides what comes back and when. It is self-hosted, for one person, and reaches you through a Telegram bot and a "Today" web page.

- **Your notes stay yours.** The server reads your notes repo with a read-only key and never changes it. Cards, quizzes and answers travel through Telegram, because the bot lives there. Beyond that they go only to the AI provider you choose, if any. No telemetry.
- **It can't overspend.** AI is optional, with a hard monthly limit ($2 by default).
- **It is small.** One Docker container, at most 512 MB of memory, on amd64 or arm64 (a Raspberry Pi works).

## Quick start
The goal is 15 minutes. You need Linux with [Docker](https://docs.docker.com/engine/install/) (with the compose plugin), git and curl, a Telegram account, and your notes in a GitHub repo. If your user isn't in the `docker` group, put `sudo` before each `docker` command. Use a computer that is always on: the reminder can't come from one that sleeps.

**1. Get Recholl.** Has this computer ever had a Recholl? Docker keeps the data under the folder's name, even after the folder is deleted, so a second `recholl` folder would open the old data. Then add a new name to the clone command (`git clone … recholl-2`) and use `cd recholl-2`. If the old one still runs, also set another `RECHOLL_PORT` in `.env`.
```sh
git clone https://github.com/viacheslav-davydenko-26-kse/recholl.git
cd recholl
cp .env.example .env && chmod 600 .env
```

**2. Make a bot.** In Telegram:
- Send `/newbot` to **@BotFather** and follow the questions. It gives you a token.
- Open your new bot and press **Start**. It stays silent for now, but a bot can't write to you before that, and step 4 needs this message.

**3. Make a read-only key for your notes**
```sh
mkdir -p .local
ssh-keygen -t ed25519 -N '' -f .local/recholl-notes-key
cat .local/recholl-notes-key.pub
sudo chown 10001:10001 .local/recholl-notes-key   # the user inside the container
```
On GitHub open your notes repo → **Settings** → **Deploy keys** → **Add deploy key**. Paste the line that `cat` printed and leave "Allow write access" **unticked**.

**4. Fill in `.env`.** Two values in its first block:
```
TELEGRAM_BOT_TOKEN=<from @BotFather>
NOTES_REPO_URL=git@github.com:<you>/<notes>.git
```
Then ask your own bot for your numeric ID:
```sh
scripts/chat_id.sh
```
It prints a line like `OWNER_CHAT_ID=123456789   (Your name)`. Put the number into `.env`. If it shows several people, take the line with your name: the bot will answer only that one.

**5. Start it and read the notes**
```sh
docker compose up -d --build
docker compose exec recholl recholl sync
```
The last command should print a line like `commit=… notes: active=56 cards=224 …`. If it doesn't, see "If something fails".

**6. Set the time.** Send `/start` to your bot. For a first try, type a time about five minutes from now (like `14:35`), then pick your time zone and language. Nothing is saved until the bot says "All set." At that minute your first cards arrive; a time that has already passed starts tomorrow. Change the time later with `/settings`.

## Questions for the quiz
Cards arrive right away, but a quiz needs questions. Choose who writes them:

- **Your own AI agent (default, no API key).** On the computer where you edit your notes, with [uv](https://docs.astral.sh/uv/) installed:
  ```sh
  uv tool install git+https://github.com/viacheslav-davydenko-26-kse/recholl.git
  recholl init <notes repo>
  ```
  Open the notes repo in Claude Code, say "generate with recholl", then commit and push. The server picks the questions up before the next reminder.
- **The server.** Set `AI_API_KEY` and `GENERATION_MODE=server_api` in `.env`, then run `docker compose up -d`. It costs about $0.0012 a card and writes after each daily reminder, so the first quiz comes the next day.

With `AI_API_KEY` set, the AI also grades your open answers. Without it you see the reference answer, or your agent can grade them (`docs/dev.md` → "Your agent as the grader").

To keep notes out, list them in `.recholl-ignore` in the notes repo (the same syntax as `.gitignore`).

## Everyday use
| Send to the bot | What it does |
|---|---|
| `/settings` | time, time zone, language, cards and questions a day |
| `/stats` | your progress |
| `/web` | a link to the Today page; for your phone see `docs/dev.md` → "The Today page" |
| `/issues` | possible errors in your notes (off by default: `CHECK_NOTE_ERRORS`) |
| `/export` | a backup file of everything, with the text of all your notes, sent through Telegram |

- **Update:** `git pull && docker compose up -d --build`. Send `/export` first: the database can't go back to an older version.
- **Stop:** `docker compose down`. Your progress stays in a Docker volume; adding `-v` deletes it.
- **Restore or move to another computer:** `docs/dev.md` → "Backup and moving to another computer".

## If something fails
Look at `docker compose logs recholl` first.

| What you see | What to do |
|---|---|
| `Load key …: Permission denied` | The `chown` in step 3 was skipped |
| `Permission denied (publickey)` | The key isn't added on GitHub (step 3) |
| `Repository not found` | `NOTES_REPO_URL` has a typo, or the key was added to another repo |
| `permission denied` with `docker.sock` | Put `sudo` before the `docker` command |
| `bind source path does not exist` | The key file from step 3 is missing, or `NOTES_DEPLOY_KEY_DOCKER_PATH` points elsewhere |
| The container keeps restarting | A value in `.env` is wrong. The log says which; `Unauthorized` means the bot token |
| The bot is silent | `OWNER_CHAT_ID` isn't your ID (stop the server, press Start in the bot, run `scripts/chat_id.sh`), or another server uses the same bot token |
| A new install already has old settings or progress | An earlier Recholl was in a folder of the same name, and Docker reused its data. Run `docker compose down`, rename the new folder and start again. Don't add `-v`: that deletes the old data. If you still use the old server, run `docker compose up -d` in its folder, then check `/settings` and `/stats` in its bot: the new one may have changed them |
| `port is already allocated` or `address already in use` | Set another `RECHOLL_PORT` in `.env` |

After a change in `.env` run `docker compose up -d`.

## Development
`uv sync`, then `scripts/check.sh` (lint and tests). `docs/design.md` says what and why, `docs/dev.md` has the setup and gotchas, `docs/status.md` the current state.

## License
MIT, see `LICENSE`.

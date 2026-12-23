#!/usr/bin/env bash
# Prints the numeric ID of whoever wrote to your new bot, for OWNER_CHAT_ID in .env.
# Asks only Telegram, with the token already in .env. Run it before the server's first start:
# a running server takes the messages itself. The token is never printed.
set -euo pipefail
cd "$(dirname "$0")/.."
api=${TELEGRAM_API:-https://api.telegram.org}

token=$(sed -n 's/^TELEGRAM_BOT_TOKEN=//p' "${ENV_FILE:-.env}" | tr -d "\"' \r")
if [[ ! $token =~ ^[0-9]+:[A-Za-z0-9_-]+$ ]]; then
    echo "Put the token from @BotFather into TELEGRAM_BOT_TOKEN in .env first." >&2
    exit 1
fi
# The address goes through stdin, so the token isn't visible in the process list.
reply=$(curl -sS -m 15 -K - <<<"url = \"$api/bot$token/getUpdates\"") || exit 1
case $reply in
    *'"ok":true'*) ;;
    *'"error_code":401'* | *'"error_code":404'*)
        echo "Telegram doesn't know this token. Copy it from @BotFather again." >&2
        exit 1
        ;;
    *'"error_code":409'*)
        echo "A server is already running with this bot. Stop it first." >&2
        exit 1
        ;;
    *)
        echo "Telegram gave an unexpected answer. Try again in a minute." >&2
        exit 1
        ;;
esac
# "chat" of a private chat only: a group's ID is negative and wouldn't be accepted.
found=$(grep -oE '"chat":\{"id":[0-9]+,"first_name":"[^"]*"' <<<"$reply" | sort -u |
    sed -E 's/.*"id":([0-9]+),"first_name":"([^"]*)"/OWNER_CHAT_ID=\1   (\2)/') || true
if [ -z "$found" ]; then
    echo "No messages yet. Open your bot in Telegram, press Start, then run this again." >&2
    exit 1
fi
# %b shows names that Telegram sends as \u0456. Anyone can write to a bot, so other escapes and
# control characters in a name are dropped.
printf '%b\n' "$(sed -E 's/\\[^u]//g; s/\\u00[01][0-9a-fA-F]//g' <<<"$found")" | tr -d '\000-\010\013-\037\177'

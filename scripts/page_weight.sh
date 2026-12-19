#!/usr/bin/env bash
# M6 Accept 3: the initial weight of each web page (the HTML plus every /static file it loads,
# including the JS modules those import), measured with curl on a running server.
# Usage: RECHOLL_TOKEN=<token from /web> scripts/page_weight.sh [base URL]
# Starts nothing. Exits 1 if any page is over 100 KB (102400 bytes) or a request fails.
# The token goes to curl on stdin, so it shows up in neither the process list nor the output.
set -euo pipefail
BASE="${1:-http://127.0.0.1:8000}"
LIMIT=102400
: "${RECHOLL_TOKEN:?set RECHOLL_TOKEN to a token the bot issued with /web}"

get() { # print the body of $1; fail on any status but 200
    printf 'header = "Cookie: recholl_token=%s"\n' "$RECHOLL_TOKEN" \
        | curl --silent --show-error --fail --config - "$BASE$1"
}
size() { get "$1" | wc -c | tr -d ' '; }
refs() { grep -oE '(src|href)="/static/[^"]+"' | sed -E 's/^[a-z]+="//; s/"$//'; }
imports() { grep -oE 'from +"\./[^"]+"' | sed -E 's/^from +"\.\//\/static\//; s/"$//'; }

status=0
for page in /login /today /history; do
    html="$(get "$page")"
    declare -A seen=()
    queue=($(printf '%s' "$html" | refs))
    total=$(printf '%s' "$html" | wc -c | tr -d ' ')
    printf '%-24s %7d\n' "$page" "$total"
    while ((${#queue[@]})); do
        url="${queue[0]}"
        queue=("${queue[@]:1}")
        [[ -n "${seen[$url]:-}" ]] && continue
        seen[$url]=1
        bytes=$(size "$url")
        printf '  %-22s %7d\n' "$url" "$bytes"
        total=$((total + bytes))
        if [[ "$url" == *.js ]]; then
            queue+=($(get "$url" | imports || true))
        fi
    done
    unset seen
    verdict=ok
    if ((total > LIMIT)); then verdict="OVER $LIMIT"; status=1; fi
    printf '%-24s %7d  %s\n\n' "$page total" "$total" "$verdict"
done
exit "$status"

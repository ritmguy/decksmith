#!/usr/bin/env bash
# preview.sh -- a FROZEN preview of the working tree for paid turns, on :8812.
#
#   scripts/preview.sh          build the copy, take fresh data backups, serve
#   scripts/preview.sh stop     kill it and delete the copies
#
# Why it exists: UI and behaviour changes are tried on a preview before Chris
# deploys (memory: preview-before-deploy). His own turns on his own decks find
# what screenshots can't -- the Bo1 wishboard gap (brew.md D53) came from nine
# such turns on 2026-10-16. Every preview until 2026-11-05 was assembled by
# hand in a session scratchpad and went stale as the tree moved; this script
# rebuilds from the tree each run instead.
#
# Safety:
# - Code is COPIED (decksmith/ web/ sql/ docs/ scripts/) and served from the
#   copy, so editing the tree doesn't change a running preview.
# - Data is `sqlite3 .backup` copies of corpus.sqlite and users/chris.sqlite,
#   never a `cp` of a live WAL database, plus session.key so the browser's
#   cookie still signs you in. Every turn, brew, handoff and Apply writes to
#   the COPY; the live app (:8811) is untouched.
# - The AI keys come from Doppler through the running `web` container, and are
#   never printed. `.env`'s key is stale on purpose (HANDOFF, 2026-11-05).
set -euo pipefail

REPO=/home/chris/Projects/decksmith
DIR="${XDG_CACHE_HOME:-$HOME/.cache}/decksmith-preview"
PORT=8812

# The one rm -rf in this file runs only on a path that ends in our own name.
[[ "$DIR" == */decksmith-preview ]] || { echo "refusing: odd preview dir $DIR" >&2; exit 1; }

stop() {
  if [[ -f "$DIR/serve.pid" ]]; then
    kill "$(cat "$DIR/serve.pid")" 2>/dev/null || true
  fi
  rm -rf "$DIR"
  echo "Preview stopped; copies deleted ($DIR)."
}

if [[ "${1:-}" == "stop" ]]; then stop; exit 0; fi

if curl -s -o /dev/null http://127.0.0.1:$PORT/ 2>/dev/null; then
  echo "Something already answers on :$PORT -- run '$0 stop' first." >&2
  exit 1
fi

rm -rf "$DIR"
mkdir -p "$DIR/app" "$DIR/db/users"

echo "Building the UI from the tree..."
(cd "$REPO" && ./build-npm.sh run build -- --outDir /repo/web/dist-preview >/dev/null)
cp -r "$REPO"/decksmith "$REPO"/web "$REPO"/sql "$REPO"/docs "$REPO"/scripts "$DIR/app/"
rm -rf "$DIR/app/web/dist" "$DIR/app/web/dist-preview"
mv "$REPO/web/dist-preview" "$DIR/app/web/dist"

echo "Backing up the data..."
sqlite3 "$REPO/data/db/corpus.sqlite" ".backup '$DIR/db/corpus.sqlite'"
sqlite3 "$REPO/data/db/users/chris.sqlite" ".backup '$DIR/db/users/chris.sqlite'"
cp "$REPO/data/db/session.key" "$DIR/db/"

echo "Starting on :$PORT with the AI keys from Doppler..."
cd "$DIR/app"
set -a
. "$REPO/.env"
eval "$(docker compose -f "$REPO/compose.yaml" exec -T web doppler secrets download --no-file --format env)"
set +a
DECKSMITH_DB_DIR="$DIR/db" nohup "$REPO/.venv/bin/python" -m decksmith serve 0.0.0.0 $PORT \
  > "$DIR/serve.log" 2>&1 &
echo "$!" > "$DIR/serve.pid"
sleep 4
if curl -s -o /dev/null -w "%{http_code}" http://127.0.0.1:$PORT/ | grep -q 200; then
  echo "Preview up: http://100.91.187.87:$PORT  (PID $(cat "$DIR/serve.pid"); log $DIR/serve.log)"
  echo "When you're done: $0 stop"
else
  echo "No answer yet on :$PORT -- see $DIR/serve.log"
fi

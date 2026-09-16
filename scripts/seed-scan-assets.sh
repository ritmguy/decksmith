#!/bin/sh
# Seed the card scanner's browser assets into data/scan/.
#
# WHY THIS EXISTS: the app's standing rule is that the BROWSER makes zero
# external requests, so tesseract.js, its WASM core and the English model are
# served from this host at /scan. They are not in the image (D1) -- 9 files
# that change never have the corpus's lifecycle, not the code's, and baking
# them in would add 9.5MB to every `docker compose build web`. So, like the
# corpus, they are fetched ONCE by the operator and then live on the data
# mount. Without them `scan: false` reaches every API payload and the UI shows
# no camera affordance at all -- which is correct, and also why a clean deploy
# that skipped this step looks like the feature was never built.
#
#   ./scripts/seed-scan-assets.sh          # into ./data/scan
#   DEST=/data/scan ./scripts/seed-scan-assets.sh
#
# 23MB on disk, 9.5MB on the wire: `worker.min.js` feature-detects and
# downloads exactly ONE of the three cores. All three are seeded because only
# the phone knows which it needs, and a missing one is a 404 mid-scan.
set -e
cd "$(dirname "$0")/.."
DEST="${DEST:-data/scan}"
VER="${TESSERACT_VERSION:-7.0.0}"          # pinned: an unpinned core and a
CORE_VER="${TESSERACT_CORE_VERSION:-7.0.0}" # pinned worker is a silent mismatch
CDN="https://cdn.jsdelivr.net/npm"

mkdir -p "$DEST"
fetch() {  # url, filename
    if [ -s "$DEST/$2" ]; then echo "  have  $2"; return; fi
    echo "  get   $2"
    curl -fsSL "$1" -o "$DEST/$2.part"
    mv "$DEST/$2.part" "$DEST/$2"
}

fetch "$CDN/tesseract.js@$VER/dist/tesseract.min.js"  tesseract.min.js
fetch "$CDN/tesseract.js@$VER/dist/worker.min.js"     worker.min.js
# LSTM cores only: the worker is created with oem 1, so the legacy engine is
# never asked for and its ~14MB of extra core is dead weight.
for c in simd-lstm relaxedsimd-lstm lstm; do
    fetch "$CDN/tesseract.js-core@$CORE_VER/tesseract-core-$c.wasm.js" "tesseract-core-$c.wasm.js"
    fetch "$CDN/tesseract.js-core@$CORE_VER/tesseract-core-$c.wasm"    "tesseract-core-$c.wasm"
done
fetch "https://cdn.jsdelivr.net/npm/@tesseract.js-data/eng@1.0.0/4.0.0_best_int/eng.traineddata.gz" eng.traineddata.gz

echo
echo "  $DEST:"
ls -1 "$DEST" | sed 's/^/    /'
echo
# `restart`, not `up -d`: the /scan mount is decided once, at app import, by
# whether this directory exists -- and `up -d` leaves an unchanged container
# running. /api/meta sits behind the sign-in since 2026-09-15, so the check
# needs a session cookie or it only ever answers 401.
echo "  Now:  docker compose restart web"
echo "  Then: SESSION=\$(.venv/bin/python scripts/session_cookie.py <your name>)"
echo "        curl -s -b \"ws_session=\$SESSION\" localhost:8811/api/meta"
echo "  Expect \"scan\": true."

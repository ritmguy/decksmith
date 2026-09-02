"""Pass 2: fetch the candidate decks. RESEARCH, not production.

Resumable: every deck is cached as its own JSON file, so an interruption costs
only the deck in flight. Polite: 1.5s between requests (Archidekt tells the
community roughly 40-80/min is fine; this is 40), with backoff on failure.

Stores the RAW payload. Deciding what counts as a maindeck card is analysis,
and analysis gets re-run; re-fetching 1,500 decks to change a filter would be
the kind of thing that makes a measurement not worth repeating.
"""
import json, os, sys, time, urllib.request

H = {"User-Agent": "decksmith-research/0.1 (personal deck analysis)"}
INDEX, CACHE = sys.argv[1], sys.argv[2]
LO, HI, DELAY = 98, 115, 1.5
os.makedirs(CACHE, exist_ok=True)

rows = json.load(open(INDEX))
want = [r for r in rows if r["size"] and LO <= r["size"] <= HI]
todo = [r for r in want if not os.path.exists(os.path.join(CACHE, "%d.json" % r["id"]))]
print("  candidates %d, already cached %d, to fetch %d (~%.0f min)"
      % (len(want), len(want) - len(todo), len(todo), len(todo) * DELAY / 60), flush=True)

ok = fail = 0
for i, r in enumerate(todo, 1):
    url = "https://www.archidekt.com/api/decks/%d/" % r["id"]
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers=H)
            body = urllib.request.urlopen(req, timeout=60).read()
            open(os.path.join(CACHE, "%d.json" % r["id"]), "wb").write(body)
            ok += 1
            break
        except Exception as e:
            if attempt == 2:
                fail += 1
                print("    FAIL %d: %s %s" % (r["id"], type(e).__name__, str(e)[:70]), flush=True)
            else:
                time.sleep(4 * (attempt + 1))
    if i % 100 == 0:
        print("    %d/%d  ok=%d fail=%d" % (i, len(todo), ok, fail), flush=True)
    time.sleep(DELAY)
print("  done: ok=%d fail=%d cached=%d" % (ok, fail, len(os.listdir(CACHE))), flush=True)

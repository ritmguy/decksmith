"""Pass 1: index every reachable recent Commander deck. Search pages only.

RESEARCH, not production. The point of a separate index pass is that the
search payload carries `size` and `id` for free, so the expensive per-deck
fetch can be aimed at plausible decks instead of spent on the ~78% of recent
Archidekt Commander decks that are empty drafts.

`count` reports 1000 and lies; paging runs to 60 pages of 60.
"""
import json, sys, time, urllib.request
from collections import Counter

H = {"User-Agent": "decksmith-research/0.1 (personal deck analysis)"}
OUT = sys.argv[1]
DELAY = 1.3

def get(u, tries=3):
    for i in range(tries):
        try:
            req = urllib.request.Request(u, headers=H)
            return json.loads(urllib.request.urlopen(req, timeout=45).read())
        except Exception as e:
            if i == tries - 1:
                raise
            time.sleep(3 * (i + 1))

rows, page = [], 1
while True:
    s = get("https://www.archidekt.com/api/decks/v3/"
            "?formats=3&orderBy=-createdAt&page=%d" % page)
    res = s.get("results") or []
    for d in res:
        rows.append({"id": d["id"], "size": d.get("size"), "name": d.get("name"),
                     "createdAt": d.get("createdAt"), "edhBracket": d.get("edhBracket")})
    if not s.get("next") or not res:
        break
    page += 1
    time.sleep(DELAY)

json.dump(rows, open(OUT, "w"))
sizes = [r["size"] or 0 for r in rows]
print("  pages: %d   decks indexed: %d" % (page, len(rows)))
print("  size distribution:")
for lo, hi in ((0, 0), (1, 49), (50, 89), (90, 97), (98, 101), (102, 115), (116, 10**6)):
    n = sum(1 for s in sizes if lo <= s <= hi)
    print("    %4d-%-6s %5d  (%4.1f%%)" % (lo, hi if hi < 10**6 else "+", n, n/len(rows)*100))
print("  edhBracket set on: %d (%s)" % (
    sum(1 for r in rows if r["edhBracket"]),
    dict(Counter(r["edhBracket"] for r in rows if r["edhBracket"]))))
print("  candidates (size 98-115): %d" % sum(1 for s in sizes if 98 <= s <= 115))

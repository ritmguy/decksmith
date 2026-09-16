"""Resolve an OCR'd card title against the real card vocabulary.

**Read the NAME, not the art.** Perceptual hashing of card art was measured and
killed: a realistically framed handheld photo lands **84 bits** from its own
card while the nearest *different* card sits **62** away, so the distributions
overlap and the matcher returns a wrong card with no signal that it did. A
hash that is 40% wrong is simply wrong -- there is nothing to correct it
against. An OCR string that is 40% wrong is being matched into a CLOSED set of
37,471 real names, where `"j Archfiend of Ifnir S"` has exactly one plausible
reading.

Nothing but a string crosses the wire, so the server needs no image library and
`advisor.Provider` is untouched. All the imaging -- rectification, the title
band, local contrast, OCR -- happens in the browser.

**This module refuses rather than guesses**, the same posture as
`MIN_DECKS = 25` returning `reliable: False`. `SCAN_MAX_SCORE` was swept over
150 bench cards and 22 known-garbage strings: at 0.30 the worst good read
scores 0.336 and the best garbage scores 0.333, so the distributions touch and
there is no threshold that admits the last card without admitting noise.
Keeping 0.30 costs one card and buys **zero wrong answers**.
"""
from __future__ import annotations

import os
import re
import sqlite3
import unicodedata
from collections import Counter
from pathlib import Path

from . import db, names
from .names import _NOT_PLAYABLE, _NP_Q

# Swept on 150 bench cards, 30 per frame era. Anywhere in 0.20-0.40 gave zero
# wrong answers on the original 8-card sample; the 150-card bench put the worst
# real read at 0.336 against the best garbage at 0.333. Do not move it -- the
# fix for old frames is better OCR, not looser matching.
SCAN_MAX_SCORE = 0.30

# Charged against the unexplained remainder when a name is found INSIDE a
# longer query, so a short real name cannot hide in a long mangled read.
# Swept over the stored bench reads:
#     0.20/0.40 -> 113 accepted, 111 correct, 2 WRONG
#     0.50      -> 111 accepted, 111 correct, 0 wrong   <- here
#     0.65      -> 110 accepted, 110 correct, 0 wrong
# Past 0.50 real reads start falling off for nothing.
PARTIAL_PENALTY = 0.50

# A rejected read is not a dead end: the picker offers the top few as taps.
# Measured on the hardest set (1993/1997 rejects that produced any text): the
# correct card is the top hit 3/26, and in the top 3 6/26. **Top 5 is identical
# to top 3**, so three is the entire benefit and a longer list is just more to
# read.
SCAN_PICK_MAX = 3

# The longest a query gets before matching. The partial-match slide below
# grows with the query's length, and the query is whatever a phone's OCR made
# of the frame. Measured 2026-09-15, old vs capped on the same machine: a
# 280-character garbage read **13.0s -> 0.8s**, a 60-character one 2.7s ->
# 0.8s, the bench's worst real read (79 characters) 5.1s -> 2.0s, the bench
# median 125 -> 109ms. The route ran on the event loop, so one long read froze
# every other request for everyone (a 5ms `GET /api/meta` took 2.57s).
#
# Forty loses nothing real: 5 of the 37k playable names normalise longer, and
# all five are Un-cards legal nowhere. Five of the 150 bench reads are longer,
# and the bench still accepts 111 with 0 wrong after the cap.
SCAN_MAX_QUERY = 40


def normalise(s: str) -> str:
    """NFKD -> ASCII, lowercase, letters / apostrophe / space only.

    Tesseract emits accents and punctuation the vocabulary does not use, and a
    single stray comma in `"March of Wretched Sorrow ,"` would otherwise cost
    an edit.
    """
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", re.sub(r"[^a-z' ]", " ", s.lower())).strip()


def _bigrams(s: str) -> list[str]:
    s = f" {s} "
    return [s[i:i + 2] for i in range(len(s) - 1)]


def _lev(a: str, b: str) -> int:
    if a == b:
        return 0
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


class Vocabulary:
    """Every name a title bar can show, with a bigram index over it.

    `keys` is `(normalised, name, oracle_id)`; one card contributes two entries
    when it is a split card, because **the title bar shows one face, not
    `A // B`**. 37,471 playable names become 40,536 keys.
    """

    __slots__ = ("keys", "index", "names")

    def __init__(self, keys: list[tuple[str, str, str]]):
        self.keys = keys
        self.names = len({k[1] for k in keys})
        self.index: dict[str, list[int]] = {}
        for i, (k, _, _) in enumerate(keys):
            for b in set(_bigrams(k)):
                self.index.setdefault(b, []).append(i)


# Keyed on `names.corpus_stamp`. It was keyed on `COUNT(*) FROM card`, which
# is right about WHEN names change but cost ~18ms on every call -- measured
# 2026-09-15, the whole price of a cached lookup, paid on each of the several
# attempts a second the phone makes.
_VOCAB: tuple[tuple, Vocabulary] | None = None


def vocabulary(conn: sqlite3.Connection) -> Vocabulary:
    """Build (and cache) the closed set of names a scan is matched into.

    **Tokens, double-faced tokens and emblems are excluded**, the same
    `_NOT_PLAYABLE` exclusion `metagame._name_index()` makes and for the same
    reason: a token carries its creature's name, so the corpus holds two rows
    called "Tarmogoyf" and the token's carries the wrong type line, mana value,
    legality and price. 1,078 such rows, and 655 names that exist ONLY as a
    token -- "Treasure", "Clue", "Goblin" -- which a scan must never return.
    """
    global _VOCAB
    stamp = names.corpus_stamp(conn)
    if _VOCAB and _VOCAB[0] == stamp:
        return _VOCAB[1]
    keys: list[tuple[str, str, str]] = []
    # A name several cards share -- the six Unstable variants of "Sly Spy" --
    # must resolve to the same one every time, and to the SAME one a pasted
    # list gets. This was `MIN(oracle_id)`, which put `Pick Your Poison` on
    # its Mystery Booster playtest twin, legal nowhere; `names.index` breaks
    # the tie on legality (S14a).
    idx = names.index(conn)
    rows = conn.execute(
        f"""SELECT DISTINCT name FROM card
            WHERE layout NOT IN ({_NP_Q})""", _NOT_PLAYABLE).fetchall()
    for (name,) in rows:
        oid = idx[names._key(name)]
        keys.append((normalise(name), name, oid))
        if " // " in name:
            keys.append((normalise(name.split(" // ")[0]), name, oid))
    v = Vocabulary(keys)
    _VOCAB = (stamp, v)
    return v


def _variants(q: str) -> list[str]:
    """The query, plus versions with stray edge tokens dropped.

    Leading and trailing junk was the DOMINANT error mode on real cards -- the
    title band clips frame artefacts at its edges, so reads came back as
    `'q Scalding Tarn'`, `'h i Scalding Tarn'`, `'Fracture Y'`,
    `'Archfiend of Ifnir SZ'`. Measured effect: 0.235 -> 0.0, 0.2 -> 0.0,
    0.143 -> 0.0. Adding variants can only lower the best score, and
    `Ad Nauseam` still resolves exactly because the untrimmed query is scored
    too.
    """
    out = [q]
    t = q.split()
    if len(t) > 1:
        if len(t[0]) <= 2:
            out.append(" ".join(t[1:]))
        if len(t[-1]) <= 2:
            out.append(" ".join(t[:-1]))
        if len(t) > 2 and len(t[0]) <= 2 and len(t[-1]) <= 2:
            out.append(" ".join(t[1:-1]))
        if len(t) > 2 and len(t[0]) <= 2 and len(t[1]) <= 2:
            out.append(" ".join(t[2:]))
    return [v for v in dict.fromkeys(out) if len(v) >= 3]


def resolve_name(conn: sqlite3.Connection, text: str,
                 top: int = SCAN_PICK_MAX) -> list[tuple[float, str, str]]:
    """`(score, oracle_id, name)` for the best readings of an OCR string,
    lowest score first. Empty when there is nothing to go on.

    A score of 0.0 is an exact match; `SCAN_MAX_SCORE` is the line above which
    the caller must refuse.
    """
    vocab = vocabulary(conn)
    full = normalise(text)[:SCAN_MAX_QUERY].strip()
    best: dict[str, tuple[float, int, str, str]] = {}
    for v in _variants(full):
        # The penalty is charged against what OCR ACTUALLY SAW, not against a
        # trimmed variant. Stripping edge tokens shortens the query, which
        # shrank the remainder penalty, which let a short name win: a real read
        # "AN Ripool Warrior, BR Ye" (truth *Whirlpool Warrior*) resolved to
        # the card *Warrior* at 0.294 -- under threshold, so silently wrong.
        # This is the one bug an offline re-sweep hid and only a full re-run
        # caught.
        for hit in _score_one(vocab, v, top, len(full)):
            if hit[2] not in best or hit < best[hit[2]]:
                best[hit[2]] = hit
    return [(round(s, 3), oid, name)
            for s, _d, name, oid in sorted(best.values())[:top]]


def _score_one(vocab: Vocabulary, q: str, top: int,
               qlen: int) -> list[tuple[float, int, str, str]]:
    """One query variant against the vocabulary -> `(score, dist, name, oid)`.

    `dist` is kept only so the sort is the probe's sort exactly; it is not part
    of the public answer.
    """
    if len(q) < 3:
        return []
    hits: Counter[int] = Counter()
    qb = set(_bigrams(q))
    for b in qb:
        for i in vocab.index.get(b, ()):
            hits[i] += 1
    # Bigram Jaccard prefilter, then true edit distance on a short list. Not an
    # optimisation but the design: 40,536 Levenshtein calls per scan does not
    # fit in a frame budget, and the phone gets several attempts a second.
    # The "20-38ms per resolve" once written here was not true of the shipped
    # code: re-measured 2026-09-15 over the 150 bench reads, the median was
    # ~100ms and the worst 5s before the cap, 2s after. See `SCAN_MAX_QUERY`.
    cand = []
    for i, c in hits.most_common(400):
        k = vocab.keys[i][0]
        cand.append((c / (len(qb) + len(set(_bigrams(k))) - c), i))
    cand.sort(reverse=True)
    out = []
    for _, i in cand[:120]:
        k, name, oid = vocab.keys[i]
        d = _lev(q, k)
        whole = d / max(len(q), len(k))
        # A real read came back "ECoUNtenSPe tin my, BJ ua" -- the NAME was
        # found, and marble texture to its right pushed the whole-string ratio
        # to 0.571, past the reject threshold. Whole-string distance cannot
        # tell "the name is mangled" from "there is junk after it". Sliding the
        # name over the query separates them: 0.571 -> 0.336.
        part = whole
        if len(q) > len(k) + 2:
            for st in range(0, len(q) - len(k) + 1):
                pd = _lev(q[st:st + len(k)], k)
                if pd < part * len(k):
                    part = pd / len(k)
            part += PARTIAL_PENALTY * (1 - len(k) / max(len(q), qlen or len(q)))
        out.append((min(whole, part), d, name, oid))
    out.sort()
    seen, res = set(), []
    for hit in out:
        if hit[2] in seen:
            continue
        seen.add(hit[2])
        res.append(hit)
        if len(res) == top:
            break
    return res


# ------------------------------------------------------------------ assets

# tesseract.js, its WASM core and the English model, served from THIS host.
# The browser makes zero external requests by design and the scanner must not
# be the first thing to break that rule, so a CDN is out.
#
# They live beside the corpus rather than inside the image (D1): 9.5MB of
# never-changing blob has the corpus's lifecycle and none of the code's, and
# `docker compose build web` already runs after every frontend edit -- baking
# them in would add 9.5MB to each of those builds forever.
ASSET_DIR = Path(os.environ.get("DECKSMITH_SCAN_ASSETS",
                                db.DB_DIR.parent / "scan"))

# What a browser actually fetched, measured rather than guessed -- the first
# estimate was ~4MB and the real figure is 9.5MB:
#
#   tesseract.min.js  63KB · worker.min.js  111KB · a core  3.9MB JS + 2.9MB
#   wasm · eng.traineddata.gz  2.9MB          = 9.5MB, cached after first load
#
# **All three LSTM cores are required, though only one is ever downloaded.**
# `worker.min.js` feature-detects and asks for the relaxed-SIMD, SIMD or plain
# build depending on the device; this rig was only ever exercised on the SIMD
# path, so shipping that one alone would leave `assets_ready()` reporting true
# on a host where an older phone gets a 404 and a scanner that never starts.
# Legacy (non-LSTM) cores are genuinely unused -- the worker is created with
# oem 1, LSTM only.
_CORES = ("tesseract-core-simd-lstm", "tesseract-core-relaxedsimd-lstm",
          "tesseract-core-lstm")
ASSETS = ("tesseract.min.js", "worker.min.js", "eng.traineddata.gz",
          *(f"{c}.wasm.js" for c in _CORES), *(f"{c}.wasm" for c in _CORES))


def assets_ready() -> bool:
    """Whether the scanner can run at all.

    The `advisor.available()` posture: false here means the UI renders no
    scan affordance whatsoever. A camera button that opens a page whose OCR
    never loads is worse than no button -- it reads as broken rather than as
    unavailable.
    """
    return all((ASSET_DIR / a).is_file() for a in ASSETS)


def missing_assets() -> list[str]:
    """Which files are absent, so a deploy can be told what to seed."""
    return [a for a in ASSETS if not (ASSET_DIR / a).is_file()]

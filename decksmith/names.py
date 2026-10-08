"""Card name -> oracle_id. The ONE resolver.

**Why this module exists.** Three paths turned a typed name into a card and
each had its own rules, so the same line meant different cards depending on
where it was pasted:

  * `metagame._name_index` -- exact names, front/back aliases, English
    `printed_name`, exact names beating aliases. The good one.
  * `edit.resolve_entries` -- a plain `dict()` over `card` (LAST row of a
    duplicated name wins) plus FRONT faces only: no back faces, no `A/B`, no
    printed names, no accent folding. This is the paste import, the deck
    update and the LLM builder's draft check.
  * `manabox.import_csv` -- a `dict()` over EVERY row of `card`, tokens and
    art cards included, and a linear scan of the whole corpus per unmatched
    row for the front face.

And the good one still let an ambiguous alias through: `setdefault` gave a key
to whichever card claimed it first, so `Fire` resolved to `Start // Fire`
rather than refusing to choose between it and `Fire // Ice`.

**The rules, in order** (`plans/sweep-fixes.md` S14, S14a):

1. **Exact names.** A name held by several playable cards resolves to the one
   with the MOST `legal` legality rows, then the lowest oracle_id. Measured
   2026-09-15: 15 exact names are held by more than one playable card. Eleven
   are Un-card variants legal nowhere, where any choice is as good as another;
   four are a real card shadowed by a Mystery Booster playtest card that is
   `not_legal` everywhere -- `Pick Your Poison`, `Red Herring`, `Fast //
   Furious`, `Unquenchable Fury`. The tournament index had Pick Your Poison on
   the PLAYTEST card (616 slots in 332 decks), and the scanner's
   `MIN(oracle_id)` chose it too; once the audit reads legality (S2) that is a
   false ILLEGAL_CARD in every deck that plays it.
2. **Face aliases fill gaps only** -- each face of `A // B` (and `// C`), and
   `A/B`. A key two different cards claim is DROPPED, not given to the first.
3. **English `printed_name`** (MTGO's names for Universes Beyond cards), with
   the same face splitting, also gap-filling and also dropped when ambiguous.
4. **Folded keys last**: `’` -> `'`, diacritics stripped (`Nazgul` finds
   `Nazgûl`). A folded key never displaces an existing one.

`_NOT_PLAYABLE` layouts never enter the index at all -- a token carries its
creature's name; see the comment on `_NOT_PLAYABLE` for the cost of forgetting.
Nor do RETIRED cards (`card.retired_at`, sql/015): a card Scryfall no longer
carries is not one anybody can play. Arena's rebalanced `A-` cards were all
reverted on 2026-09-22, so a retired `A-X` resolves to `X` (rule 1b) -- what
Scryfall did to its own decklists -- and the 53 slots in 37 of Arena
Championship 12's Historic decks that named one heal through `reresolve`.
"""
from __future__ import annotations

import re
import sqlite3
import unicodedata

from . import db

# Layouts that are not playable cards and must never claim a card's name.
# A token prints under its creature's name, so the corpus holds two rows called
# "Tarmogoyf" -- the card and a Lhurgoyf token from `tm3c`. 87 token names
# collide with a real card this way.
#
# `front_card` joined them 2026-09-06, found the same way and costing the same
# kind of damage: the 291 Jumpstart theme dividers ("Airbending", "Artifacts",
# "Pym Particles") are type_line `Card`, priceless, and 21 of their names
# collide with a real card. **22 tournament decks had 65 maindeck slots
# resolved to a divider**, all of them the Marvel sorcery `Pym Particles`
# shadowed by its own Jumpstart front card. Two orders of magnitude smaller
# than the token find (2,881 slots / 761 decks) and exactly the same bug.
#
# **`art_series`, `planar`, `scheme` and `vanguard` joined 2026-09-12**, found
# from the other end: the deck editor's ADD box offered `Sol Ring // Sol Ring`,
# type_line `Card // Card`, with a button next to it. `magnitude._SKIP_LAYOUTS`
# had already worked out that art_series duplicates 2,243 real names and planar
# collides on 2 -- and fixed it LOCALLY, so the knowledge sat in one module
# while `_name_index`, the scanner and the editor all stayed exposed. This is
# that fix promoted to where it belongs.
#
# Verified safe before widening: 2,657 names leave the index and **not one has
# a mana cost**. Every type_line is `Card // Card` (2,243), `Vanguard` (107),
# `Scheme`/`Ongoing Scheme` (102), `Phenomenon` (21) or `Plane — X`. No real
# deck card is lost, which is the only question that mattered.
#
# Moved here from `metagame` 2026-09-15 with the resolver; `metagame` re-exports
# both names, so every existing import keeps working.
_NOT_PLAYABLE = ("token", "double_faced_token", "emblem", "front_card",
                 "art_series", "planar", "scheme", "vanguard")
_NP_Q = ",".join("?" * len(_NOT_PLAYABLE))

_SLASHES = re.compile(r"\s*/{1,2}\s*")


def fold(s: str) -> str:
    """Lowercase, typographic apostrophes straightened, diacritics stripped.

    Lists written on a phone arrive with `’`, and lists typed on a US keyboard
    arrive without the `û` in `Nazgûl` -- 94 playable names carry a diacritic.
    `Æ` is spelled out because NFKD does not decompose it and old cards still
    print it.
    """
    s = (s or "").replace("’", "'").replace("‘", "'").replace("꞉", ":")
    s = s.replace("Æ", "Ae").replace("æ", "ae")
    s = unicodedata.normalize("NFKD", s)
    return "".join(ch for ch in s if not unicodedata.combining(ch)).lower()


def _key(name: str) -> str:
    return " ".join((name or "").split()).lower()


def _faces(low: str) -> list[str]:
    """The alias keys a joined name offers: each face, and `a/b`."""
    if " // " not in low:
        return []
    parts = [p.strip() for p in low.split(" // ")]
    return [*parts, "/".join(parts)]


def rebalance_original(name: str | None) -> str | None:
    """'A-Cauldron Familiar' -> 'Cauldron Familiar'; None for a name that is
    not an Arena rebalance. A double-faced rebalance is prefixed on EVERY face
    ('A-Binding Geist // A-Spectral Binding'): 13 of the 216 were, and
    stripping only the first prefix leaves a name no card has."""
    faces = (name or "").split(" // ")
    if not all(f.startswith("A-") for f in faces):
        return None
    return " // ".join(f[2:] for f in faces)


def _retired_clause(conn: sqlite3.Connection, alias: str = "") -> str:
    """`AND <alias>retired_at IS NULL` where the column exists. The web app
    opens the corpus read-only and only `ingest` migrates, so a corpus from
    before sql/015 must still build an index (it simply has no retired cards)."""
    # The column list of whichever `card` an unqualified name reaches -- the
    # corpus is `main` for ingest and attached as `corpus` everywhere else.
    cols = {d[0] for d in conn.execute("SELECT * FROM card LIMIT 0").description}
    return f" AND {alias}retired_at IS NULL" if "retired_at" in cols else ""


def _build(conn: sqlite3.Connection) -> dict[str, str]:
    live = _retired_clause(conn)
    legal = dict(conn.execute(
        """SELECT oracle_id, COUNT(*) FROM legality
           WHERE status = 'legal' GROUP BY oracle_id"""))
    # Pass 1: exact names, with the S14a tie-break for a name several playable
    # cards share. Sorted so the winner is the first row seen per name.
    rows = sorted(
        conn.execute(f"""SELECT name, oracle_id, type_line FROM card
                         WHERE layout NOT IN ({_NP_Q}){live}""", _NOT_PLAYABLE),
        key=lambda r: (_key(r[0]), -legal.get(r[1], 0), r[1]))
    idx: dict[str, str] = {}
    for name, oid, _ in rows:
        idx.setdefault(_key(name), oid)

    # Pass 1b: a retired Arena rebalance names the card it was reverted to.
    # Gap-filling like every alias, and it cannot shadow a real card: no
    # playable card's name starts with "A-", and the retired one just left.
    if live:
        for (name,) in conn.execute(
                f"""SELECT name FROM card WHERE retired_at IS NOT NULL
                     AND name LIKE 'A-%' AND layout NOT IN ({_NP_Q})""", _NOT_PLAYABLE):
            orig = rebalance_original(name)
            k = _key(name)
            if orig and k not in idx and _key(orig) in idx:
                idx[k] = idx[_key(orig)]

    def fill(claims: dict[str, set[str]]) -> None:
        # Gap-filling only, and a key more than one card claims is refused:
        # handing it to the first claimant is the `Fire` -> `Start // Fire` bug.
        for k, oids in claims.items():
            if k not in idx and len(oids) == 1:
                idx[k] = next(iter(oids))

    # Pass 2: faces of real joined names. Built from the CHOSEN card for each
    # exact name, so `Fast // Furious`'s playtest twin does not make `fast`
    # look ambiguous.
    claims: dict[str, set[str]] = {}
    for name, _, tl in rows:
        low = _key(name)
        # Reversible "Card // Card" printings are not cards. `art_series` is
        # already excluded by layout; this stays for any layout that is not.
        if (tl or "").lower().startswith("card //"):
            continue
        for k in _faces(low):
            claims.setdefault(k, set()).add(idx[low])
    fill(claims)

    # Pass 3: MTGO's own names. ENGLISH ONLY -- 2,358 of the 2,626 printed
    # names are Spanish, Japanese, French or Italian printings of ordinary
    # cards, and indexing those would invent matches.
    claims = {}
    for pname, oid in conn.execute(
            f"""SELECT DISTINCT p.printed_name, p.oracle_id FROM printing p
                JOIN card c ON c.oracle_id = p.oracle_id
                WHERE p.printed_name IS NOT NULL AND p.lang = 'en'
                  AND c.layout NOT IN ({_NP_Q}){_retired_clause(conn, 'c.')}""", _NOT_PLAYABLE):
        low = _key(pname)
        for k in (low, *_faces(low)):
            claims.setdefault(k, set()).add(oid)
    fill(claims)

    # Pass 4: folded spellings of every key so far.
    claims = {}
    for k, oid in idx.items():
        f = fold(k)
        if f != k:
            claims.setdefault(f, set()).add(oid)
    fill(claims)
    return idx


def corpus_stamp(conn: sqlite3.Connection) -> tuple:
    """The corpus cache key. Now just `db.corpus_epoch`.

    This existed for one day. It was `corpus_epoch` plus a `stat` of the corpus
    and its WAL, because `PRAGMA data_version` alone cannot see the nightly
    ingest from a web request -- it moves only for commits another connection
    makes while this one is open, and the web app opens a connection per
    request. That was a bug in the shared key rather than a fact this module
    had to work around: `db.corpus_epoch` carries the `stat` itself since
    2026-09-15, so every cache keyed on it -- the audit baselines, the role
    budget, the play rates, the sideboard -- sees the ingest too. Kept as a
    name so the scanner's key reads as one thing.
    """
    return db.corpus_epoch(conn)


_CACHE: tuple[tuple, dict[str, str]] | None = None


def index(conn: sqlite3.Connection) -> dict[str, str]:
    """Every name a decklist might use -> oracle_id. Cached per corpus stamp.

    Building it reads all of `card`, `legality` and `printing` (0.57s measured
    on the 38k-card corpus), which is fine once and wrong per paste. The dict
    is shared: callers read it, never write it.
    """
    global _CACHE
    key = corpus_stamp(conn)
    if _CACHE and _CACHE[0] == key:
        return _CACHE[1]
    idx = _build(conn)
    _CACHE = (key, idx)
    return idx


def resolve_in(idx: dict[str, str], name: str) -> str | None:
    """Look one name up in a built index. None when nothing fits.

    `A/B`, `A//B` and `A // B` are the same name. A joined name the corpus does
    not hold falls back to its first face, because Arena writes an adventure or
    MDFC as the front face plus whatever it likes after the slash.
    """
    n = _key(name)
    if not n:
        return None
    tries = [n]
    if "/" in n:
        joined = _SLASHES.sub(" // ", n)
        tries += [joined, joined.split(" // ")[0].strip()]
    for t in tries:
        if t in idx:
            return idx[t]
    for t in tries:
        f = fold(t)
        if f in idx:
            return idx[f]
    return None


def resolve(conn: sqlite3.Connection, name: str) -> str | None:
    """One name, against the cached index."""
    return resolve_in(index(conn), name)

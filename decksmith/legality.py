"""Is this list of cards allowed in this format? One answer, two callers.

**Why this exists.** Before 2026-09-15 legality and copy limits were checked
nowhere a player could see. The builder's system prompt promised "the engine
checks every one against the format's legality list" (`advisor.py`), the
constructed shape block promised the same, and the SPA's help text did too --
and the only check that existed was a copy count inside `advisor.verify_draft`
that flagged `Relentless Rats x30` as over the limit and never looked at the
`legality` table at all. A pasted, scanned or imported deck got no check of
either kind.

So there is one implementation, used by `audit` (every deck, as
`ILLEGAL_CARD` / `COPY_LIMIT` error findings), by Brew's `propose` check (a
card is refused before it is pencilled) and by Ask's handoff check. Build's
`verify_draft` was the second caller until Build retired (brew-merge Stage B,
2026-11-05). Two implementations would be two things to disagree.

**Measured 2026-09-15.** None of the seven decks in the live user file has a
card that is not `legal` in its format. The tournament field is a different
story, and it is why the check reads the table rather than trusting the list's
provenance: 3,041 Standard decks and 744 Modern decks hold a card the table
now calls `banned` or `not_legal` -- legal when played (Stormchaser's Talent in
1,207 Standard decks, Phlage in 470 Modern decks), banned since. A deck someone
copies from that field today is illegal today.

**Rules** (`plans/sweep-fixes.md` S2):

* `banned` / `not_legal` → `ILLEGAL_CARD`. `restricted` is legal at ONE copy;
  more is `COPY_LIMIT`.
* Copies are summed across `formats.SIZE_ZONES` plus `side` for a format with
  a sideboard -- a playset spans main and sideboard. Commander counts main and
  commander. `maybe` is never part of a deck.
* The limit is `formats.Format.max_copies`, with two exemptions read off the
  CARD rather than a name list, so a newly printed Rat needs no code change:
  basic lands (type line), and cards whose oracle text says how many copies a
  deck may hold. Thirteen cards say so today: ten "any number", Seven Dwarves
  "up to seven", Nazgûl "up to nine" -- and Once More with Feeling "only one".
* A format with NO legality rows for any of the deck's cards emits nothing. An
  empty table is a gap in the corpus, and flagging all sixty cards illegal
  would be a confident wrong answer. A single card with no row is skipped for
  the same reason.
* A card whose every printing is still in the FUTURE is `UNRELEASED_CARD`, not
  `ILLEGAL_CARD`. Scryfall marks a previewed card `not_legal` in every format
  until its set is out and `ingest printings` brings those rows in the day it
  is spoiled, so "not legal in Standard" is a confident wrong answer with an
  expiry date -- the same rows flip to `legal` on release day with no code
  change. A `banned` status still wins: a card can be banned before it is ever
  legal, and no unreleased card is banned today (measured below).
"""
from __future__ import annotations

import re
import sqlite3

from . import formats as FM

ILLEGAL_CARD, COPY_LIMIT = "ILLEGAL_CARD", "COPY_LIMIT"
UNRELEASED_CARD = "UNRELEASED_CARD"

_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
          "seven": 7, "eight": 8, "nine": 9, "ten": 10}

_ANY = re.compile(r"a deck can have any number of cards named", re.I)
_UP_TO = re.compile(r"a deck can have (?:up to|only) (\w+) cards? named", re.I)

_STATUS_WORD = {"banned": "banned", "not_legal": "not legal"}


def copy_limit(type_line: str | None, oracle_text: str | None,
               max_copies: int) -> int | None:
    """How many copies one deck may hold. None means no limit.

    Basic lands are exempt in every format. The test is the card TYPE, "Basic"
    and "Land" both on the front of the type line: the corpus has an Un-card,
    Omnipresent Impostor, whose type line is `Basic Creature`, and a bare
    substring match on "Basic" would have let a deck run thirty of it.
    """
    front = (type_line or "").split("—")[0].split(" // ")[0]
    if "Basic" in front.split() and "Land" in front.split():
        return None
    text = oracle_text or ""
    if _ANY.search(text):
        return None
    m = _UP_TO.search(text)
    if m:
        word = m.group(1).lower()
        n = _WORDS.get(word) or (int(word) if word.isdigit() else None)
        if n:
            return n
    return max_copies


def unreleased(conn: sqlite3.Connection, oracle_ids) -> dict[str, str]:
    """`oracle_id` -> release date, for cards no printing has released yet.

    **Measured 2026-09-21.** 468 cards in the corpus are wholly future-dated --
    Reality Fracture 300 on 2026-10-02, Mystery Booster Commander 59 on 11-09,
    Star Trek 109 on 11-13 -- and ALL 468 read `not_legal` in commander, while
    0 read `banned` anywhere. So this is the whole population that the old
    "NOT LEGAL" answer was wrong about, and the `banned` carve-out in
    `problems` is defensive rather than load-bearing today.

    A card is unreleased only when it has a printing dated in the FUTURE and
    none dated in the past, so a gap in the corpus can never produce the
    claim. Today every printing row has a `released_at` and every card has a
    printing (0 and 0), but "positively in the future" is the test either way:
    the failure mode to avoid is calling a card unreleased because its dates
    are missing.

    `printing` lives only in the corpus, so the bare name resolves whether the
    caller opened a user file with the corpus ATTACHed or the corpus itself --
    `corpus.printing` would break the second case.
    """
    oids = list(dict.fromkeys(oracle_ids))
    if not oids:
        return {}
    marks = ",".join("?" * len(oids))
    return {r[0]: r[1] for r in conn.execute(
        f"""SELECT p.oracle_id, MIN(p.released_at)
              FROM printing p
             WHERE p.oracle_id IN ({marks})
               AND p.released_at > date('now')
             GROUP BY p.oracle_id
            HAVING NOT EXISTS (SELECT 1 FROM printing q
                                WHERE q.oracle_id = p.oracle_id
                                  AND q.released_at <= date('now'))""", oids)}


def _counted_zones(fmt: FM.Format) -> tuple[str, ...]:
    return FM.SIZE_ZONES + (("side",) if fmt.sideboard else ())


def problems(conn: sqlite3.Connection, fmt: str,
             entries: list[dict]) -> list[dict]:
    """Every legality and copy-limit problem in `entries`, for format `fmt`.

    `entries` are `{oracle_id, name, quantity, zone}` -- rows from `deck_card`
    joined to a name, or a resolved draft. Returns one dict per offending CARD
    (not per row): `{code, oracle_id, name, detail}`, ordered by name so a
    finding reads the same every run.

    A banned card at five copies is reported once, as ILLEGAL_CARD: the copy
    count of a card that may not be played at all is not the problem.
    """
    rules = FM.get(fmt)
    key = fmt.lower()
    zones = _counted_zones(rules)

    copies: dict[str, int] = {}
    names: dict[str, str] = {}
    for e in entries:
        oid = e.get("oracle_id")
        if not oid or e.get("zone") not in zones:
            continue
        copies[oid] = copies.get(oid, 0) + int(e.get("quantity") or 0)
        names.setdefault(oid, e.get("name") or "")
    if not copies:
        return []

    marks = ",".join("?" * len(copies))
    info = {r[0]: r for r in conn.execute(
        f"""SELECT c.oracle_id, c.name, c.type_line, c.oracle_text,
                   (SELECT l.status FROM legality l
                     WHERE l.oracle_id = c.oracle_id AND l.format = ?)
              FROM card c WHERE c.oracle_id IN ({marks})""",
        (key, *copies))}
    if not any(r[4] for r in info.values()):
        return []

    # One query for the whole deck, not one per card, and only when something
    # is actually flagged -- an audit runs this on every deck.
    future = unreleased(conn, [oid for oid, r in info.items()
                              if r[4] == "not_legal"])

    out: list[dict] = []
    for oid, n in copies.items():
        r = info.get(oid)
        if not r or not r[4]:
            continue
        name = names.get(oid) or r[1]
        status = r[4]
        if status == "not_legal" and oid in future:
            out.append({"code": UNRELEASED_CARD, "oracle_id": oid,
                        "name": name,
                        "detail": f"not released until {future[oid]}"})
            continue
        if status in _STATUS_WORD:
            out.append({"code": ILLEGAL_CARD, "oracle_id": oid, "name": name,
                        "detail": f"{_STATUS_WORD[status]} in {rules.name}"})
            continue
        limit = copy_limit(r[2], r[3], rules.max_copies)
        if status == "restricted":
            limit = 1 if limit is None else min(limit, 1)
        if limit is not None and n > limit:
            why = (f"restricted in {rules.name}, so 1 is allowed"
                   if status == "restricted" else
                   f"{rules.name} allows {limit}")
            out.append({"code": COPY_LIMIT, "oracle_id": oid, "name": name,
                        "detail": f"{n} copies — {why}"})
    out.sort(key=lambda p: (p["name"].lower(), p["code"]))
    return out


def deck_entries(conn: sqlite3.Connection, deck_id: int) -> list[dict]:
    """A stored deck as `problems()` entries. Every zone; `problems` filters."""
    return [{"oracle_id": r[0], "name": r[1], "quantity": r[2], "zone": r[3]}
            for r in conn.execute(
                """SELECT dc.oracle_id, c.name, dc.quantity, dc.zone
                     FROM deck_card dc JOIN card c USING(oracle_id)
                    WHERE dc.deck_id = ?""", (deck_id,))]


# ------------------------------------------------------------ colour identity
#
# Lifted out of `advisor.verify_draft` (brew-merge E1), the only place the
# rule lived until 2026-11-05: Brew now builds Commander a batch at a time,
# and its `propose` check must refuse a card outside the commander's colours
# with the same reading the one-shot builder used. One implementation, two
# callers, for the reason this module exists at all.

_WUBRG = "WUBRG"


def identity_of(conn: sqlite3.Connection, oracle_ids) -> str:
    """The colour identity of these cards together -- a commander, or a pair
    -- as WUBRG letters in that order; "" for colourless or no cards."""
    import json
    oids = [o for o in dict.fromkeys(oracle_ids) if o]
    if not oids:
        return ""
    marks = ",".join("?" * len(oids))
    seen: set[str] = set()
    for (raw,) in conn.execute(
            f"SELECT color_identity FROM card WHERE oracle_id IN ({marks})", oids):
        seen |= set(json.loads(raw or "[]"))
    return "".join(c for c in _WUBRG if c in seen)


def outside_identity(conn: sqlite3.Connection, identity: str,
                     oracle_ids) -> list[dict]:
    """The cards whose colour identity reaches outside `identity`:
    [{oracle_id, name, extra}], `extra` the colours past it in WUBRG order.
    A hybrid or Phyrexian pip counts as its colour, and a colour indicator or
    a mana symbol in rules text does too: Scryfall's `color_identity` is the
    rules' own reading, so nothing here re-reads a card's text."""
    import json
    oids = [o for o in dict.fromkeys(oracle_ids) if o]
    if not oids:
        return []
    allowed = set(identity or "")
    marks = ",".join("?" * len(oids))
    out = []
    for oid, name, raw in conn.execute(
            f"""SELECT oracle_id, name, color_identity FROM card
                 WHERE oracle_id IN ({marks})""", oids):
        extra = set(json.loads(raw or "[]")) - allowed
        if extra:
            out.append({"oracle_id": oid, "name": name,
                        "extra": "".join(c for c in _WUBRG if c in extra)})
    return out

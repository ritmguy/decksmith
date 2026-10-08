"""What a deck costs on Arena, in wildcards (plans/brew.md D16). Owned by P1.

Arena is paid for in wildcards by rarity, not dollars, so the paper price the
rest of the engine shows is the wrong number for a Historic deck. Shown, never
used as a limit (D16). The rarity is the ARENA printing's (`printing.games`
contains "arena"), which is not always the paper one.

**Which Arena printing.** Measured on Scryfall's 2026-10-08 `default_cards`:
16,284 cards have an Arena printing and 366 of them have more than one rarity
on Arena. Arena counts every printing of a card as the same card, so the
cheapest one is what crafting costs, and that is the one taken. Promo printings
are passed over when a regular one exists: they are rewards, not something a
wildcard crafts, and they alone would cheapen 4 cards (Dismember, Flusterstorm,
Winds of Abandon, Rhys the Redeemed). Every Arena printing in that dump is
common, uncommon, rare or mythic; any other rarity is not guessed at.

**Copies.** A card costs one wildcard per copy, at most four: Arena never asks
for a fifth (four of an "any number of cards named ..." card is taken to cover
any number -- Arena's rule as remembered, not checked in this repo), and main
and sideboard copies are one count, because the four-copy limit is too.

**Basic lands cost nothing**, Snow-Covered ones included: the rule here is the
`Basic` supertype. Snow-Covered basics have Arena printings as commons, among
them the Arena starter set `ana`; whether the client hands them out the way it
does the plain five has NOT been checked against the client.

**Alchemy rebalances (`A-` cards) cost what their original costs.** On Arena a
rebalance is not a separate collectible: owning the original is owning it, and
the original is what a wildcard crafts. It is also the only rarity on record
now -- Scryfall's bulk dumps dropped every rebalance between 2026-09-22 (222
`A-` printings of 217 cards in `default_cards`) and 09-24 (1, a paper oddity),
so the 216 Historic-legal `A-` cards will never get a `games` value. Through the original, 216 of 216 get
an Arena rarity: 203 by name, 13 double-faced ones face by face. AC12 ran 7
distinct `A-` cards, up to 7 copies in one deck.

`unknown` counts the copies of cards with no Arena printing on record, never
guessed. Until `ingest printings` has run with migration 014, `games` is NULL
everywhere and every card is unknown -- an honest "not on record yet", where a
fallback to the paper rarity would be a confident wrong number.
"""
from __future__ import annotations

import sqlite3

from .names import _NOT_PLAYABLE, _NP_Q

RARITIES = ("mythic", "rare", "uncommon", "common")
_CHEAP = {"common": 0, "uncommon": 1, "rare": 2, "mythic": 3}
_RARITY = {v: k for k, v in _CHEAP.items()}
PLAYSET = 4

# Zones that are part of the deck you have to own. `maybe` is not. `commander`
# is Arena's Brawl (Historic Brawl), where the commander is crafted like any
# other card.
DECK_ZONES = ("main", "side", "commander")


def _is_basic(type_line: str | None) -> bool:
    """The `Basic` supertype, read off the front face: 'Basic Land — Forest',
    'Basic Snow Land — Island', 'Basic Land' (Wastes)."""
    front = (type_line or "").split(" // ")[0]
    return "Basic" in front.split("—")[0].split()


def _original(name: str | None) -> str | None:
    """'A-Cauldron Familiar' -> 'Cauldron Familiar'; a double-faced rebalance
    is prefixed on every face ('A-Binding Geist // A-Spectral Binding')."""
    faces = (name or "").split(" // ")
    if not all(f.startswith("A-") for f in faces):
        return None
    return " // ".join(f[2:] for f in faces)


def _arena(conn: sqlite3.Connection, oids: list[str]) -> dict[str, tuple[str | None, str]]:
    """oracle_id -> (cheapest Arena rarity or None, type_line). A rebalance
    with none of its own takes its original's (see the module docstring)."""
    out = _own(conn, oids)
    names = {oid: _original(nm) for oid, (r, _, nm) in out.items() if r is None}
    names = {oid: o for oid, o in names.items() if o}
    if names:
        wanted = sorted(set(names.values()))
        marks = ",".join("?" * len(wanted))
        by_name = dict(conn.execute(
            f"""SELECT name, oracle_id FROM card WHERE name IN ({marks})
                AND layout NOT IN ({_NP_Q})""", (*wanted, *_NOT_PLAYABLE)))
        orig = _own(conn, sorted(set(by_name.values())))
        for oid, name in names.items():
            rarity = orig.get(by_name.get(name), (None,))[0]
            if rarity:
                out[oid] = (rarity, *out[oid][1:])
    return {oid: (r, tl) for oid, (r, tl, _) in out.items()}


def _own(conn: sqlite3.Connection, oids: list[str]) -> dict[str, tuple[str | None, str, str]]:
    """oracle_id -> (cheapest rarity among its OWN Arena printings, type_line,
    name)."""
    out: dict[str, tuple[str | None, str, str]] = {}
    for i in range(0, len(oids), 900):
        chunk = oids[i:i + 900]
        marks = ",".join("?" * len(chunk))
        for oid, tl, name in conn.execute(
                f"SELECT oracle_id, type_line, name FROM card WHERE oracle_id IN ({marks})",
                chunk):
            out[oid] = (None, tl, name)
        best: dict[str, tuple[int, int]] = {}
        try:
            arena = conn.execute(
                f"""SELECT oracle_id, rarity, is_promo FROM printing
                    WHERE oracle_id IN ({marks}) AND games IS NOT NULL
                      AND instr(games, '"arena"') > 0""", chunk).fetchall()
        except sqlite3.OperationalError as e:
            # A corpus that predates migration 014 has no `games` column, and
            # only `decksmith ingest` migrates: the web app opens the corpus
            # read-only. Nothing is on record there, which is what unknown says.
            if "games" not in str(e):
                raise
            arena = []
        for oid, rarity, promo in arena:
            if rarity not in _CHEAP:
                continue
            rank = (int(bool(promo)), _CHEAP[rarity])   # regular before promo
            if oid not in best or rank < best[oid]:
                best[oid] = rank
        for oid, (_, cheap) in best.items():
            _, tl, name = out.get(oid, (None, "", ""))
            out[oid] = (_RARITY[cheap], tl, name)
    return out


def cost(conn: sqlite3.Connection, cards: list[tuple[str, int]]) -> dict:
    """[(oracle_id, quantity)] -> {mythic, rare, uncommon, common, unknown}.
    Basic lands cost nothing. `unknown` counts cards with no Arena printing on
    record, reported rather than guessed."""
    qty: dict[str, int] = {}
    for oid, n in cards:
        if oid and n:
            qty[oid] = qty.get(oid, 0) + int(n)
    out = {r: 0 for r in RARITIES} | {"unknown": 0}
    known = _arena(conn, list(qty))
    for oid, n in qty.items():
        rarity, type_line = known.get(oid, (None, ""))
        if _is_basic(type_line):
            continue
        out[rarity or "unknown"] += min(n, PLAYSET)
    return out


def deck_cost(conn: sqlite3.Connection, deck_id: int) -> dict:
    """`cost` over a member's deck, main and side (and a Brawl commander;
    never the maybe-board)."""
    marks = ",".join("?" * len(DECK_ZONES))
    rows = conn.execute(
        f"""SELECT oracle_id, SUM(quantity) FROM deck_card
            WHERE deck_id = ? AND zone IN ({marks}) GROUP BY oracle_id""",
        (deck_id, *DECK_ZONES)).fetchall()
    return cost(conn, [(r[0], r[1]) for r in rows])

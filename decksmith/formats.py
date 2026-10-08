"""Format rules as data.

The audit hardcoded "100 cards, Commander". Modern is 60+15 with a 4-of limit
and no commander, and every downstream calculation -- deck size, legal copies,
library size for hypergeometric maths -- depends on which format is in play.

Kept as a table because these are facts about formats, not logic, and because
Modern support should be a row here rather than a branch in the audit.

`slots()` is the one function here that touches the database, and it earns the
exception: "how many cards count toward deck size" is a fact about the format
(Commander counts its commander toward 100; Modern's fifteen sideboard cards
count toward nothing), and keeping that fact in one place is the only thing
that stops three callers inventing three answers -- which is exactly what had
happened. See its docstring.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass


# Which reference population judges a deck of this format. This is a FACT
# ABOUT THE FORMAT, so it lives in the table rather than being re-derived from
# `has_commander` at each call site -- three of them had already reached for
# has_commander to mean "compare against precons", which is true today only
# because the two Commander-shaped formats are the two with no field.
#
#   PRECON -- the 190 labelled MTGJSON precons. The only Commander population
#     there is: Commander has no tournament field to ingest, and the cEDH
#     lists that are published are bracket 5, which would tell every deck in a
#     pod it is twenty sources short.
#   FIELD  -- the ingested tournament decks for that format, and per ARCHETYPE,
#     because format-wide a constructed band spans a third of the deck.
PRECON, FIELD = "precon", "field"


@dataclass(frozen=True)
class Format:
    name: str
    deck_size: int             # minimum (Modern) or exact (Commander)
    exact_size: bool           # Commander is exactly 100; Modern is "at least 60"
    max_copies: int            # 4 in constructed, 1 under singleton
    sideboard: int             # 0 when the format has none
    starting_life: int
    has_commander: bool
    singleton: bool
    population: str            # PRECON | FIELD -- see above


FORMATS: dict[str, Format] = {
    "commander":  Format("Commander", 100, True, 1, 0, 40, True, True, PRECON),
    "brawl":      Format("Brawl", 100, True, 1, 0, 25, True, True, PRECON),
    "modern":     Format("Modern", 60, False, 4, 15, 20, False, False, FIELD),
    "standard":   Format("Standard", 60, False, 4, 15, 20, False, False, FIELD),
    "pioneer":    Format("Pioneer", 60, False, 4, 15, 20, False, False, FIELD),
    "legacy":     Format("Legacy", 60, False, 4, 15, 20, False, False, FIELD),
    "vintage":    Format("Vintage", 60, False, 4, 15, 20, False, False, FIELD),
    "pauper":     Format("Pauper", 60, False, 4, 15, 20, False, False, FIELD),
    # Arena-only, and the format Chris builds most (plans/brew.md D2). 16,179
    # cards are Historic-legal, 922 of them with no paper price at all -- the
    # Arena-only and Alchemy cards -- so a paper-price filter is wrong here.
    # Its field is magic.gg's dated event lists (D15), not MTGO's cache, and
    # Bo1 vs Bo3 is a setting on a build (D8), not a second format: the deck
    # rules are identical and only whether a sideboard exists differs.
    "historic":   Format("Historic", 60, False, 4, 15, 20, False, False, FIELD),
}


def ingest_hint(fmt: Format, key: str) -> str:
    """What to run to give a FIELD format its population.

    A format with no ingested field is a gap in the DATA, not a fault in the
    deck, and the difference is worth spelling out: `formats.py` lists six
    constructed formats and only Modern and Standard have ever been ingested.

    Historic is the exception, and the generic answer would be wrong twice
    over: MTGODecklistCache holds no Arena event, so the month form fetches
    nothing, and `classify` has no Historic definitions to run. Its field is
    magic.gg's event lists, and WotC names each deck's archetype itself
    (plans/brew.md D15).
    """
    if key == "historic":
        return "decksmith meta ingest historic  (magic.gg; WotC names the archetypes)"
    return (f"decksmith meta ingest <year> <month> {key}"
            f"  then  decksmith meta classify {key}")

def get(name: str | None) -> Format:
    """Lookup. It refuses to guess, and that is the whole design.

    This used to fall back to Commander for an unknown or missing name, with a
    strict twin beside it for callers who cared. Every measuring path moved to
    the strict one and NOTHING was left calling the tolerant version -- so the
    fallback was pure trap: it existed only to be reached by accident. There is
    one lookup now.

    Every format string reaching a measurement has already been validated at a
    boundary -- `edit.create_deck` raises `EditError` on an unknown format and
    `/api/build` answers 400 -- so this raising means a boundary check was
    missed, not that a user typed something odd. That is worth a traceback: the
    alternative was a confident wrong number, a 60-card deck silently audited
    against 190 Commander precons.
    """
    key = (name or "").lower()
    if key not in FORMATS:
        raise ValueError(
            f"unknown format {name!r}; known: {', '.join(sorted(FORMATS))}")
    return FORMATS[key]


# The zones that count toward deck size. `edit.ZONES` lists four; `side` and
# `maybe` are not part of the deck being measured.
SIZE_ZONES = ("main", "commander")


def slots(conn: sqlite3.Connection, deck_id: int) -> tuple[int, bool]:
    """(empty slots, whether additions require cuts).

    THE ONE ANSWER. Three call sites used to compute this and all three
    disagreed, because each got a different half of it right:

      * `manafix.plan` -- correct, and the source of this implementation.
      * `combos.plan` -- hardcoded 100 and counted EVERY zone.
      * `upgrade.deck_slots` -- hardcoded 100, counted every zone, and returned
        early for any non-Commander format, so constructed decks got no slot
        accounting at all.

    Measured 2026-09-04 on deck 194, a Modern deck with 60 maindeck and 15
    sideboard -- completely full. `manafix` said 0 empty slots; `combos` said
    **25**, and would have offered 25 combo pieces into a deck with no room.
    The bug hid for months because it only appears on a deck with a non-main
    zone, and every deck was Commander until one was not.

    `needs_cut` is not `empty == 0` restated: a caller that wants to recommend
    anything to a full deck must recommend a SWAP, and that distinction is the
    whole reason this returns two values.
    """
    row = conn.execute("SELECT format FROM deck WHERE id=?", (deck_id,)).fetchone()
    rules = get(row[0] if row else None)
    marks = ",".join("?" * len(SIZE_ZONES))
    size = conn.execute(
        f"""SELECT COALESCE(SUM(quantity), 0) FROM deck_card
            WHERE deck_id=? AND zone IN ({marks})""",
        (deck_id, *SIZE_ZONES)).fetchone()[0]
    empty = max(0, rules.deck_size - size)
    return empty, empty == 0


def size_error(fmt: Format, count: int) -> str | None:
    """Human-readable deck-size problem, or None when legal."""
    if fmt.exact_size:
        if count != fmt.deck_size:
            return (f"{count} cards; {fmt.name} requires exactly "
                    f"{fmt.deck_size} ({count - fmt.deck_size:+d})")
        return None
    if count < fmt.deck_size:
        return (f"{count} cards; {fmt.name} requires at least "
                f"{fmt.deck_size} ({count - fmt.deck_size:+d})")
    return None

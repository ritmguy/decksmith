"""Format rules as data.

The audit hardcoded "100 cards, Commander". Modern is 60+15 with a 4-of limit
and no commander, and every downstream calculation -- deck size, legal copies,
library size for hypergeometric maths -- depends on which format is in play.

Kept as a table because these are facts about formats, not logic, and because
Modern support should be a row here rather than a branch in the audit.
"""
from __future__ import annotations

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
}


def ingest_hint(fmt: Format, key: str) -> str:
    """What to run to give a FIELD format its population.

    A format with no ingested field is a gap in the DATA, not a fault in the
    deck, and the difference is worth spelling out: `formats.py` lists six
    constructed formats and only Modern and Standard have ever been ingested.
    """
    return (f"decksmith meta ingest <year> <month> {key}"
            f"  then  decksmith meta classify {key}")

DEFAULT = FORMATS["commander"]


def get(name: str | None) -> Format:
    return FORMATS.get((name or "").lower(), DEFAULT)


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

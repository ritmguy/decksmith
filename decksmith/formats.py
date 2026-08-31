"""Format rules as data.

The audit hardcoded "100 cards, Commander". Modern is 60+15 with a 4-of limit
and no commander, and every downstream calculation -- deck size, legal copies,
library size for hypergeometric maths -- depends on which format is in play.

Kept as a table because these are facts about formats, not logic, and because
Modern support should be a row here rather than a branch in the audit.
"""
from __future__ import annotations

from dataclasses import dataclass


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


FORMATS: dict[str, Format] = {
    "commander":  Format("Commander", 100, True, 1, 0, 40, True, True),
    "brawl":      Format("Brawl", 100, True, 1, 0, 25, True, True),
    "modern":     Format("Modern", 60, False, 4, 15, 20, False, False),
    "standard":   Format("Standard", 60, False, 4, 15, 20, False, False),
    "pioneer":    Format("Pioneer", 60, False, 4, 15, 20, False, False),
    "legacy":     Format("Legacy", 60, False, 4, 15, 20, False, False),
    "vintage":    Format("Vintage", 60, False, 4, 15, 20, False, False),
    "pauper":     Format("Pauper", 60, False, 4, 15, 20, False, False),
}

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

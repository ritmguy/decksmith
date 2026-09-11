"""Deck-sheet shaping: type groups and the mana curve.

Moved out of the web adapter because the LLM advisor needs the same shapes --
and two renderings of "what does this deck look like" is how they drift apart.
`web/` imports this; never the reverse.
"""
from __future__ import annotations

TYPE_BUCKETS = (("Land", "Lands"), ("Creature", "Creatures"),
                ("Planeswalker", "Planeswalkers"), ("Instant", "Instants"),
                ("Sorcery", "Sorceries"), ("Artifact", "Artifacts"),
                ("Enchantment", "Enchantments"), ("Battle", "Battles"))
GROUP_ORDER = ("Commander", "Creatures", "Planeswalkers", "Instants",
               "Sorceries", "Artifacts", "Enchantments", "Battles", "Other",
               "Lands", "Sideboard", "Maybeboard")


from .formats import SIZE_ZONES

from .cards import casts_as_spell


def bucket(c) -> str:
    if c["zone"] == "commander":
        return "Commander"
    if c["zone"] == "side":
        return "Sideboard"
    if c["zone"] == "maybe":
        return "Maybeboard"
    # Front face decides, and Land wins over Creature so Dryad Arbor files
    # where a deck sheet expects it.
    t = c["type_line"].split("//")[0]
    for needle, label in TYPE_BUCKETS:
        if needle in t:
            return label
    return "Other"


def groups(cards) -> list[dict]:
    """The deck sheet order: commander first, spells by type, lands last."""
    by: dict[str, list] = {}
    for c in cards:
        by.setdefault(bucket(c), []).append(c)
    return [{"label": g, "cards": by[g],
             "n": sum(c["quantity"] for c in by[g])}
            for g in GROUP_ORDER if g in by]


def curve(cards, zones: tuple[str, ...] = SIZE_ZONES) -> dict:
    """Nonland mana values, 7+ folded together.

    `zones` defaults to the deck being measured (mainboard plus commander);
    the deck page passes `("side",)` to draw the sideboard's own curve beside
    it, so a Modern deck's 15 sideboard cards stay visible once `deck_stats`
    stopped counting them (D11).
    """
    buckets = [0] * 8
    for c in cards:
        if c["zone"] not in zones:
            continue
        # `casts_as_spell`, not `not is_land`: a modal_dfc is a land slot AND
        # a castable spell, and a curve is asking the second question. This
        # was already the only site in the codebase doing it right by hand.
        if not casts_as_spell(c["type_line"]):
            continue
        buckets[min(int(c["mana_value"] or 0), 7)] += c["quantity"]
    return {"buckets": buckets, "top": max(buckets) or 1}

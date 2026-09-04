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


def curve(cards) -> dict:
    """Nonland mana values, mainboard plus commander, 7+ folded together."""
    buckets = [0] * 8
    for c in cards:
        if c["zone"] not in SIZE_ZONES:
            continue
        if "Land" in c["type_line"].split("//")[0]:
            continue
        buckets[min(int(c["mana_value"] or 0), 7)] += c["quantity"]
    return {"buckets": buckets, "top": max(buckets) or 1}

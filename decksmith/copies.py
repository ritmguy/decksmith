"""How many copies to run.

Commander's singleton rule makes this question vanish, which is exactly why
it needs building before Modern: consistency there is bought with copies, and
the maths is the same hypergeometric machinery the mana base already uses.

"How many copies do I need to see one by turn N" is the constructed
counterpart of "how many sources do I need to cast this".

KEPT DELIBERATELY, 2026-09-04. Nothing in production calls this today -- only
`tests/test_formats.py` does. It stays because it is 47 lines of correct,
tested hypergeometric maths and the tests encode a real format rule ("even a
full playset is ~60% by turn 6"), which is the kind of thing this codebase
exists to know. Deleting working domain maths to satisfy a dead-code count
would trade knowledge for a metric. If it is still uncalled when the builder
needs "how many copies to see one by turn N", that is the caller.
"""
from __future__ import annotations

from .mana import cards_seen, p_have


def p_see(copies: int, turn: int, deck_size: int = 60, on_play: bool = True,
          want: int = 1) -> float:
    """P(drawing at least `want` copies by `turn`)."""
    return p_have(want, cards_seen(turn, on_play), copies, deck_size)


# 0.90 is the right bar for "can I cast my spells" (mana sources) but the wrong
# one for "will I draw this card". Even a full playset of 4 in 60 is only ~60%
# by turn 6. That is the defining fact of constructed: you do not make a CARD
# reliable, you make an EFFECT reliable by running redundant cards that do the
# same job. Which is why role annotation, not copy count, is what measures a
# constructed deck's consistency.
PRACTICAL_TARGET = 0.60


def copies_needed(turn: int, target: float = PRACTICAL_TARGET, deck_size: int = 60,
                  max_copies: int = 4, on_play: bool = True,
                  want: int = 1) -> int | None:
    """Fewest copies reaching `target` reliability, or None if unreachable.

    Returns None rather than `max_copies` when even a full playset falls short:
    "4 copies still only gets you there 72% of the time" is a real answer and
    silently clamping to 4 would hide it.
    """
    for n in range(want, max_copies + 1):
        if p_see(n, turn, deck_size, on_play, want) >= target:
            return n
    return None


def table(turn: int, deck_size: int = 60, on_play: bool = True) -> list[tuple]:
    """(copies, probability) for a full playset -- the shape of the curve."""
    return [(n, p_see(n, turn, deck_size, on_play)) for n in range(1, 5)]

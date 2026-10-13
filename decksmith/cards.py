"""One answer to "is this card a land".

`type_line LIKE '%Land%'` was the test at ~20 measuring sites, and it matches
the WHOLE string of a double-faced card. 1,278 corpus cards match it; only
1,196 are front-face lands. The other **82 are lands on the BACK only** --
50 `modal_dfc` and 32 `transform`.

The two layouts are not the same question, which is why one LIKE could not
answer both:

  * `transform` (32 cards) -- *Journey to Eternity // Atzal, Cave of Eternity*
    is an Aura you cast for {1}{B}{G}. Atzal exists only after the enchanted
    creature dies. **You can never play it for your land drop**, so counting it
    as a land is simply wrong, and excluding it from every `NOT LIKE` spell
    metric is wrong twice. Deck 196 runs one, so its headline read
    `LANDS 38 / precon 38` when the real count was 37 -- a deck one land BELOW
    the baseline displaying as exactly on it.
  * `modal_dfc` (50 cards) -- *Agadeem's Awakening // Agadeem, the Undercrypt*
    is a spell you may instead play as a land. It is genuinely both, and the
    honest count differs per metric (mana base vs curve). **It stays counted as
    a land here**, which is what the code already did: 240 of the 1,004 corpus
    decks run one, so changing it would move the empirical bands `role_budget`
    publishes for a quarter of the population. That is a decision about
    baselines, not a bug fix, and it is still open.

LAND AND NONLAND STAY COMPLEMENTARY. `coherence.plan_density` divides by a
nonland count and `role_budget.coverage` uses one as its denominator, so a card
counted in both would make a density exceed 100%. Every negative site is the
exact negation of the positive one.

`annotate.py` also tests `NOT LIKE '%Land%'` in six places and is deliberately
left alone -- the annotation pipeline is off limits, and the consequence there
is only that 82 cards are not offered to the model.
"""
from __future__ import annotations

# Front face = everything before '//', or the whole line when there is no '//'.
_FRONT = ("TRIM(SUBSTR({a}.type_line, 1,"
          " COALESCE(NULLIF(INSTR({a}.type_line, '//'), 0),"
          " LENGTH({a}.type_line) + 1) - 1))")


def land_sql(alias: str = "c") -> str:
    """SQL that is 1 for a card occupying a land slot, 0 otherwise, NULL-safe.

    NULL-safe matters: `metagame` and `role_budget` join rows whose `type_line`
    can be NULL, and those guarded it by hand with `type_line IS NULL OR ...`.
    A NULL here would drop the row from BOTH sides of the partition.
    """
    front = _FRONT.format(a=alias)
    return (f"COALESCE({front} LIKE '%Land%'"
            f" OR ({alias}.layout = 'modal_dfc'"
            f" AND {alias}.type_line LIKE '%Land%'), 0)")


def nonland_sql(alias: str = "c") -> str:
    """The exact complement of `land_sql`, so the two partition the deck."""
    return f"NOT {land_sql(alias)}"


def is_land(type_line: str | None, layout: str | None = None) -> bool:
    """Python form of `land_sql`, for callers that already hold the row."""
    if not type_line:
        return False
    if "Land" in type_line.split("//")[0]:
        return True
    return layout == "modal_dfc" and "Land" in type_line


def casts_as_spell(type_line: str | None) -> bool:
    """Is this something you cast, and so something that sits on a curve?

    **Not the negation of `is_land`, and the difference is the point.** A
    modal_dfc is BOTH -- *Agadeem's Awakening* occupies a land slot AND is a
    {X}{B}{B}{B} sorcery you may cast instead. `is_land` answers "will I hit my
    land drops"; this answers "what am I paying mana for". A curve that dropped
    all 50 modal_dfcs would understate the business spells of the 240 corpus
    decks that run one.

    Use this ONLY where the question is genuinely about casting. Everywhere a
    count must partition a deck -- `coherence.plan_density`'s denominator,
    `role_budget.coverage`'s -- use `nonland_sql`, which is the exact
    complement of `land_sql` and cannot make a density exceed 100%.
    """
    return bool(type_line) and "Land" not in type_line.split("//")[0]


# Layouts whose back face is never cast from the hand: it exists only after the
# front has done something (transformed, melded). Every other layout casts
# whichever half it likes, so the card's colours are all of its halves'.
_BACK_NOT_CAST = frozenset({"transform", "meld"})


def cast_colours(conn, deck_id: int) -> set[str]:
    """The colours a deck CASTS: its nonland cards' castable faces, in the
    deck's own zones (`formats.SIZE_ZONES`, so not the sideboard).

    Colour identity is a Commander rule, and on a 60-card deck it lies.
    Scryfall gives Tamiyo, Inquisitive Student identity `["G","U"]` because
    her flipped side counts for Commander, so brew 216 -- Dimir, every spell
    blue or black -- showed **U B G** pips (2026-10-08). Her front face is
    blue, and the front is what is cast. Lands are skipped by their front
    face: a Pathway is not a colour the deck casts, but Sink into Stupor, an
    instant you may play as a land, is. Colourless cards add nothing.
    """
    import json
    from .formats import SIZE_ZONES
    marks = ",".join("?" * len(SIZE_ZONES))
    rows = conn.execute(f"""
        SELECT c.oracle_id, c.layout, c.colors, {_FRONT.format(a='c')} AS front,
               (SELECT json_group_array(COALESCE(f.colors, '[]')) FROM
                  (SELECT colors FROM card_face f WHERE f.oracle_id = c.oracle_id
                    ORDER BY f.face_index) f) AS faces
          FROM deck_card dc JOIN card c USING(oracle_id)
         WHERE dc.deck_id = ? AND dc.zone IN ({marks})""",
        (deck_id, *SIZE_ZONES)).fetchall()
    out: set[str] = set()
    for _, layout, colors, front, faces in rows:
        if front and "Land" in front:
            continue
        per_face = [json.loads(f) for f in json.loads(faces or "[]")]
        if per_face and layout in _BACK_NOT_CAST:
            out |= set(per_face[0])
        elif json.loads(colors or "[]"):
            out |= set(json.loads(colors))
        else:                       # a modal_dfc keeps its colours per face
            for f in per_face:
                out |= set(f)
    return out & set("WUBRG")

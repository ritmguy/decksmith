"""Mana base repair.

The audit says "10 sources short" and lists uncastable spells. This turns that
into a specific, purchasable list of lands.

Needs no LLM annotation: lands are typed, `produced_mana` is structured, and
prices come from the printings table. Ranking is deterministic and explainable.

Scoring favours, in order:
  * covering the colours the deck is actually short on
  * entering untapped (a tapped land is a tempo tax an aggro deck cannot pay)
  * cards already in the collection (free beats cheap)
  * price
"""
from __future__ import annotations

import json
import re
import sqlite3

from . import mana

from .cards import land_sql, nonland_sql

LAND = land_sql("c")
NONLAND = nonland_sql("c")

# Text markers for lands that arrive tapped. Conditional tapped lands
# ("unless you control two or more basics") still count as a risk, but a
# smaller one, so they are penalised less than unconditional ones.
# Tapped-ness is a spectrum, not a flag.
#   1.00  always tapped        "This land enters tapped."
#   0.50  board-conditional    "...unless you control two or more other lands"
#   0.25  pay-life (shockland) "you may pay 2 life. If you don't, it enters tapped"
#         -- functionally untapped whenever it matters, so barely a penalty.
ALWAYS_TAPPED = "enters tapped"
SHOCK = ("you may pay", "if you don't")
CONDITIONAL = ("unless you control", "unless you have", "if you control",
               "unless your opponents control", "unless you")


# A land whose mana ability itself costs mana ("{1}, {T}: Add {R}{W}") is not a
# real source: it cannot cast a one-drop and is mana-neutral at best. These rank
# top on price and untappedness, so they must be penalised explicitly or the
# recommender fills the deck with them.
# Abilities are newline-separated in oracle text, so the check must run per
# line. Flattening first loses the boundary and a one-character lookbehind then
# sees a space in "{1}, {T}: Add" and wrongly calls it free.
# Reminder text wraps basic-land-type abilities in parens: "({T}: Add {W}.)".
ANY_MANA_RE = re.compile(r":\s*add\b", re.I)
# Mana symbols in a COST. {T}/{Q} are taps, not mana; a life or sacrifice cost
# is written in words. Only a real mana symbol makes the land mana-negative.
COST_MANA_RE = re.compile(r"\{(?!t\b|q\b)[0-9wubrgcxs/]+\}", re.I)


def _costed_source(text: str | None) -> bool:
    """True when EVERY mana ability of this land demands mana to activate.

    Filter and slow lands ("{1}, {T}: Add {R}{W}") cannot cast a one-drop and
    are mana-neutral at best, so they are not real sources however cheap and
    untapped they look. Paying life or sacrificing is not the same thing --
    a horizon land like Sunbaked Canyon ("{T}, Pay 1 life: Add {R} or {W}")
    is a genuine source and must not be filtered out with them.
    """
    free = costed = 0
    for line in (text or "").split("\n"):
        if not ANY_MANA_RE.search(line):
            continue
        cost = line.split(":", 1)[0]
        if COST_MANA_RE.search(cost):
            costed += 1
        else:
            free += 1
    return costed > 0 and free == 0


def _tapped_penalty(text: str | None) -> float:
    t = (text or "").lower()
    if ALWAYS_TAPPED not in t:
        return 0.0
    if all(k in t for k in SHOCK):
        return 0.25
    return 0.5 if any(c in t for c in CONDITIONAL) else 1.0


# The cap on how many sources of one colour it is sane to ask for, as a share
# of the library. 24 of 99 was hardcoded and is right for Commander; as a flat
# number it asks a 60-card deck for 40% of its cards in one colour. Expressed
# as a ratio it reproduces 24 at 99 cards and lands on 15 at 60.
SOURCE_CAP_RATIO = 24 / 99


# Colour letters are the engine's notation; a player reads "black". The mana
# findings printed `B×1 0` under a column called WANT, `sources: W 10, U 18,
# B 0, R 20` and `short 12 B, 5 W` -- deck 211's one error, whose cells were the
# only place on the page saying WHY Inevitable Defeat casts 0% of the time
# (first-look L3, 2026-09-16).
COLOUR_NAME = {"W": "white", "U": "blue", "B": "black", "R": "red",
               "G": "green", "C": "colorless"}


def colour_name(c: str) -> str:
    return COLOUR_NAME.get(c, c)


def _and(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} and {parts[-1]}"


def colours(letters: str) -> str:
    """`BW` -> `black and white`."""
    names = [colour_name(c) for c in letters or ""]
    return _and(names) if names else ""


def shortfall(short: dict[str, int]) -> str:
    """`{B: 12, W: 5}` -> `12 black sources and 5 white`. The noun is said
    once, on the first colour, the way a person lists it."""
    items = list(short.items())
    if not items:
        return ""
    first = f"{items[0][1]} {colour_name(items[0][0])} source" + ("" if items[0][1] == 1 else "s")
    return _and([first] + [f"{n} {colour_name(c)}" for c, n in items[1:]])


def deficits(conn: sqlite3.Connection, deck_id: int) -> dict[str, int]:
    """How many more sources of each colour the deck's own spells demand.

    Uses the worst (highest) requirement across the deck's spells rather than
    an average: the mana base has to cast the hardest card, not the median one.
    """
    src = mana.source_counts(conn, deck_id)
    pop = mana.library_size(conn, deck_id) or 99
    cap = max(1, round(pop * SOURCE_CAP_RATIO))
    want: dict[str, int] = {}
    for row in mana.castability(conn, deck_id):
        if row["p"] < 0.90:
            col = row["color"]
            want[col] = max(want.get(col, 0), row["want"])
    # Cap the ask: the strict on-curve model demands source counts no real deck
    # runs. Target the baseline shortfall, not the theoretical requirement.
    out = {}
    for col, need in want.items():
        out[col] = max(0, min(need, cap) - src.get(col, 0))
    return {c: n for c, n in out.items() if n > 0}


def candidates(conn: sqlite3.Connection, deck_id: int, limit: int = 25,
               *, fmt: str) -> list[dict]:
    """Lands legal IN THIS FORMAT, in identity, producing what the deck lacks.

    The legality filter said `format='commander'` outright, so a Modern deck
    was offered lands that are not legal in Modern.
    """
    # `combos.deck_identity`, which counts the deck's zones only (S13). This
    # was its own every-zone copy, so a blue card in `maybe` got a Golgari
    # deck offered Watery Grave.
    from .combos import deck_identity
    ident = deck_identity(conn, deck_id)
    need = deficits(conn, deck_id)
    if not need:
        return []

    in_deck = {r[0] for r in conn.execute(
        "SELECT oracle_id FROM deck_card WHERE deck_id=?", (deck_id,))}

    rows = conn.execute(f"""
        SELECT c.oracle_id, c.name, c.oracle_text, c.produced_mana,
               (SELECT MIN(p.price_usd) FROM printing p
                WHERE p.oracle_id=c.oracle_id AND p.price_usd IS NOT NULL) price,
               EXISTS(SELECT 1 FROM collection_item ci
                      WHERE ci.oracle_id=c.oracle_id) owned
        FROM card c
        WHERE {LAND}
          AND EXISTS(SELECT 1 FROM legality l WHERE l.oracle_id=c.oracle_id
                     AND l.format=? AND l.status='legal')
          AND c.produced_mana IS NOT NULL""", (fmt,)).fetchall()

    out = []
    for r in rows:
        if r["oracle_id"] in in_deck:
            continue
        produces = set(json.loads(r["produced_mana"] or "[]"))
        # Never suggest a land that produces colours outside the identity;
        # in Commander that is an illegal inclusion, not merely a bad one.
        if not produces or not produces <= ident:
            continue
        covered = produces & set(need)
        if not covered:
            continue
        price = r["price"]
        costed = _costed_source(r["oracle_text"])
        score = (len(covered) * 2.0
                 - _tapped_penalty(r["oracle_text"])
                 - (2.5 if costed else 0.0)
                 + (1.0 if r["owned"] else 0.0)
                 - min((price or 5.0) / 20.0, 1.5))
        out.append({"oracle_id": r["oracle_id"], "name": r["name"],
                    "produces": "".join(sorted(covered)), "price": price,
                    "owned": bool(r["owned"]), "costed": costed,
                    "tapped": _tapped_penalty(r["oracle_text"]), "score": score})
    out.sort(key=lambda x: -x["score"])
    return out[:limit]


def _combo_pieces(conn: sqlite3.Connection, deck_id: int) -> set[str]:
    """Cards in the deck that participate in a combo it has, or is one card
    away from. Cutting these while another recommender proposes completing the
    same combo is a self-contradiction, and two prescriptions that disagree
    make the whole tool untrustworthy.

    IN THE DECK'S FORMAT. This asked for `format = 'commander'` regardless, so
    a Modern deck held back cards for combos that are not legal in Modern --
    protecting them from a cut on the strength of a line it can never draw."""
    from . import formats
    fmt = formats.get(conn.execute(
        "SELECT format FROM deck WHERE id=?", (deck_id,)).fetchone()[0]).name.lower()
    return {r[0] for r in conn.execute("""
        SELECT DISTINCT cc.oracle_id
        FROM combo k
        JOIN combo_card cc ON cc.combo_id = k.id
        JOIN deck_card dc ON dc.oracle_id = cc.oracle_id AND dc.deck_id = ?
        WHERE k.template_count = 0 AND k.card_count <= 3
          AND EXISTS(SELECT 1 FROM combo_legality
                     WHERE combo_id = k.id AND format = ?)
          AND (SELECT COUNT(DISTINCT c2.oracle_id) FROM combo_card c2
               JOIN deck_card d2 ON d2.oracle_id = c2.oracle_id AND d2.deck_id = ?
               WHERE c2.combo_id = k.id) >= k.card_count - 1
        """, (deck_id, fmt, deck_id))}


def cut_candidates(conn: sqlite3.Connection, deck_id: int, n: int) -> list[dict]:
    """Worst-castable nonland spells -- the cards this mana base cannot support.

    Cutting these for lands is self-correcting: it removes demand and adds
    supply in the same swap. Combo pieces are held back, because the combo
    planner may be recommending the other half of the same line.

    Castability alone is still a weak cut signal: a card can be hard to cast
    and still be load-bearing. Role and synergy annotation is what turns this
    from a shortlist into a recommendation.
    """
    # Asking for zero cuts must yield zero. The loop appends before it checks
    # its limit, so `n=0` returned ONE cut -- "remove this card" paired with
    # nothing to put in its place. Unreachable until source counting was fixed
    # and a deck could finally need no lands at all.
    if n <= 0:
        return []
    protected = _combo_pieces(conn, deck_id)
    rows = [r for r in mana.castability(conn, deck_id)
            if not r["is_commander"] and r["p"] < 0.75]
    out = []
    for r in rows:
        oid = conn.execute("SELECT oracle_id FROM card WHERE name=?",
                           (r["name"],)).fetchone()
        if oid and oid[0] in protected:
            continue
        out.append({"name": r["name"], "cost": r["cost"], "p": r["p"]})
        if len(out) >= n:
            break
    return out


def plan(conn: sqlite3.Connection, deck_id: int, budget: float | None = None,
         swaps: int = 5) -> dict:
    """A concrete land plan.

    A deck below its legal size has empty slots to fill. A deck already at size
    has none, so the only honest recommendation is a SWAP -- and proposing adds
    without cuts there was a bug that happily spent $343 on a full deck.
    """
    # The MAINDECK, and the size that format actually wants. This read every
    # zone (so a 60-card Modern deck measured 75 with its sideboard) against a
    # hardcoded 100, and gave every non-Commander deck zero empty slots. The
    # maths that fixed it now lives in `formats.slots`, because two OTHER call
    # sites still had the original bug.
    from . import formats
    rules = formats.get(conn.execute(
        "SELECT format FROM deck WHERE id=?", (deck_id,)).fetchone()[0])
    fmt = rules.name.lower()
    empty, _ = formats.slots(conn, deck_id)
    take = empty if empty else swaps
    need = deficits(conn, deck_id)

    picks, spend = [], 0.0
    for c in candidates(conn, deck_id, limit=80, fmt=fmt):
        if len(picks) >= take:
            break
        cost = 0.0 if c["owned"] else (c["price"] or 0.0)
        if budget is not None and spend + cost > budget:
            continue
        picks.append(c)
        spend += cost

    cuts = [] if empty else cut_candidates(conn, deck_id, len(picks))
    return {"mode": "fill" if empty else "swap", "empty_slots": empty,
            "deficits": need, "picks": picks, "cuts": cuts,
            "spend": round(spend, 2)}

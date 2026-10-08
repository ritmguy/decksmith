"""Colored-source math (Karsten-style hypergeometric).

Deck size and land count answer "will I hit land drops". They say nothing about
"can I cast this specific spell", which is where mana bases actually fail.
This module answers the second question per card.

Assumptions are deliberately strict and stated: on the play, no mulligan,
casting exactly on curve, 90% target. Absolute source requirements are therefore
an UPPER bound; the reliable signal is the ranking and the extreme outliers.
"""
from __future__ import annotations

import json
import re
import sqlite3
from functools import lru_cache
from math import comb
from typing import Iterable

from .cards import land_sql, nonland_sql

LAND = land_sql("c")
NONLAND = nonland_sql("c")

COLORS = ("W", "U", "B", "R", "G")
TARGET = 0.90
PIP_RE = re.compile(r"\{([^}]+)\}")


def cards_seen(turn: int, on_play: bool = True) -> int:
    """Opening 7 plus one draw per turn after the first (on the play)."""
    return 7 + max(0, turn - 1) + (0 if on_play else 1)


@lru_cache(maxsize=None)
def p_have(k: int, seen: int, sources: int, pop: int) -> float:
    """P(at least k of `sources` appear among `seen` cards drawn from `pop`)."""
    if k <= 0:
        return 1.0
    if sources < k or seen < k:
        return 0.0
    seen = min(seen, pop)
    miss = sum(comb(sources, i) * comb(pop - sources, seen - i) / comb(pop, seen)
               for i in range(k) if 0 <= seen - i <= pop - sources)
    return 1.0 - miss


@lru_cache(maxsize=None)
def sources_needed(k: int, seen: int, pop: int, target: float = TARGET) -> int:
    """Minimum sources for `target` reliability -- the Karsten table, computed."""
    for s in range(k, pop + 1):
        if p_have(k, seen, s, pop) >= target:
            return s
    return pop


def _face_pips(cost: str) -> dict[str, int]:
    out = {c: 0 for c in COLORS}
    for sym in PIP_RE.findall(cost or ""):
        if sym in out:
            out[sym] += 1
        elif "/" in sym and "P" not in sym:
            continue                      # hybrid: strictly easier, skip
    return {c: n for c, n in out.items() if n}


def faces(mana_cost: str | None) -> list[dict[str, int]]:
    """Pip requirements per castable face.

    Split / MDFC costs arrive as "{2}{W} // {3}{W}". Those are alternative
    costs -- you cast one side -- so parsing the whole string would double-count
    every pip and wrongly condemn the card as uncastable.
    """
    parts = [p.strip() for p in (mana_cost or "").split("//") if p.strip()]
    return [_face_pips(p) for p in parts] or [{}]


def pips(mana_cost: str | None) -> dict[str, int]:
    """Pips of the single cheapest-to-cast face (fewest total coloured pips)."""
    return min(faces(mana_cost), key=lambda f: sum(f.values()))


BASIC_TYPES = ("Plains", "Island", "Swamp", "Mountain", "Forest")
_FETCH_RE = re.compile(r"search your library for (.{0,80}?) card", re.I | re.S)


def fetch_types(oracle_text: str | None) -> tuple[list[str], bool] | None:
    """(land types this card can search out, basics only?) or None.

    `produced_mana` is empty for every fetchland -- Arid Mesa taps for
    nothing -- so a naive source count sees a Modern mana base as a third of
    its real size. What a fetch is worth is DECK-DEPENDENT: Arid Mesa is a red
    source in a deck holding a Mountain-typed land and a blank in one that
    does not, which is why this returns the types and lets the caller resolve
    them against the actual list.
    """
    text = oracle_text or ""
    m = _FETCH_RE.search(text)
    # A search that puts the land in your HAND or graveyard is not a mana
    # source on curve; only one that puts it onto the battlefield is.
    if not m or "onto the battlefield" not in text.lower():
        return None
    frag = m.group(1)
    basics_only = bool(re.search(r"\bbasic\b", frag, re.I))
    named = [t for t in BASIC_TYPES if re.search(rf"\b{t}\b", frag, re.I)]
    if named:                       # "a Mountain or Plains card"
        return named, basics_only
    if re.search(r"\bland\b", frag, re.I):     # "a basic land card"
        return list(BASIC_TYPES), basics_only
    return None


@lru_cache(maxsize=4096)
def _fetch_types_once(oracle_text: str | None) -> tuple[tuple[str, ...], bool] | None:
    """`fetch_types`, remembered per rules text and returned immutable.

    A field reading asks it of every fetchland in every deck -- 48,501 times
    for one pass over Modern, which was 0.93s of regex for the same few dozen
    texts."""
    found = fetch_types(oracle_text)
    return (tuple(found[0]), found[1]) if found else None


def source_counts(conn: sqlite3.Connection, deck_id: int) -> dict[str, int]:
    """Maindeck sources of each colour, COUNTING COPIES.

    Two Commander-singleton assumptions used to live here, both invisible in a
    format where every quantity is 1 and both roughly halving the count in
    constructed:

      * quantity was ignored, so `4 Sacred Foundry` counted as ONE source;
      * fetchlands produce no mana of their own and counted as nothing, in a
        format where ten of twenty-two lands are fetches.

    Maindeck, not "everything but the commander": a sideboard land is not a
    source for a turn-three cast.
    """
    return count_sources(conn.execute(
        f"""SELECT dc.quantity, c.produced_mana, c.subtypes, c.type_line,
                   {FRONT_TEXT_SQL}
            FROM deck_card dc JOIN card c USING(oracle_id)
            WHERE dc.deck_id=? AND dc.zone='main'""", (deck_id,)))


def _json_list(v) -> list:
    """A JSON array column, or the list a caller already parsed."""
    if isinstance(v, (list, tuple, set, frozenset)):
        return list(v)
    return json.loads(v or "[]")


# The text of the face a card is CAST as. `card.oracle_text` is empty for the
# 3,212 double-faced, split and adventure cards, whose faces live in
# `card_face`; a check that read only the column would drop Birgi, Esika and
# Kessig Naturalist, which make mana from their front faces.
FRONT_TEXT_SQL = ("COALESCE(NULLIF(c.oracle_text, ''), (SELECT f.oracle_text FROM "
                  "card_face f WHERE f.oracle_id = c.oracle_id ORDER BY f.face_index "
                  "LIMIT 1), '')")


def _casts_as_source(type_line: str | None, front_text: str | None) -> bool:
    """Whether a card with `produced_mana` is a colour source when you cast it.

    Lands always are. A nonland card is when the face you cast can make mana:
    rocks, dorks and Utopia Sprawl ("adds an additional one mana") count, as
    the Commander bands calibrated against them always have. Scryfall's
    `produced_mana` also lists mana a card makes on its OTHER face or under a
    condition: Tamiyo, Inquisitive Student reads [W,U,B,R,G] because her
    flipped side's -3 can "add one mana of any color" if the returned card is
    green. Counted, she made every deck running her a source of all five
    colours -- found on the first live Brew turn, 2026-10-08, when a Dimir
    draft read 27 blue and 5 white sources against 23 and 0 in its lands. 77
    cards are like that, in 1,878 of 22,133 tournament decks (8.5%), mostly
    Tamiyo (853) and Esper Origins (636).
    """
    if "land" in (type_line or "").lower():
        return True
    return "add" in (front_text or "").lower()


def count_sources(rows: Iterable) -> dict[str, int]:
    """Sources of each colour in ONE list of cards: `source_counts` without the
    query, so a list that is not a `deck_card` deck counts the same way.

    Each row is `(quantity, produced_mana, subtypes, type_line, oracle_text)`;
    the two JSON columns may arrive already parsed. `oracle_text` must be the
    FACE YOU CAST (`FRONT_TEXT_SQL`), because a nonland card counts only when
    that face can make mana -- see `_casts_as_source`. Split out 2026-10-08 for
    Brew's reach (plans/brew.md), which reads the median blue sources of every
    archetype in a 15,409-deck Modern field -- and a second copy of the fetch
    logic is how the field and the deck page would come to disagree about the
    same mana base.
    """
    out = {c: 0 for c in COLORS}
    producers: list[tuple[set, bool, list[str]]] = []
    fetchers: list[tuple[int, set, bool]] = []

    for qty, produced_mana, subtypes, type_line, oracle_text in rows:
        qty = qty or 1
        produced = [c for c in _json_list(produced_mana) if c in out]
        if produced and not _casts_as_source(type_line, oracle_text):
            produced = []
        if produced:
            for col in produced:
                out[col] += qty
            producers.append((set(_json_list(subtypes)),
                              "basic" in (type_line or "").lower(), produced))
        elif "land" in (type_line or "").lower():
            found = _fetch_types_once(oracle_text)
            if found:
                fetchers.append((qty, set(found[0]), found[1]))

    # A fetch is worth the colours it can actually reach IN THIS DECK.
    for qty, types, basics_only in fetchers:
        reach: set[str] = set()
        for subtypes, is_basic, produced in producers:
            if basics_only and not is_basic:
                continue
            if subtypes & types:
                reach.update(produced)
        for col in reach:
            out[col] += qty
    return out


def library_size(conn: sqlite3.Connection, deck_id: int) -> int:
    """The library you actually draw from: the MAINDECK.

    This was `zone != 'commander'`, which is the same thing in Commander and
    wrong everywhere else. In Modern it counted the 15-card sideboard into a
    60-card library, so every hypergeometric probability was computed against
    75 cards -- understating every one of them -- and `maybe` board cards
    leaked in on both. Naming the zone we mean fixes all of it and changes
    nothing for Commander, where the 99 are all `main`.

    NOT `formats.SIZE_ZONES`, and the difference is one card. In play the
    library IS the deck -- it is the same cards -- minus whatever does not
    start there: the sideboard, and in Commander the commander itself, which
    begins in the command zone. So deck size counts `main` + `commander` (100)
    while the library you draw from is `main` alone (99). Every hypergeometric
    figure here is a probability about drawing, so it has to be the 99.
    """
    return conn.execute(
        "SELECT COALESCE(SUM(quantity),0) FROM deck_card WHERE deck_id=? AND zone='main'",
        (deck_id,)).fetchone()[0]


def castability(conn: sqlite3.Connection, deck_id: int) -> list[dict]:
    """Per-spell on-curve castability, worst colour first."""
    pop = library_size(conn, deck_id)
    src = source_counts(conn, deck_id)
    out = []
    from .formats import SIZE_ZONES
    marks = ",".join("?" * len(SIZE_ZONES))
    for name, cost, mv, zone in conn.execute(
            f"""SELECT c.name, c.mana_cost, c.mana_value, dc.zone
               FROM deck_card dc JOIN card c USING(oracle_id)
               WHERE dc.deck_id=? AND dc.zone IN ({marks})
                 AND c.mana_cost IS NOT NULL AND c.mana_cost != ''
                 AND {NONLAND}""", (deck_id, *SIZE_ZONES)):
        turn = max(1, int(mv or 1))
        seen = cards_seen(turn)
        # Evaluate every face; the card is as castable as its EASIEST face.
        best = None
        for need in faces(cost):
            if not need:
                continue
            worst = None
            for col, k in need.items():
                p = p_have(k, seen, src.get(col, 0), pop)
                row = {"name": name, "cost": cost, "turn": turn, "color": col,
                       "pips": k, "have": src.get(col, 0),
                       "want": sources_needed(k, seen, pop), "p": p,
                       "is_commander": zone == "commander"}
                if worst is None or p < worst["p"]:
                    worst = row
            if worst and (best is None or worst["p"] > best["p"]):
                best = worst
        if best:
            out.append(best)
    out.sort(key=lambda r: r["p"])
    return out

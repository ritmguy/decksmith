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

import re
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
    `POST /api/brew` answers 400 -- so this raising means a boundary check was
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


# ------------------------------------------------------------- commanders
#
# brew-merge E1. Nothing checked "legendary" before 2026-11-05, not even Build:
# `verify_draft` asked for a `Commander` section and took whatever stood in
# it. Brew now builds Commander decks a batch at a time, so the command zone
# is filled by a `propose` like any other card, and the engine has to know a
# commander when it sees one.
#
# The rule is read off the CARD, two ways, either one enough:
#
# - MTGJSON's `leadershipSkills` (`card.leadership`), the data. It knows the
#   cases a type line does not: Grist, the Hunger Tide, and the legendary
#   Vehicles and Spacecraft the 2025 rule change made commanders.
# - The front face's type line (a legendary creature; in Brawl also a
#   planeswalker) or rules text that says it "can be your commander". It knows
#   what the data has not caught up with.
#
# MEASURED 2026-11-05 on the live corpus: the two agree on 3,931 commanders;
# the data alone adds 38 (37 legendary Vehicles/Spacecraft, and Grist); the
# type line alone adds 82 Commander-legal legendary creatures whose
# `leadership` is still NULL (Thalia, the Survivor; Yuriko, Hope from the
# Shadows). A meld result is never one: it has no mana cost and no way to be
# cast from the command zone.

_PARTNER_WITH = re.compile(r"^Partner with ([^(\n]+?)\s*(?:\(|$)", re.M)
_PARTNER_KIND = re.compile(r"^Partner\s*[—-]\s*([^(\n]+?)\s*(?:\(|$)", re.M)
_PARTNER = re.compile(r"^Partner\s*(?:\(|$)", re.M)
_FRIENDS = re.compile(r"^Friends forever\s*(?:\(|$)", re.M | re.I)
_CHOOSE_BACKGROUND = re.compile(r"^Choose a Background", re.M | re.I)
_COMPANION = re.compile(r"^Doctor's companion", re.M | re.I)


def _front(type_line: str | None) -> tuple[list[str], list[str]]:
    """(types and supertypes, subtypes) of a card's front face."""
    face = (type_line or "").split(" // ")[0]
    left, _, right = face.partition("—")
    return left.split(), right.split()


def command_facts(row) -> dict:
    """What one card can do in a command zone, from a row with `name`,
    `type_line`, `text` (faces filled in), `leadership` (JSON or None),
    `layout`, `mana_cost` and `power`. Pure, so `brew.read_intent` can build
    its commander index with the same rule `commander_problems` checks.

    {commander, brawl: can lead a deck alone in that format,
     partner: "any" | "with:<name>" | "kind:<quality>" | None,
     background: is a Background, chooses: says Choose a Background,
     companion: Doctor's companion, doctor: a Time Lord Doctor}"""
    import json as _json
    sup, sub = _front(row["type_line"])
    text = row["text"] or ""
    try:
        lead = _json.loads(row["leadership"]) if row["leadership"] else {}
    except (TypeError, ValueError):
        lead = {}
    melded = row["layout"] == "meld" and not row["mana_cost"]
    legendary = "Legendary" in sup
    creature = legendary and "Creature" in sup
    # The 2025 rule, for the cards the data has not reached yet: a legendary
    # Vehicle or Spacecraft that has power and toughness.
    craft = legendary and ("Vehicle" in sub or "Spacecraft" in sub) \
        and row["power"] is not None
    says = "can be your commander" in text.lower()
    base = not melded and (creature or craft or says or bool(lead.get("commander")))
    walker = legendary and "Planeswalker" in sup
    partner = None
    m = _PARTNER_WITH.search(text)
    if m:
        partner = "with:" + m.group(1).strip().rstrip(".").lower()
    elif (m := _PARTNER_KIND.search(text)):
        partner = "kind:" + m.group(1).strip().lower()
    elif _FRIENDS.search(text):
        partner = "kind:friends forever"
    elif _PARTNER.search(text):
        partner = "any"
    return {"commander": base,
            "brawl": base or (not melded and (walker or bool(lead.get("brawl")))),
            "partner": partner,
            "background": legendary and "Enchantment" in sup and "Background" in sub,
            "chooses": bool(_CHOOSE_BACKGROUND.search(text)),
            "companion": bool(_COMPANION.search(text)),
            "doctor": "Time" in sub and "Lord" in sub and "Doctor" in sub}


def command_rows(conn: sqlite3.Connection, oids: list[str]) -> dict[str, sqlite3.Row]:
    """The rows `command_facts` reads, for these cards."""
    from .cardtext import text_sql
    oids = list(dict.fromkeys(o for o in oids if o))
    if not oids:
        return {}
    marks = ",".join("?" * len(oids))
    cur = conn.execute(
        f"""SELECT c.oracle_id, c.name, c.type_line, {text_sql('c')} AS text,
                   c.leadership, c.layout, c.mana_cost, c.power
              FROM card c WHERE c.oracle_id IN ({marks})""", oids)
    cols = [d[0] for d in cur.description]
    return {r[0]: dict(zip(cols, r)) for r in cur.fetchall()}


def _pairs(a: dict, b: dict, an: str, bn: str) -> bool:
    """Do two cards make one legal pair of commanders?"""
    if a["partner"] == "any" and b["partner"] == "any":
        return True
    if (a["partner"] or "").startswith("kind:") and a["partner"] == b["partner"]:
        return True
    if (a["partner"] == "with:" + bn.lower() and b["partner"] == "with:" + an.lower()):
        return True
    if (a["chooses"] and b["background"]) or (b["chooses"] and a["background"]):
        return True
    return (a["companion"] and b["doctor"]) or (b["companion"] and a["doctor"])


def commander_problems(conn: sqlite3.Connection, fmt: str,
                       cards: list[dict]) -> list[dict]:
    """Every problem with `cards` as this deck's command zone: [{code,
    oracle_id, name, detail}], [] when they are a legal commander or pair.
    `cards` are {oracle_id, name?} -- the zone as it stands or will stand. An
    EMPTY zone is no problem here: a draft may not have chosen yet, and the
    caller says what that means for it.

    The second function in this module to read the database, after `slots`,
    for the same reason: "what may lead a deck" is a fact about the format
    (Brawl adds planeswalkers), and one answer here is what stops Brew's
    propose check, the start page's reader and the seed at create from
    inventing three.

    Codes: NOT_A_COMMANDER (alone, or one of a pair), TOO_MANY (three or
    more), NOT_A_PAIR (two that may not share the zone), NO_COMMAND_ZONE (a
    format with no commander at all)."""
    rules = get(fmt)
    oids = list(dict.fromkeys(c.get("oracle_id") for c in cards if c.get("oracle_id")))
    if not oids:
        return []
    rows = command_rows(conn, oids)
    name = {o: (rows[o]["name"] if o in rows else next(
        (c.get("name") for c in cards if c.get("oracle_id") == o), o)) for o in oids}
    if not rules.has_commander:
        return [{"code": "NO_COMMAND_ZONE", "oracle_id": o, "name": name[o],
                 "detail": f"{rules.name} has no commander"} for o in oids]
    if len(oids) > 2:
        return [{"code": "TOO_MANY", "oracle_id": None, "name": ", ".join(name.values()),
                 "detail": f"{len(oids)} commanders: a deck has one, or two that pair "
                           "(Partner, Partner with, or a Background)"}]
    facts = {o: command_facts(rows[o]) for o in oids if o in rows}
    key = "brawl" if fmt.lower() == "brawl" else "commander"
    what = ("a legendary creature or planeswalker" if key == "brawl"
            else "a legendary creature")
    out = []
    if len(oids) == 1:
        o = oids[0]
        f = facts.get(o)
        if f and f["background"]:
            out.append({"code": "NOT_A_COMMANDER", "oracle_id": o, "name": name[o],
                        "detail": f"{name[o]} is a Background: it leads only beside a "
                                  "commander that says Choose a Background"})
        elif not f or not f[key]:
            out.append({"code": "NOT_A_COMMANDER", "oracle_id": o, "name": name[o],
                        "detail": f"{name[o]} is not {what}, so it cannot be your "
                                  "commander"})
        return out
    a, b = oids
    fa, fb = facts.get(a), facts.get(b)
    for o, f in ((a, fa), (b, fb)):
        if not f or not (f[key] or f["background"]):
            out.append({"code": "NOT_A_COMMANDER", "oracle_id": o, "name": name[o],
                        "detail": f"{name[o]} is not {what}, so it cannot be your "
                                  "commander"})
    if out:
        return out
    if not _pairs(fa, fb, name[a].split(" // ")[0], name[b].split(" // ")[0]):
        out.append({"code": "NOT_A_PAIR", "oracle_id": b, "name": name[b],
                    "detail": f"{name[a]} and {name[b]} cannot share the command zone: "
                              "two commanders both need Partner (or the same Partner "
                              "kind), name each other with Partner with, or be a "
                              "Choose a Background creature and a Background"})
    return out

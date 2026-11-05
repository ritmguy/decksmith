"""Archetype classification.

3,718 decks with no notion of "Boros Energy" is a card census, not a metagame.
Definitions come from Badaro/MTGOFormatData as a small rule DSL, evaluated
locally -- so re-matching after a schema change costs nothing, and a deck's
classification is always explainable by the conditions it satisfied.

The DSL, enumerated from all 130 Modern definitions rather than inferred from
one example:

    InMainboard                 every listed card in the mainboard
    OneOrMoreInMainboard        at least one
    TwoOrMoreInMainboard        at least two
    InSideboard                 every listed card in the sideboard
    InMainOrSideboard           every listed card in either
    OneOrMoreInMainOrSideboard  at least one, either zone
    TwoOrMoreInMainOrSideboard  at least two, either zone
    DoesNotContain              none of them anywhere
    DoesNotContainMainboard     none of them in the mainboard

All conditions must hold. Decks matching nothing fall through to colour-based
fallbacks, and then to "unmatched" -- which is a number worth watching, since a
rising unmatched share means the definitions have gone stale.
"""
from __future__ import annotations

import json
import re
import sqlite3
import urllib.request
from . import db

REPO = "Badaro/MTGOFormatData"
API = "https://api.github.com"
RAW = f"https://raw.githubusercontent.com/{REPO}/master/Formats"
HEADERS = {"User-Agent": "decksmith/0.1 (personal deck analysis tool)"}

COLOR_ORDER = "WUBRG"
GUILD = {
    "W": "Mono-White", "U": "Mono-Blue", "B": "Mono-Black", "R": "Mono-Red",
    "G": "Mono-Green", "WU": "Azorius", "UB": "Dimir", "BR": "Rakdos",
    "RG": "Gruul", "WG": "Selesnya", "WB": "Orzhov", "UR": "Izzet",
    "BG": "Golgari", "WR": "Boros", "UG": "Simic", "WUB": "Esper",
    "UBR": "Grixis", "BRG": "Jund", "WRG": "Naya", "WUG": "Bant",
    "WBG": "Abzan", "WUR": "Jeskai", "UBG": "Sultai", "WBR": "Mardu",
    "URG": "Temur", "WUBR": "Yore", "WUBG": "Witch", "WURG": "Ink",
    "WBRG": "Dune", "UBRG": "Glint", "WUBRG": "5c", "": "Colorless",
}


def _get(url: str):
    req = urllib.request.Request(url, headers=HEADERS)
    return urllib.request.urlopen(req, timeout=60).read()


def fetch(fmt: str) -> tuple[list[dict], str]:
    """(definitions, source sha). Two API calls plus one raw fetch per file."""
    sha = json.loads(_get(f"{API}/repos/{REPO}/commits?per_page=1"))[0]["sha"]
    tree_sha = next(
        e["sha"] for e in json.loads(_get(f"{API}/repos/{REPO}/contents/Formats"))
        if e["name"] == fmt)
    tree = json.loads(_get(f"{API}/repos/{REPO}/git/trees/{tree_sha}?recursive=1"))
    out = []
    for e in tree["tree"]:
        p = e["path"]
        if e["type"] != "blob" or not p.endswith(".json"):
            continue
        if not (p.startswith("Archetypes/") or p.startswith("Fallbacks/")):
            continue
        raw = _get(f"{RAW}/{fmt}/{p}")
        try:
            # utf-8-sig: some files carry a BOM, and one helper file in the
            # repo is not valid JSON at all -- skip rather than abort the run.
            d = json.loads(raw.decode("utf-8-sig"))
        except json.JSONDecodeError:
            continue
        d["_kind"] = "fallback" if p.startswith("Fallbacks/") else "archetype"
        out.append(d)
    return out, sha


def store(conn: sqlite3.Connection, defs: list[dict], sha: str,
          fmt: str) -> int:
    conn.executemany(
        """INSERT OR REPLACE INTO archetype
           (format, name, kind, include_color, definition, source_sha)
           VALUES (?,?,?,?,?,?)""",
        [(fmt, d.get("Name"), d["_kind"], int(bool(d.get("IncludeColorInName"))),
          json.dumps(d), sha) for d in defs if d.get("Name")])
    conn.commit()
    return len(defs)


# ------------------------------------------------------------------ matching

def _check(cond: dict, main: set[str], side: set[str]) -> bool:
    cards = {c.lower() for c in cond.get("Cards") or []}
    t = cond.get("Type")
    both = main | side
    if t == "InMainboard":
        return cards <= main
    if t == "OneOrMoreInMainboard":
        return bool(cards & main)
    if t == "TwoOrMoreInMainboard":
        return len(cards & main) >= 2
    if t == "InSideboard":
        return cards <= side
    if t == "InMainOrSideboard":
        return cards <= both
    if t == "OneOrMoreInMainOrSideboard":
        return bool(cards & both)
    if t == "TwoOrMoreInMainOrSideboard":
        return len(cards & both) >= 2
    if t == "DoesNotContain":
        return not (cards & both)
    if t == "DoesNotContainMainboard":
        return not (cards & main)
    return False          # unknown condition type: fail closed, never guess


def matches(defn: dict, main: set[str], side: set[str]) -> bool:
    conds = defn.get("Conditions") or []
    return bool(conds) and all(_check(c, main, side) for c in conds)


def fallback_score(defn: dict, main: set[str], side: set[str]) -> int:
    """Overlap with a fallback's CommonCards.

    Fallbacks carry no Conditions -- they are similarity buckets, matched by
    how many of their characteristic cards a deck runs. Treating them like
    rule-based archetypes made every one of them fail silently.
    """
    common = {c.lower() for c in defn.get("CommonCards") or []}
    return len(common & (main | side))


def colour_name(colors: set[str]) -> str:
    key = "".join(c for c in COLOR_ORDER if c in colors)
    return GUILD.get(key, key or "Colorless")


_SYMBOL = re.compile(r"\{([^}]*)\}")
_REMINDER = re.compile(r"\([^)]*\)")


def card_colours(identity: str | None, mana_cost: str | None,
                 oracle_text: str | None) -> set[str]:
    """What one MAIN-deck card says about the deck's colours: its colour
    identity, less any colour it shows only as Phyrexian mana.

    The deck's colours are the union of this over its main deck -- never the
    sideboard (`classify_all`). Phyrexian mana is the other half. Mutagenic
    Growth ({G/P}) is a free pump in Izzet Prowess, paid with 2 life. 892
    Modern decks ran it main with no green source at all, no Stomping Ground
    and no Forest, and were named "Temur Aggro": 1,050 Modern decks in all
    took a colour they never paid. Standard had none (2026-11-05). A colour
    that also shows as a real symbol stays, as with Jace, the Perfected Mind's
    {U}{U/P}. So does one that a main-deck LAND carries: a Dismember splash
    beside a Blood Crypt is a black deck.

    Colour IDENTITY, not `colors`. The card-level `colors` is [] on all 394
    transform and 99 modal_dfc cards, Ajani, Nacatl Pariah among them, and on
    every land. It is still G on Mutagenic Growth. Switching would have moved
    2,799 more Modern decks, Izzet Aggro back to Temur among them. Lands
    count, because the mana base is the colours a deck actually plays.
    Dropping them moved 973 Modern decks, 363 of them Amulet Titan lists
    (Simic Growth Chamber, Gruul Turf, Tolaria West) to "Mono-Green".

    Reminder text is stripped before reading symbols, as identity itself is.
    Every Phyrexian card's reminder says "{B/P} can be paid with either {B} or
    2 life", and that {B} would read as a real black symbol. A DFC keeps its
    whole identity: its cost and text live on its faces, NULL here, so this
    can only leave it as it was.
    """
    if not identity:
        return set()
    out = set(json.loads(identity))
    raw = f"{mana_cost or ''} {oracle_text or ''}"
    if "/P}" not in raw:
        return out
    paid: set[str] = set()
    life: set[str] = set()
    for sym in _SYMBOL.findall(f"{mana_cost or ''} {_REMINDER.sub('', oracle_text or '')}"):
        parts = sym.split("/")
        (life if "P" in parts else paid).update(p for p in parts if p in COLOR_ORDER)
    return out - (life - paid)


def definitions(conn: sqlite3.Connection, fmt: str) -> tuple[list, list]:
    """(specific, fallback) definitions for a format, each `(name, inc, defn)`."""
    rows = conn.execute(
        "SELECT name, kind, include_color, definition FROM archetype WHERE format=?",
        (fmt,)).fetchall()
    return ([(r["name"], r["include_color"], json.loads(r["definition"]))
             for r in rows if r["kind"] == "archetype"],
            [(r["name"], r["include_color"], json.loads(r["definition"]))
             for r in rows if r["kind"] == "fallback"])


def assign(specific: list, fallbacks: list, main: set[str], side: set[str],
           colors: set[str]) -> tuple[str, str]:
    """One deck's (archetype, kind). Specific first, then colour fallbacks.

    Extracted so a USER's deck is classified by exactly the code that labelled
    the 19,003 ingested ones. Role bands are read out of the field per
    archetype, so a user deck landing in a different bucket than an identical
    tournament deck would compare it against the wrong population -- the
    quietest possible way to be wrong.

    `colors` names the archetype ("Energy" becomes "Boros Energy"), so it must
    be the MAIN deck's `card_colours`. Both callers build it that way.
    """
    for nm, inc, d in specific:
        if matches(d, main, side):
            return (f"{colour_name(colors)} {nm}" if inc else nm), "archetype"
    if fallbacks:
        best = max(fallbacks, key=lambda f: fallback_score(f[2], main, side))
        if fallback_score(best[2], main, side) >= 2:
            nm, inc = best[0], best[1]
            return (f"{colour_name(colors)} {nm}" if inc else nm), "fallback"
    return f"{colour_name(colors)} Unknown", "unmatched"


def _aliases(name: str) -> set[str]:
    """Every spelling of a card name a definition might use, lowercased.

    The field path compares definitions against `meta_deck_card.card_name` --
    raw MTGO/melee spellings, the same family the definitions are written in.
    A user's deck has corpus names instead, and the two disagree on exactly the
    cases `names._key` and its aliases exist for: the corpus writes `Wear // Tear`
    where a definition writes `Wear/Tear`, and a decklist names a DFC by its
    front face alone. Expanding the DECK side to every spelling keeps this
    contained to the user path -- folding the definitions instead would change
    how 19,003 already-classified decks match.
    """
    n = name.strip().lower()
    out = {n}
    if "//" in n:
        parts = [p.strip() for p in n.split("//")]
        out.add("/".join(parts))
        out.add("//".join(parts))
        out.add(parts[0])          # decklists name a DFC by its front face
    return out


def candidates(conn: sqlite3.Connection, fmt: str,
               min_decks: int = 0) -> list[dict]:
    """Archetypes a person could pick from, most-played first.

    Only the ones the matcher placed CONFIDENTLY in the field: a colour
    fallback is a similarity bucket, and offering "Azorius Unknown" as a choice
    would let someone opt in to a population that is not an archetype.
    """
    return [{"archetype": r[0], "decks": r[1]} for r in conn.execute("""
        SELECT d.archetype, COUNT(*) n FROM meta_deck d
        JOIN meta_event e ON e.id = d.event_id
        WHERE e.format = ? AND d.archetype_kind = 'archetype'
          AND d.archetype IS NOT NULL
        GROUP BY d.archetype HAVING n >= ? ORDER BY n DESC""",
        (fmt, min_decks))]


def declared(conn: sqlite3.Connection, deck_id: int) -> str | None:
    row = conn.execute("SELECT archetype FROM deck WHERE id=?", (deck_id,)).fetchone()
    return (row[0] or None) if row else None


def declare(conn: sqlite3.Connection, deck_id: int, archetype: str | None,
            fmt: str) -> dict:
    """Record what a PERSON says this deck is, or clear it back to the guess.

    Validated against the field rather than accepted as free text. The whole
    point of the override is to read a band out of a real population, and a
    name with no decks behind it would silently produce no band at all -- the
    same dead end it was set to escape, one step further from the cause.
    """
    if archetype:
        known = {c["archetype"] for c in candidates(conn, fmt)}
        if archetype not in known:
            raise ValueError(f"no {fmt} archetype named {archetype!r} in the field")
    # Also not a deck_card write, so the trigger cannot see it either.
    from datetime import datetime, timezone
    conn.execute("UPDATE deck SET archetype=?, updated_at=? WHERE id=?",
                 (archetype, datetime.now(timezone.utc).isoformat(), deck_id))
    conn.commit()
    return classify_deck(conn, deck_id, fmt)


def classify_deck(conn: sqlite3.Connection, deck_id: int,
                  fmt: str) -> dict:
    """What archetype one of the USER's decks is, and how confidently.

    `kind` is the whole point of the return: "declared" (a person said so),
    "archetype" (the matcher is sure), "fallback" (a colour bucket, which is
    not an archetype), "unmatched", or "unavailable" (no definitions ingested
    for this format at all). Only the first two are safe to read a role band
    from, and the last three want different things said to the reader.

    `deck` and `deck_card` exist on both sides of the attach, so this reads
    main.deck -- the user's -- deliberately and without a prefix.
    """
    said = declared(conn, deck_id)
    if said:
        return {"archetype": said, "kind": "declared"}
    specific, fallbacks = definitions(conn, fmt)
    if not specific and not fallbacks:
        return {"archetype": None, "kind": "unavailable"}
    main: set[str] = set()
    side: set[str] = set()
    colors: set[str] = set()
    for name, zone, ci, cost, text in conn.execute("""
            SELECT c.name, dc.zone, c.color_identity, c.mana_cost, c.oracle_text
            FROM deck_card dc JOIN card c ON c.oracle_id = dc.oracle_id
            WHERE dc.deck_id = ?""", (deck_id,)):
        if zone == "maybe":
            continue
        if zone == "side":
            side.update(_aliases(name))
        else:
            # Colours from the main deck alone, the same rule as the field
            # (`classify_all`): a Boros list's sideboard Surgical Extraction
            # must not make it the Mardu deck it would be compared against.
            main.update(_aliases(name))
            colors |= card_colours(ci, cost, text)
    hit, kind = assign(specific, fallbacks, main, side, colors)
    return {"archetype": hit, "kind": kind}


def classify_all(conn: sqlite3.Connection, fmt: str) -> dict:
    """Assign every ingested deck of `fmt` an archetype.

    Specific archetypes are tried before colour fallbacks, and the two are
    recorded separately: a rising fallback/unmatched share is the signal that
    the definitions have gone stale relative to the format.

    The colour in the name comes from the MAIN deck only. Until 2026-11-05 it
    was the union over all 75 cards, and Modern's 985 "Mardu Energy" decks
    were mostly Boros: 870 cast no black main-deck spell and carried a
    sideboard Surgical Extraction ({B/P}, identity B). Boros Energy had 524,
    and 1,406 after the fix; Mardu Energy kept 121. Sideboard-only
    colours renamed 3,467 of 18,160 Modern decks and 206 of 8,040 Standard
    ones. Yore Blink was Esper Blink with High Noon in the sideboard (563).
    Naya and Dune Ponza were Boros Ponza with Kaheera, a sideboard companion
    (385). The 8 of the 870 still called Mardu run a black land in the main
    deck (Godless Shrine in all 8, Blood Crypt too in 6), a mana base built
    for a black sideboard (Thoughtseize in 7 of them). Sideboarding never
    changes which bucket a deck is compared against.
    """
    specific, fallbacks = definitions(conn, fmt)

    decks = conn.execute("""SELECT d.id FROM meta_deck d
        JOIN meta_event e ON e.id=d.event_id WHERE e.format=?""", (fmt,)).fetchall()
    stats = {"archetype": 0, "fallback": 0, "unmatched": 0}
    updates = []
    for (did,) in decks:
        main, side, colors = set(), set(), set()
        for name, zone, ci, cost, text in conn.execute("""
                SELECT m.card_name, m.zone, c.color_identity, c.mana_cost, c.oracle_text
                FROM meta_deck_card m LEFT JOIN card c ON c.oracle_id=m.oracle_id
                WHERE m.deck_id=?""", (did,)):
            if zone == "main":
                main.add(name.lower())
                colors |= card_colours(ci, cost, text)
            else:
                side.add(name.lower())
        hit, kind = assign(specific, fallbacks, main, side, colors)
        stats[kind] += 1
        updates.append((hit, kind, did))
    conn.executemany("UPDATE meta_deck SET archetype=?, archetype_kind=? WHERE id=?",
                     updates)
    conn.commit()
    db.touch_corpus()   # fills archetype in place; no COUNT(*) moves
    return stats


def breakdown(conn: sqlite3.Connection, fmt: str,
              limit: int = 20, winners_only: bool = False) -> list[dict]:
    sql = """SELECT d.archetype, d.archetype_kind, COUNT(*) n,
                    SUM(CASE WHEN d.wins > COALESCE(d.losses,0) THEN 1 ELSE 0 END) won
             FROM meta_deck d JOIN meta_event e ON e.id=d.event_id
             WHERE e.format=? AND d.archetype IS NOT NULL"""
    if winners_only:
        sql += " AND d.wins IS NOT NULL AND d.wins > COALESCE(d.losses,0)"
    sql += " GROUP BY d.archetype ORDER BY n DESC LIMIT ?"
    rows = conn.execute(sql, (fmt, limit)).fetchall()
    total = conn.execute("""SELECT COUNT(*) FROM meta_deck d
        JOIN meta_event e ON e.id=d.event_id WHERE e.format=?""", (fmt,)).fetchone()[0]
    return [{"archetype": r[0], "kind": r[1], "decks": r[2],
             "share": r[2] / total if total else 0, "winning": r[3]} for r in rows]

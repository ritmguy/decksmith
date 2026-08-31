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
import sqlite3
import urllib.request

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


def fetch(fmt: str = "Modern") -> tuple[list[dict], str]:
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
          fmt: str = "modern") -> int:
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


def classify_all(conn: sqlite3.Connection, fmt: str = "modern") -> dict:
    """Assign every ingested deck of `fmt` an archetype.

    Specific archetypes are tried before colour fallbacks, and the two are
    recorded separately: a rising fallback/unmatched share is the signal that
    the definitions have gone stale relative to the format.
    """
    rows = conn.execute(
        "SELECT name, kind, include_color, definition FROM archetype WHERE format=?",
        (fmt,)).fetchall()
    specific = [(r["name"], r["include_color"], json.loads(r["definition"]))
                for r in rows if r["kind"] == "archetype"]
    fallbacks = [(r["name"], r["include_color"], json.loads(r["definition"]))
                 for r in rows if r["kind"] == "fallback"]

    decks = conn.execute("""SELECT d.id FROM meta_deck d
        JOIN meta_event e ON e.id=d.event_id WHERE e.format=?""", (fmt,)).fetchall()
    stats = {"archetype": 0, "fallback": 0, "unmatched": 0}
    updates = []
    for (did,) in decks:
        main, side, colors = set(), set(), set()
        for name, zone, ci in conn.execute("""
                SELECT m.card_name, m.zone, c.color_identity
                FROM meta_deck_card m LEFT JOIN card c ON c.oracle_id=m.oracle_id
                WHERE m.deck_id=?""", (did,)):
            (main if zone == "main" else side).add(name.lower())
            if ci:
                colors |= set(json.loads(ci))
        hit = kind = None
        for nm, inc, d in specific:
            if matches(d, main, side):
                hit, kind = (f"{colour_name(colors)} {nm}" if inc else nm), "archetype"
                break
        if not hit and fallbacks:
            best = max(fallbacks, key=lambda f: fallback_score(f[2], main, side))
            if fallback_score(best[2], main, side) >= 2:
                nm, inc = best[0], best[1]
                hit, kind = (f"{colour_name(colors)} {nm}" if inc else nm), "fallback"
        if not hit:
            hit, kind = f"{colour_name(colors)} Unknown", "unmatched"
        stats[kind] += 1
        updates.append((hit, kind, did))
    conn.executemany("UPDATE meta_deck SET archetype=?, archetype_kind=? WHERE id=?",
                     updates)
    conn.commit()
    return stats


def breakdown(conn: sqlite3.Connection, fmt: str = "modern",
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

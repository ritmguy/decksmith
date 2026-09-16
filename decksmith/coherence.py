"""Diagnosis: does the deck actually do what its commander asks, and does it
contain effects that fight each other?

Two checks, both deterministic:

1. COMMANDER_PLAN -- if the commander's text cares about a card type, measure
   how much of that type the deck actually runs.

2. ANTI_SYNERGY -- shroud granted to your own permanents blocks YOUR targeting
   too. Lightning Greaves on a Voltron commander locks out every subsequent
   equip and any self-targeting pump. Hexproof ("...your opponents control")
   does not have this problem; the distinction is the whole point.
"""
from __future__ import annotations

import re
import sqlite3

from .cards import land_sql, nonland_sql

LAND = land_sql("c")
NONLAND = nonland_sql("c")

# The deck is `formats.SIZE_ZONES` (S13). Every density here divides by the
# deck, and a `maybe` board of twenty enchantments would otherwise tell an
# enchantress commander she is well supported by cards that are not in the
# deck. A literal, because the zone names are code, not input.
from .formats import SIZE_ZONES
IN_DECK = "dc.zone IN (" + ",".join(f"'{z}'" for z in SIZE_ZONES) + ")"

CARE_TYPES = ("enchantment", "artifact", "equipment", "creature", "land",
              "instant", "sorcery", "aura", "token", "counter")

# Density below which a "cares about X" commander looks unsupported.
CARE_FLOOR = {"enchantment": 0.25, "artifact": 0.25, "equipment": 0.10,
              "aura": 0.15, "token": 0.10, "counter": 0.15}

# Grants must match "has haste and shroud" (Lightning Greaves) while REMOVAL must
# not: Arcane Lighthouse and Shay Cormac strip shroud from opponents' permanents,
# which is the opposite effect. So scope the check to the clause containing the
# keyword and reject clauses that take the ability away.
SHROUD_RE = re.compile(r"\bshroud\b")
STRIP_RE = re.compile(r"\blose\b|\bcan't have\b|\bloses\b")


def grants_shroud(text: str) -> bool:
    """True only if some clause GRANTS shroud rather than stripping it."""
    for clause in re.split(r"[.;]", (text or "").lower()):
        if SHROUD_RE.search(clause) and not STRIP_RE.search(clause):
            return True
    return False
HEXPROOF_RE = re.compile(r"hexproof")


def commander(conn: sqlite3.Connection, deck_id: int):
    return conn.execute("""SELECT c.oracle_id, c.name, c.oracle_text, c.power, c.type_line
        FROM deck_card dc JOIN card c USING(oracle_id)
        WHERE dc.deck_id=? AND dc.zone='commander'""", (deck_id,)).fetchone()


def plan_alignment(conn: sqlite3.Connection, deck_id: int) -> list[dict]:
    """For each card type the commander names, the deck's density of it."""
    cmd = commander(conn, deck_id)
    if not cmd:
        return []
    text = (cmd["oracle_text"] or "").lower()
    nonland = conn.execute(f"""SELECT COUNT(*) FROM deck_card dc JOIN card c USING(oracle_id)
        WHERE dc.deck_id=? AND {IN_DECK} AND {NONLAND}""", (deck_id,)).fetchone()[0]
    out = []
    for t in CARE_TYPES:
        if t not in text or t not in CARE_FLOOR:
            continue
        like = "%Aura%" if t == "aura" else f"%{t.capitalize()}%"
        if t == "counter":
            n = conn.execute(f"""SELECT COUNT(*) FROM deck_card dc JOIN card c USING(oracle_id)
                WHERE dc.deck_id=? AND {IN_DECK}
                  AND lower(c.oracle_text) LIKE '%+1/+1 counter%'""",
                (deck_id,)).fetchone()[0]
        else:
            n = conn.execute(f"""SELECT COUNT(*) FROM deck_card dc JOIN card c USING(oracle_id)
                WHERE dc.deck_id=? AND c.type_line LIKE ? AND dc.zone='main'""",
                (deck_id, like)).fetchone()[0]
        out.append({"cares_about": t, "count": n, "of": nonland,
                    "density": n / nonland if nonland else 0,
                    "floor": CARE_FLOOR[t]})
    return out


def mentor_reach(conn: sqlite3.Connection, deck_id: int) -> dict | None:
    """Mentor hits attacking creatures of STRICTLY lesser power than the mentor.

    The threshold is the mentor's own power, so evaluating it against the
    printed card understates decks that pump their commander.
    """
    cmd = commander(conn, deck_id)
    if not cmd or "mentor" not in (cmd["oracle_text"] or "").lower():
        return None
    try:
        base = int(cmd["power"])
    except (TypeError, ValueError):
        return None
    rows = conn.execute("""SELECT CAST(c.power AS INT) p, COUNT(*) FROM deck_card dc
        JOIN card c USING(oracle_id) WHERE dc.deck_id=? AND c.type_line LIKE '%Creature%'
          AND dc.zone='main' AND c.power NOT LIKE '%*%' AND c.power IS NOT NULL
        GROUP BY p""", (deck_id,)).fetchall()
    tot = sum(n for _, n in rows) or 1
    # self-pump: does the commander's own text give a creature +X/+0?
    m = re.search(r"gets \+(\d+)/", (cmd["oracle_text"] or ""))
    pumped = base + (int(m.group(1)) if m else 0)
    return {"name": cmd["name"], "base_power": base, "pumped_power": pumped,
            "at_base": sum(n for p, n in rows if p < base) / tot,
            "at_pumped": sum(n for p, n in rows if p < pumped) / tot,
            "creatures": tot}


def targeting_anti_synergy(conn: sqlite3.Connection, deck_id: int) -> dict | None:
    """Shroud sources vs. the deck's reliance on targeting its own permanents."""
    shroud, hexproof = [], []
    for name, txt in conn.execute(f"""SELECT c.name, lower(c.oracle_text) FROM deck_card dc
            JOIN card c USING(oracle_id)
            WHERE dc.deck_id=? AND {IN_DECK} AND c.oracle_text IS NOT NULL""",
            (deck_id,)):
        if grants_shroud(txt):
            shroud.append(name)
        elif HEXPROOF_RE.search(txt or ""):
            hexproof.append(name)
    if not shroud:
        return None
    equipment = conn.execute(f"""SELECT COUNT(*) FROM deck_card dc JOIN card c USING(oracle_id)
        WHERE dc.deck_id=? AND {IN_DECK} AND c.type_line LIKE '%Equipment%'""",
        (deck_id,)).fetchone()[0]
    auras = conn.execute(f"""SELECT COUNT(*) FROM deck_card dc JOIN card c USING(oracle_id)
        WHERE dc.deck_id=? AND {IN_DECK} AND c.type_line LIKE '%Aura%'""",
        (deck_id,)).fetchone()[0]
    cmd = commander(conn, deck_id)
    self_target_cmd = bool(cmd and "target creature you control" in (cmd["oracle_text"] or "").lower())
    if equipment + auras == 0 and not self_target_cmd:
        return None
    return {"shroud_sources": shroud, "hexproof_alternatives": hexproof,
            "equipment": equipment, "auras": auras,
            "commander_self_targets": self_target_cmd}

"""Combo completion as a priced, ranked recommendation.

Unlike role-based cuts, this is trustworthy without LLM annotation: Commander
Spellbook already says which cards combine and what the line produces, so the
only work here is filtering to what is legal and useful for THIS deck, then
pricing it.

Three things separate a real recommendation from a list of trivia:

* **Colour identity** is a legality rule, not a preference. Unfiltered, the
  query cheerfully offers Worldgorger Dragon to a white-black deck.
* **Anchor zone** decides reliability. A line anchored on the commander is
  available from the command zone every game; one anchored in the 99 needs both
  halves drawn, which in a singleton format is a different proposition entirely.
* **Bracket impact** matters because adding a Ruthless two-card line can push a
  casual deck out of the bracket its owner plays in. A recommendation that
  quietly breaks the pod's social contract is not an upgrade.
"""
from __future__ import annotations

import json
import sqlite3

TAG_NAME = {"R": "Ruthless", "S": "Spicy", "P": "Powerful", "O": "Oddball",
            "C": "Core", "E": "Exhibition", "B": "Banned"}
# Tags representing real competitive power -- these gate the low brackets.
STRONG = ("R", "S", "P")
# WotC allows late-game two-card combos at bracket 3 but not cheap ones.
CHEAP_MV = 5


def deck_identity(conn: sqlite3.Connection, deck_id: int) -> set[str]:
    """Union of card colour identities -- a lower bound on the commander's.

    `audit` re-exports this. It had its own byte-for-byte copy, and the copy is
    the one three external modules call as `A.deck_identity`, so the docstring
    moved here rather than the callers moving there.
    """
    from .formats import SIZE_ZONES
    marks = ",".join("?" * len(SIZE_ZONES))
    out: set[str] = set()
    # The deck's zones only (S13): a blue card parked in `maybe` does not make
    # a Golgari deck blue, and every identity filter downstream trusts this.
    for (ci,) in conn.execute(f"""SELECT c.color_identity FROM deck_card dc
            JOIN card c USING(oracle_id)
            WHERE dc.deck_id=? AND dc.zone IN ({marks})""", (deck_id, *SIZE_ZONES)):
        out |= set(json.loads(ci))
    return out


# WotC's rule is about the EFFECT, not the power tier: brackets 1-2 forbid
# two-card infinite combos outright, however weak the loop is. Deferring to
# Spellbook's tag alone let an "Exhibition"-tagged infinite pass a bracket-2
# ceiling, which is exactly the pod-safety promise the ceiling exists to keep.
#
# LOOPS ONLY (S3, audited 2026-09-15 against all 1,093 distinct
# `combo_produces.feature` strings). The list also held "win the game", "loses
# the game" and "wins the game", which name an OUTCOME, not a loop: eleven
# feature strings matched on those alone ("Target opponent loses the game",
# "Win the game at the beginning of your next upkeep") and they moved 282 of
# 3,547 two-card combos into "infinite" -- Peer into the Abyss + Underworld
# Dreams among them, which kills once. "infinite" already covers
# "Near-infinite" and "nearly infinite"; "any number of times" is the one loop
# Spellbook words without it ("Phase out any number of creatures any number of
# times"). "any number of" alone is NOT a loop ("Destroy any number of
# creatures") and is not a marker. `upgrade.WIN_MARKERS` keeps the outcomes:
# winning is impact, not bracket.
INFINITE_MARKERS = ("infinite", "any number of times")


def is_infinite(produces: str | None) -> bool:
    p = (produces or "").lower()
    return any(m in p for m in INFINITE_MARKERS)


def bracket_floor(tag: str | None, card_count: int, mv: int | None,
                  produces: str | None = None) -> int:
    """Lowest Commander bracket a deck holding this combo can still claim."""
    if card_count > 2:
        return 2
    two_card_infinite = is_infinite(produces)
    if not two_card_infinite and tag not in STRONG:
        return 2
    # A cheap, competitively-rated two-card infinite is bracket 4 territory;
    # an expensive or low-powered one is allowed from bracket 3 up.
    if two_card_infinite and tag in STRONG and (mv or 0) <= CHEAP_MV:
        return 4
    return 3


def one_away(conn: sqlite3.Connection, deck_id: int, limit: int = 12) -> list[dict]:
    """Combos missing exactly one card, filtered to colour identity and priced.

    LEGAL IN THE DECK'S OWN FORMAT. This asked `combo_legality` for
    `format='commander'` no matter what it was looking at, so a Modern deck was
    offered combos that are only legal in Commander -- the identical bug
    `combos_present` documents having already fixed on the other side of the
    audit. The format is read here rather than passed in, so no caller can
    forget it.
    """
    from . import formats
    rules = formats.get(conn.execute(
        "SELECT format FROM deck WHERE id=?", (deck_id,)).fetchone()[0])
    fmt = rules.name.lower()
    ident = deck_identity(conn, deck_id)
    zm = ",".join("?" * len(formats.SIZE_ZONES))
    rows = conn.execute(f"""
      SELECT k.id, k.bracket_tag, k.identity, k.mana_value_needed, k.popularity,
             k.card_count,
             (SELECT group_concat(c2.name, ' + ') FROM combo_card cc2
              JOIN card c2 ON c2.oracle_id=cc2.oracle_id WHERE cc2.combo_id=k.id) pieces,
             (SELECT cc3.oracle_id FROM combo_card cc3
              WHERE cc3.combo_id=k.id AND cc3.oracle_id NOT IN
                (SELECT oracle_id FROM deck_card WHERE deck_id=?
                   AND zone IN ({zm})) LIMIT 1) missing_oid,
             (SELECT group_concat(feature, '; ') FROM combo_produces
              WHERE combo_id=k.id) produces,
             MAX(CASE WHEN dc.zone='commander' THEN 1 ELSE 0 END) uses_commander
      FROM combo k
      JOIN combo_card cc ON cc.combo_id=k.id
      JOIN deck_card dc ON dc.oracle_id=cc.oracle_id AND dc.deck_id=?
                        AND dc.zone IN ({zm})
      WHERE k.template_count=0 AND k.card_count<=3
        AND EXISTS(SELECT 1 FROM combo_legality WHERE combo_id=k.id AND format=?)
      GROUP BY k.id HAVING COUNT(DISTINCT cc.oracle_id)=k.card_count-1
      ORDER BY k.popularity DESC LIMIT 400""",
        (deck_id, *formats.SIZE_ZONES, deck_id, *formats.SIZE_ZONES, fmt)).fetchall()

    out = []
    for r in rows:
        if not set(r["identity"] or "") <= ident:
            continue
        oid = r["missing_oid"]
        if not oid:
            continue
        card = conn.execute("""SELECT c.name, c.color_identity, c.mana_value,
              (SELECT MIN(p.price_usd) FROM printing p
               WHERE p.oracle_id=c.oracle_id AND p.price_usd IS NOT NULL) price,
              EXISTS(SELECT 1 FROM collection_item ci WHERE ci.oracle_id=c.oracle_id) owned
            FROM card c WHERE c.oracle_id=?""", (oid,)).fetchone()
        if not card:
            continue
        # The missing card must itself be legal in the deck's identity.
        if not set(json.loads(card["color_identity"])) <= ident:
            continue
        floor = bracket_floor(r["bracket_tag"], r["card_count"],
                              r["mana_value_needed"], r["produces"])
        out.append({
            "combo_id": r["id"], "add": card["name"], "add_oracle_id": oid,
            "pieces": r["pieces"], "produces": r["produces"] or "",
            "tag": TAG_NAME.get(r["bracket_tag"], r["bracket_tag"]),
            "price": card["price"], "owned": bool(card["owned"]),
            "popularity": r["popularity"], "cards": r["card_count"],
            "mv_needed": r["mana_value_needed"],
            # Only "commander" is ever TESTED (here and in `budget`); the other
            # value is a label, and "the 99" means nothing on a 60-card deck.
            "anchor": ("commander" if r["uses_commander"]
                       else ("99" if rules.has_commander else "maindeck")),
            "bracket_floor": floor,
        })
    # Commander-anchored lines first -- always available beats must-draw --
    # then owned, then popularity.
    out.sort(key=lambda x: (x["anchor"] != "commander", not x["owned"],
                            -(x["popularity"] or 0)))
    return out[:limit]


def plan(conn: sqlite3.Connection, deck_id: int, budget: float | None = None,
         max_bracket: int | None = None, limit: int = 6,
         ceiling: bool = True) -> dict:
    """A shopping list of combo completions this deck can legally and
    affordably add, respecting a bracket ceiling if one is set.

    `ceiling=False` applies none at all -- not even the deck's stored
    `target_bracket`. A constructed deck has no bracket (S11), and a stale
    target left on a deck whose format changed would otherwise hide combos
    by a rule the format does not have.
    """
    target = max_bracket if ceiling else None
    if target is None and ceiling:
        row = conn.execute("SELECT target_bracket FROM deck WHERE id=?",
                           (deck_id,)).fetchone()
        target = row[0] if row and row[0] else None

    from . import formats
    empty, needs_cut = formats.slots(conn, deck_id)

    picks, skipped, spend = [], [], 0.0
    for c in one_away(conn, deck_id, limit=40):
        if target is not None and c["bracket_floor"] > target:
            skipped.append(c)
            continue
        cost = 0.0 if c["owned"] else (c["price"] or 0.0)
        if budget is not None and spend + cost > budget:
            continue
        picks.append(c)
        spend += cost
        if len(picks) >= limit:
            break
    return {"picks": picks, "over_bracket": skipped[:6], "spend": round(spend, 2),
            "empty_slots": empty, "needs_cut": needs_cut,
            "bracket_ceiling": target}

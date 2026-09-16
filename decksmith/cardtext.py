"""A card's rules text and mana cost as a PERSON reads them, faces included.

`card.oracle_text` is NULL for every card whose text lives on its faces --
3,221 of them in the corpus on 2026-09-16: 401 transform, 170 adventure, 137
split, 100 modal_dfc, 64 prepare, 26 flip, plus the art-series and token rows
no deck can hold. Their `mana_cost` is NULL too on transform and modal_dfc,
where Scryfall prints the cost per face only.

The annotation pass learned this first (`annotate.fetch_cards`, which renders
the faces before paying a model to classify a blank) -- and no display path
did. So the deck page's card viewer showed Journey to Eternity in deck 196 as
"(no rules text)" with no cost on its row, and the role page, which asks the
reader to judge a card's tags against its text, showed the same blank beside
Accursed Witch and Bloodline Keeper. Found by the first-look audit, 2026-09-16.

`annotate.py` is not touched (CLAUDE.md rule 4), so its helper stays where it
is. This one differs on purpose in ONE way: the model reads a single line, and
a person reads text rendered `pre-wrap`, so faces go on their own lines here.
"""
from __future__ import annotations

import sqlite3

# Between faces. On its own line because `.oracle` is `white-space:pre-wrap`:
# annotate's inline "  //  " landed mid-paragraph whenever a face had two.
FACE_BREAK = "\n//\n"


def faces_sql(alias: str = "c") -> str:
    """A WHERE fragment matching `?` against a card's face text as well as its
    own. The role page's search matched `card.oracle_text` only, so a search
    for words on either face of 3,221 cards could never find them."""
    return (f"{alias}.oracle_id IN (SELECT oracle_id FROM card_face "
            f"WHERE oracle_text LIKE ? COLLATE NOCASE)")


def text_sql(alias: str = "c", names: bool = False) -> str:
    """A card's rules text as a SQL expression: its own, else its faces'.

    For the paths that never become a row dict -- a LIKE over a deck's cards,
    or text handed straight to the model. `fill_faces` fixed what a person
    reads; P1 of first-look found two paths it could not reach, both still
    reading the bare NULL column: `coherence` (so a double-faced commander's
    plan was never seen, and a deck's double-faced token makers never counted)
    and the advisor's card lookup (so the model was sent a double-faced card
    with no text at all). `names` prefixes each face, which the model wants
    and a LIKE does not.
    """
    face = "f.name || ': ' || f.oracle_text" if names else "f.oracle_text"
    return (f"COALESCE(NULLIF({alias}.oracle_text, ''), (SELECT group_concat({face}, char(10)) "
            f"FROM card_face f WHERE f.oracle_id={alias}.oracle_id "
            f"AND COALESCE(f.oracle_text, '') != ''))")


def cost_sql(alias: str = "c") -> str:
    """`mana_cost` with the same fallback: transform and modal_dfc cards carry
    their cost on the faces only."""
    return (f"COALESCE(NULLIF({alias}.mana_cost, ''), (SELECT group_concat(f.mana_cost, ' // ') "
            f"FROM card_face f WHERE f.oracle_id={alias}.oracle_id "
            f"AND COALESCE(f.mana_cost, '') != ''))")


def fill_faces(conn: sqlite3.Connection, rows: list[dict]) -> list[dict]:
    """Fill `oracle_text` and `mana_cost` from `card_face` where the card row
    has none. Mutates and returns `rows` (dicts carrying `oracle_id`).

    Only blanks are filled: an adventure or split card already carries its
    joined cost (`{1}{B} // {2}{B}`), and the card-level value is the one the
    rest of the engine measures, so it is never overwritten.
    """
    blank = [r["oracle_id"] for r in rows
             if not (r.get("oracle_text") or "").strip()
             or ("mana_cost" in r and not r.get("mana_cost"))]
    if not blank:
        return rows
    text: dict[str, list[str]] = {}
    cost: dict[str, list[str]] = {}
    ids = sorted(set(blank))
    for oid, nm, mc, tx in conn.execute(
            "SELECT oracle_id, name, mana_cost, oracle_text FROM card_face "
            f"WHERE oracle_id IN ({','.join('?' * len(ids))}) "
            "ORDER BY oracle_id, face_index", ids):
        if (tx or "").strip():
            text.setdefault(oid, []).append(f"{nm}: {tx.strip()}")
        # A land back face has no cost; `{1}{B}{G} // ` would print a dangling
        # separator after Journey to Eternity's.
        if (mc or "").strip():
            cost.setdefault(oid, []).append(mc.strip())
    for r in rows:
        oid = r["oracle_id"]
        if not (r.get("oracle_text") or "").strip() and oid in text:
            r["oracle_text"] = FACE_BREAK.join(text[oid])
        if "mana_cost" in r and not r.get("mana_cost") and oid in cost:
            r["mana_cost"] = " // ".join(cost[oid])
    return rows

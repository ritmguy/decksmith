"""Deck mutation. The only part of the engine that writes a user's deck.

Kept separate from `audit`/`budget` because those are pure readers, and because
every write here needs the same three guards and it is better to have them in
one place than repeated at each call site:

  * the deck exists **in this user's database** -- the whole tenancy design is
    that another user's deck is unreachable, and a mutation is where forgetting
    that would do real damage
  * the card exists in the corpus
  * quantity stays sane (a removal takes the row away rather than leaving a 0)

**Colour identity is reported, not enforced.** Commander legality says a card
outside the commander's identity cannot be in the deck, but refusing the write
would make the tool argue with someone mid-build who knows what they are doing.
`audit` already emits COLOR_IDENTITY, so the finding is the right channel: the
deck is allowed to be briefly wrong and be told so.
"""
from __future__ import annotations

import sqlite3


class EditError(Exception):
    """A mutation that must not happen: unknown deck, unknown card, bad zone."""


ZONES = ("main", "side", "commander", "maybe")


def _deck(conn: sqlite3.Connection, deck_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM deck WHERE id=?", (deck_id,)).fetchone()
    if not row:
        raise EditError(f"no deck {deck_id} for this user")
    return row


def _card(conn: sqlite3.Connection, oracle_id: str) -> sqlite3.Row:
    row = conn.execute(
        "SELECT oracle_id, name, color_identity, type_line FROM card WHERE oracle_id=?",
        (oracle_id,)).fetchone()
    if not row:
        raise EditError(f"no card {oracle_id}")
    return row


def search(conn: sqlite3.Connection, q: str, limit: int = 20,
           deck_id: int | None = None) -> list[dict]:
    """Cards matching `q`, prefix matches first.

    Ranked so that typing "sol" surfaces Sol Ring rather than the 200 cards with
    "sol" somewhere in the middle of a longer name.
    """
    q = (q or "").strip()
    if len(q) < 2:
        return []
    like = f"%{q}%"
    rows = conn.execute(
        """SELECT oracle_id, name, mana_cost, type_line, color_identity
           FROM card WHERE name LIKE ? COLLATE NOCASE
           ORDER BY CASE WHEN name LIKE ? COLLATE NOCASE THEN 0 ELSE 1 END,
                    length(name), name
           LIMIT ?""", (like, f"{q}%", limit)).fetchall()
    have = set()
    if deck_id is not None:
        have = {r[0] for r in conn.execute(
            "SELECT oracle_id FROM deck_card WHERE deck_id=?", (deck_id,))}
    return [dict(r) | {"in_deck": r["oracle_id"] in have} for r in rows]


def add_card(conn: sqlite3.Connection, deck_id: int, oracle_id: str,
             quantity: int = 1, zone: str = "main") -> dict:
    """Add copies, or increase an existing entry."""
    if zone not in ZONES:
        raise EditError(f"unknown zone {zone!r}")
    if quantity < 1:
        raise EditError("quantity must be at least 1")
    _deck(conn, deck_id)
    card = _card(conn, oracle_id)
    row = conn.execute(
        "SELECT quantity FROM deck_card WHERE deck_id=? AND oracle_id=? AND zone=?",
        (deck_id, oracle_id, zone)).fetchone()
    now = (row[0] if row else 0) + quantity
    conn.execute(
        """INSERT INTO deck_card (deck_id, oracle_id, zone, quantity)
           VALUES (?,?,?,?)
           ON CONFLICT(deck_id, oracle_id, zone)
           DO UPDATE SET quantity = excluded.quantity""",
        (deck_id, oracle_id, zone, now))
    conn.commit()
    return {"name": card["name"], "quantity": now, "zone": zone}


def remove_card(conn: sqlite3.Connection, deck_id: int, oracle_id: str,
                quantity: int | None = None, zone: str = "main") -> dict:
    """Remove copies; `quantity=None` removes the entry outright.

    A depleted entry is DELETEd rather than left at 0: `deck_stats` sums
    quantity but `coverage` counts rows, so a 0-quantity row would keep counting
    toward the annotated-coverage denominator and quietly drag the gate down.
    """
    _deck(conn, deck_id)
    row = conn.execute(
        "SELECT quantity FROM deck_card WHERE deck_id=? AND oracle_id=? AND zone=?",
        (deck_id, oracle_id, zone)).fetchone()
    if not row:
        raise EditError("that card is not in this deck")
    left = 0 if quantity is None else max(0, row[0] - quantity)
    if left:
        conn.execute(
            "UPDATE deck_card SET quantity=? WHERE deck_id=? AND oracle_id=? AND zone=?",
            (left, deck_id, oracle_id, zone))
    else:
        conn.execute(
            "DELETE FROM deck_card WHERE deck_id=? AND oracle_id=? AND zone=?",
            (deck_id, oracle_id, zone))
    conn.commit()
    return {"quantity": left}


def printings(conn: sqlite3.Connection, oracle_ids: list[str]) -> dict:
    """The printing to SHOW for each card: yours if you own one.

    A card has many printings and one `oracle_id` -- Enlightened Tutor has 14 --
    so something has to choose. `deck_card.scryfall_id` is empty (the ManaBox
    import never carried it through to decks) but `collection_item.scryfall_id`
    is populated, so the collection knows which version is in the box. Show
    that one; a player recognises their own card.

    Falling back to the newest non-promo with an image, which is deterministic
    and is roughly what Scryfall itself treats as a card's default face.
    """
    if not oracle_ids:
        return {}
    marks = ",".join("?" * len(oracle_ids))
    owned = {r[0]: r[1] for r in conn.execute(
        f"""SELECT p.oracle_id, ci.scryfall_id FROM collection_item ci
            JOIN corpus.printing p ON p.scryfall_id = ci.scryfall_id
            WHERE p.oracle_id IN ({marks})""", oracle_ids)}
    out: dict[str, dict] = {}
    for r in conn.execute(
            f"""SELECT oracle_id, scryfall_id, set_code, set_name,
                       collector_number, rarity, released_at, image_normal,
                       price_usd, is_promo
                FROM corpus.printing
                WHERE oracle_id IN ({marks}) AND image_normal IS NOT NULL
                ORDER BY is_promo, released_at DESC""", oracle_ids):
        oid = r["oracle_id"]
        # First row per oracle_id wins the fallback; an owned printing overrides.
        if oid not in out or r["scryfall_id"] == owned.get(oid):
            d = dict(r)
            d["owned"] = r["scryfall_id"] == owned.get(oid)
            if oid in out and not d["owned"]:
                continue
            out[oid] = d
    return out


def cards(conn: sqlite3.Connection, deck_id: int,
          zone: str | None = None) -> list[dict]:
    """The deck's cards, with the roles the active annotation gives them.

    All zones by default. Filtering to `main` made the editor report "94 cards"
    on a deck the header calls 95 -- the commander lives in its own zone, and a
    list you edit from has to show everything that is in the deck.
    """
    from .annotate import SEEN, active_version
    ver = active_version(conn)
    where, params = "dc.deck_id=?", [deck_id]
    if zone is not None:
        where += " AND dc.zone=?"
        params.append(zone)
    rows = conn.execute(
        f"""SELECT dc.oracle_id, dc.quantity, dc.zone, c.name, c.mana_cost,
                   c.type_line, c.mana_value, c.color_identity, c.oracle_text
            FROM deck_card dc JOIN card c USING(oracle_id)
            WHERE {where}
            ORDER BY dc.zone <> 'commander',
                     c.type_line LIKE '%Land%', c.mana_value, c.name""",
        params).fetchall()
    roles: dict[str, list[str]] = {}
    for oid, pred in conn.execute(
            "SELECT oracle_id, predicate FROM card_predicate WHERE version=?", (ver,)):
        if pred != SEEN:
            roles.setdefault(oid, []).append(pred)
    art = printings(conn, [r["oracle_id"] for r in rows])
    return [dict(r) | {"roles": sorted(roles.get(r["oracle_id"], [])),
                       "print": art.get(r["oracle_id"])} for r in rows]

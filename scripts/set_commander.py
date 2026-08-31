#!/usr/bin/env python3
"""Assign a deck's commander: moves the card to zone='commander'."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from decksmith import db

def set_commander(conn, deck_id: int, card_name: str) -> None:
    row = conn.execute("""SELECT c.oracle_id, c.name, c.can_command FROM deck_card dc
        JOIN card c USING(oracle_id) WHERE dc.deck_id=? AND c.name=?""",
        (deck_id, card_name)).fetchone()
    if not row:
        raise SystemExit(f"{card_name!r} is not in deck {deck_id}")
    if not row[2]:
        raise SystemExit(f"{card_name!r} cannot legally be a commander")
    conn.execute("UPDATE deck_card SET zone='main' WHERE deck_id=? AND zone='commander'",
                 (deck_id,))
    conn.execute("UPDATE deck_card SET zone='commander' WHERE deck_id=? AND oracle_id=?",
                 (deck_id, row[0]))
    conn.commit()
    print(f"  deck {deck_id}: commander = {row[1]}")

if __name__ == "__main__":
    conn = db.connect()
    set_commander(conn, int(sys.argv[1]), sys.argv[2])

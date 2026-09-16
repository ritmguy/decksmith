"""ManaBox CSV import.

ManaBox exports carry binders, lists AND decks in one file, distinguished by
`Binder Type`. Physical cards live in exactly one place, so every row becomes a
collection_item; rows whose Binder Type is 'deck' ALSO materialise a deck, which
is then a view over cards you own.

Joins on `Scryfall ID` -> printing.scryfall_id, and falls back to the shared
name resolver (`names.py`) for a row whose ID the corpus does not hold. No
fuzzy matching.

**Only playable cards, on BOTH paths** (2026-09-15, `plans/sweep-fixes.md`
D2). The name fallback was a `dict()` over every row of `card`, tokens and art
cards included, where the last row of a duplicated name won: measured on the
38k corpus, 47 names -- `Ajani's Pridemate`, `Champion of Wits`, `Blink` --
landed on a token or art card although a real card holds the name. And the ID
path took any printing: 6,771 printings in the corpus belong to a token,
emblem, art card or Jumpstart divider, and ManaBox users do scan their tokens.
An ID that names a non-playable is refused outright rather than retried by
name, because by name a Tarmogoyf TOKEN is Tarmogoyf -- the collection would
claim a card the box does not hold.

**Decks get ids from `edit._next_deck_id`**, not the rowid. A plain INSERT
hands a deleted deck's id to the next one, and the Ask tab scopes its
conversation by deck id (see that function for the session it cost).
"""
from __future__ import annotations

import csv
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

from . import names
from .names import _NOT_PLAYABLE

FINISH = {"normal": "normal", "foil": "foil", "etched": "etched"}


def _b(v: str | None) -> int:
    return 1 if (v or "").strip().lower() == "true" else 0


def _f(v: str | None):
    try:
        return float(v) if v not in (None, "") else None
    except ValueError:
        return None


def import_csv(conn: sqlite3.Connection, path: str | Path) -> dict:
    path = Path(path)
    batch = uuid.uuid4().hex[:12]
    now = datetime.now(timezone.utc).isoformat()

    from .edit import _next_deck_id
    # scryfall_id -> (oracle_id, playable), and a name fallback for rows that miss
    p2o = {sid: (oid, layout not in _NOT_PLAYABLE) for sid, oid, layout in conn.execute(
        """SELECT p.scryfall_id, p.oracle_id, c.layout FROM printing p
           JOIN card c ON c.oracle_id = p.oracle_id""")}
    idx = names.index(conn)

    stats = {"rows": 0, "cards": 0, "matched_id": 0, "matched_name": 0,
             "not_playable": 0, "unmatched": 0, "decks": 0}
    unmatched: list[str] = []
    decks: dict[str, list[tuple[str, int]]] = {}

    with open(path, encoding="utf-8-sig", newline="") as fh:
        for r in csv.DictReader(fh):
            stats["rows"] += 1
            qty = int(r.get("Quantity") or 1)
            sid = (r.get("Scryfall ID") or "").strip()
            name = (r.get("Name") or "").strip()

            oid, playable = p2o.get(sid, (None, True))
            if oid and not playable:
                stats["not_playable"] += 1
                unmatched.append(name)
                continue
            if oid:
                stats["matched_id"] += 1
            else:
                # Split cards export as one face; the resolver reads faces.
                oid = names.resolve_in(idx, name)
                if oid:
                    stats["matched_name"] += 1
                else:
                    stats["unmatched"] += 1
                    unmatched.append(name)
                    continue

            conn.execute("""
                INSERT INTO collection_item (scryfall_id, oracle_id, quantity,
                  finish, condition, language, purchase_price, purchase_currency,
                  binder_name, binder_type, is_misprint, is_altered, source,
                  import_batch, imported_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (sid or None, oid, qty,
                 FINISH.get((r.get("Foil") or "").lower(), r.get("Foil")),
                 r.get("Condition"), r.get("Language"),
                 _f(r.get("Purchase price")), r.get("Purchase price currency"),
                 r.get("Binder Name"), r.get("Binder Type"),
                 _b(r.get("Misprint")), _b(r.get("Altered")),
                 "manabox", batch, now))
            stats["cards"] += qty

            if (r.get("Binder Type") or "").lower() == "deck":
                decks.setdefault(r.get("Binder Name") or "Untitled", []).append((oid, qty))

    for deck_name, cards in decks.items():
        did = _next_deck_id(conn)
        conn.execute(
            "INSERT INTO deck (id, name, format, source, source_ref, created_at,"
            " updated_at) VALUES (?,?,?,?,?,?,?)",
            (did, deck_name, "commander", "manabox", str(path.name), now, now))
        merged: dict[str, int] = {}
        for oid, n in cards:
            merged[oid] = merged.get(oid, 0) + n
        conn.executemany(
            "INSERT INTO deck_card (deck_id, oracle_id, zone, quantity)"
            " VALUES (?,?,'main',?)", [(did, o, n) for o, n in merged.items()])
        stats["decks"] += 1

    conn.commit()
    stats["unmatched_names"] = unmatched[:20]
    return stats

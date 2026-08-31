"""ManaBox CSV import.

ManaBox exports carry binders, lists AND decks in one file, distinguished by
`Binder Type`. Physical cards live in exactly one place, so every row becomes a
collection_item; rows whose Binder Type is 'deck' ALSO materialise a deck, which
is then a view over cards you own.

Joins on `Scryfall ID` -> printing.scryfall_id. No fuzzy name matching.
"""
from __future__ import annotations

import csv
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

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

    # scryfall_id -> oracle_id, and a name fallback for rows that miss
    p2o = dict(conn.execute("SELECT scryfall_id, oracle_id FROM printing"))
    n2o = dict(conn.execute("SELECT lower(name), oracle_id FROM card"))

    stats = {"rows": 0, "cards": 0, "matched_id": 0, "matched_name": 0,
             "unmatched": 0, "decks": 0}
    unmatched: list[str] = []
    decks: dict[str, list[tuple[str, int]]] = {}

    with open(path, encoding="utf-8-sig", newline="") as fh:
        for r in csv.DictReader(fh):
            stats["rows"] += 1
            qty = int(r.get("Quantity") or 1)
            sid = (r.get("Scryfall ID") or "").strip()
            name = (r.get("Name") or "").strip()

            oid = p2o.get(sid)
            if oid:
                stats["matched_id"] += 1
            else:
                oid = n2o.get(name.lower())
                # split cards export as one face; try the full "a // b" name
                if not oid:
                    oid = next((v for k, v in n2o.items()
                                if k.split(" // ")[0] == name.lower()), None)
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
        cur = conn.execute(
            "INSERT INTO deck (name, format, source, source_ref, created_at)"
            " VALUES (?,?,?,?,?)",
            (deck_name, "commander", "manabox", str(path.name), now))
        did = cur.lastrowid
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

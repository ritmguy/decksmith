"""MTGJSON ingest -- preconstructed decklists.

Scryfall has no decklists. MTGJSON publishes every WotC precon with a
`scryfallOracleId` on each card, which joins straight to our `card` table.

These matter beyond being sample data: WotC defines bracket 2 as "precon
level", so the Commander precons are a labelled ground-truth corpus for
calibrating bracket detection, role budgets, and co-occurrence priors --
without depending on the fragile third-party decklist sites.
"""
from __future__ import annotations

import json
import sqlite3
import time
import urllib.request
from datetime import datetime, timezone

BASE = "https://mtgjson.com/api/v5"
HEADERS = {"User-Agent": "decksmith/0.1 (personal deck analysis tool)",
           "Accept": "application/json"}
DELAY = 0.12          # be a polite guest; ~190 small files


def _get(url: str) -> dict:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def deck_index(deck_type: str = "Commander Deck") -> list[dict]:
    data = _get(f"{BASE}/DeckList.json")["data"]
    return [d for d in data if d.get("type") == deck_type]


def _cards(section: list | None) -> list[tuple[str, int]]:
    """(oracle_id, count) pairs from an MTGJSON deck section."""
    out = []
    for c in section or []:
        oid = (c.get("identifiers") or {}).get("scryfallOracleId")
        if oid:
            out.append((oid, int(c.get("count", 1))))
    return out


def ingest_precons(conn: sqlite3.Connection, limit: int | None = None) -> dict:
    known = {r[0] for r in conn.execute("SELECT oracle_id FROM card")}
    index = deck_index()[:limit]
    now = datetime.now(timezone.utc).isoformat()
    stats = {"decks": 0, "cards": 0, "unmatched": 0, "failed": 0}

    for i, meta in enumerate(index, 1):
        slug = meta["fileName"]
        try:
            d = _get(f"{BASE}/decks/{slug}.json")["data"]
        except Exception:
            stats["failed"] += 1
            continue

        name = f"{d.get('name')} ({d.get('code')})"
        cur = conn.execute(
            "INSERT INTO deck (name, format, source, source_ref, notes,"
            " created_at, target_bracket) VALUES (?,?,?,?,?,?,?)",
            (name, "commander", "mtgjson_precon", slug,
             f"released {meta.get('releaseDate')}", now, 2))
        deck_id = cur.lastrowid

        rows = []
        for zone, section in (("commander", d.get("commander")),
                              ("main", d.get("mainBoard")),
                              ("side", d.get("sideBoard"))):
            for oid, n in _cards(section):
                if oid not in known:
                    stats["unmatched"] += 1
                    continue
                rows.append((deck_id, oid, zone, n))
        # a precon may legitimately repeat basics; merge duplicate keys
        merged: dict[tuple, int] = {}
        for did, oid, zone, n in rows:
            merged[(did, oid, zone)] = merged.get((did, oid, zone), 0) + n
        conn.executemany(
            "INSERT INTO deck_card (deck_id, oracle_id, zone, quantity)"
            " VALUES (?,?,?,?)", [(*k, v) for k, v in merged.items()])
        stats["decks"] += 1
        stats["cards"] += sum(merged.values())
        if i % 20 == 0:
            conn.commit()
            print(f"\r    {i}/{len(index)} decks", end="", flush=True)
        time.sleep(DELAY)

    conn.commit()
    print(f"\r    {stats['decks']} decks, {stats['cards']:,} card slots"
          f" ({stats['unmatched']} unmatched, {stats['failed']} failed)")
    return stats

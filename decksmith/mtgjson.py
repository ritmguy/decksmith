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
import math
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


def deck_index(deck_type: str = "Commander Deck", get=None) -> list[dict]:
    data = (get or _get)(f"{BASE}/DeckList.json")["data"]
    return [d for d in data if d.get("type") == deck_type]


def _cards(section: list | None) -> list[tuple[str, int]]:
    """(oracle_id, count) pairs from an MTGJSON deck section."""
    out = []
    for c in section or []:
        oid = (c.get("identifiers") or {}).get("scryfallOracleId")
        if oid:
            out.append((oid, int(c.get("count", 1))))
    return out


# How thin a refresh may come back before it is refused. The precons are the
# ONLY Commander population (`formats.PRECON`): every Commander band, strip
# verdict and upgrade ceiling is measured against these 190 decks, and with
# zero of them `audit._commander_baselines` raised `KeyError: 'lands'` -- a 500
# on every Commander page. A refresh that fetched 12 of 190 is not a smaller
# population, it is a broken one, so it replaces nothing.
#
# 90% of what is there: WotC ships products, it does not withdraw them, so a
# real refresh only ever GROWS the count, and losing a tenth of it on one run
# is a fetch problem. 30 on an empty corpus: `audit.MIN_POPULATION`-sized, a
# floor a genuine first ingest clears six times over.
MIN_SHARE = 0.9
MIN_EMPTY = 30


class Refused(RuntimeError):
    """The fetch came back too thin to replace the precons. Nothing changed."""


def fetch_precons(limit: int | None = None, get=None,
                  delay: float | None = None) -> dict:
    """The index and every deck, IN MEMORY. Touches no database.

    Split out so the network can fail completely before a single row is
    deleted -- see `ingest_precons`. `get` is the fetcher, injectable so the
    refusal paths are testable without a network.
    """
    get = get or _get
    delay = DELAY if delay is None else delay
    index = deck_index(get=get)[:limit]
    decks, failed = [], []
    for meta in index:
        slug = meta["fileName"]
        try:
            decks.append((meta, get(f"{BASE}/decks/{slug}.json")["data"]))
        except Exception as e:
            failed.append(f"{slug}: {type(e).__name__}: {e}")
        if delay:
            time.sleep(delay)
    return {"index": len(index), "decks": decks, "failed": failed}


def ingest_precons(conn: sqlite3.Connection, limit: int | None = None,
                   force: bool = False, get=None,
                   delay: float | None = None) -> dict:
    """Replace the precon population, or refuse and change nothing.

    **Fetch, then judge, then write -- in that order.** This used to be called
    after the CLI had already run `DELETE FROM deck WHERE source=...` and
    committed, then fetched the index, then fetched each deck and committed
    every 20. So a network failure on the 1st of the month (the monthly cron,
    first due 2026-10-01) left the corpus with no precons and a 500 on every
    Commander page. A crash part way left whatever the last every-20 commit
    had written, as the whole population. And every per-deck failure was swallowed into a counter, so a run
    that fetched no deck at all returned `decks: 0` and was logged `ok`.

    Now the whole fetch lands in memory first. Fewer than `MIN_SHARE` of the
    current count (or `MIN_EMPTY` on an empty corpus) raises `Refused` before
    any write, and the caller logs `failed`. `force` overrides, for a
    deliberate shrink. The DELETE and every INSERT are ONE transaction, which
    also means the web app -- reading the corpus under WAL -- sees either the
    old 190 or the new set, never the half-written middle.

    A deck none of whose cards match the corpus counts as failed rather than
    being inserted: an empty precon is not a precon, and it would drag every
    median toward zero.
    """
    known = {r[0] for r in conn.execute("SELECT oracle_id FROM card")}
    current = conn.execute(
        "SELECT COUNT(*) FROM deck WHERE source='mtgjson_precon'").fetchone()[0]
    fetched = fetch_precons(limit=limit, get=get, delay=delay)
    now = datetime.now(timezone.utc).isoformat()
    stats = {"decks": 0, "cards": 0, "unmatched": 0,
             "failed": len(fetched["failed"]), "replaced": current}

    ready = []
    for meta, d in fetched["decks"]:
        slug = meta["fileName"]
        # a precon may legitimately repeat basics; merge duplicate keys
        merged: dict[tuple[str, str], int] = {}
        for zone, section in (("commander", d.get("commander")),
                              ("main", d.get("mainBoard")),
                              ("side", d.get("sideBoard"))):
            for oid, n in _cards(section):
                if oid not in known:
                    stats["unmatched"] += 1
                    continue
                merged[(oid, zone)] = merged.get((oid, zone), 0) + n
        if not merged:
            stats["failed"] += 1
            fetched["failed"].append(f"{slug}: no card matched the corpus")
            continue
        ready.append((meta, d, slug, merged))

    floor = (math.ceil(current * MIN_SHARE) if current else MIN_EMPTY)
    if len(ready) < floor and not force:
        first = "; ".join(fetched["failed"][:3])
        raise Refused(
            f"fetched {len(ready)} usable precons of {fetched['index']} indexed "
            f"({stats['failed']} failed{': ' + first if first else ''}) -- "
            f"fewer than {floor}, so the {current} in the corpus were kept. "
            f"Nothing was deleted. `--force` replaces them anyway.")

    try:
        if not conn.in_transaction:
            conn.execute("BEGIN")
        conn.execute("DELETE FROM deck WHERE source='mtgjson_precon'")
        for meta, d, slug, merged in ready:
            name = f"{d.get('name')} ({d.get('code')})"
            cur = conn.execute(
                "INSERT INTO deck (name, format, source, source_ref, notes,"
                " created_at, target_bracket) VALUES (?,?,?,?,?,?,?)",
                (name, "commander", "mtgjson_precon", slug,
                 f"released {meta.get('releaseDate')}", now, 2))
            conn.executemany(
                "INSERT INTO deck_card (deck_id, oracle_id, zone, quantity)"
                " VALUES (?,?,?,?)",
                [(cur.lastrowid, oid, zone, n) for (oid, zone), n in merged.items()])
            stats["decks"] += 1
            stats["cards"] += sum(merged.values())
        conn.commit()
    except BaseException:
        conn.rollback()
        raise

    print(f"    {stats['decks']} decks, {stats['cards']:,} card slots"
          f" ({stats['unmatched']} unmatched, {stats['failed']} failed;"
          f" replaced {current})")
    for line in fetched["failed"][:10]:
        print(f"    failed: {line}")
    return stats

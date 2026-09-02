#!/usr/bin/env python
"""Ingest a sample of player-built Commander decks into the corpus.

WHY THIS EXISTS. The Commander role bands were p20-p80 of the 190 MTGJSON
precons, and precons are a designed product line: built to a price, and
deliberately light on salt and tutors. That makes them a fine proxy for how
people build MANA -- measured, player decks sit within 1.5 lands, 0 ramp and
2.5 sources of the precon medians -- and a poor one for how people fill ROLES.
`audit.py`'s own comment said as much before there was any data: it flags a
second tutor as "above band" because precons avoid tutors, not because running
three is a fault.

WHAT IT IS NOT. It is not a metagame. There is no Commander tournament field to
ingest, and two selection effects survive any amount of fetching:

  * it samples Archidekt users who SAVED A DECK THIS WEEK, and
  * only the finished fraction of those.

Anything built on this population has to say so. `source='archidekt'` is how a
reader tells these rows from the precons, and every derived number should name
its population the way `baselines()` learned to.

REPRODUCIBILITY. Reads the raw payloads cached under DECKSMITH_RAW/archidekt/,
never the network -- re-running a week later would sample a different week and
silently move every band. Fetch with the research script that produced the
cache; ingest from the cache.
"""
import json
import os
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from decksmith import db  # noqa: E402
from decksmith.sideboard import _name_index, _name_key  # noqa: E402

SOURCE = "archidekt"
# Archidekt categories that are NOT the deck. `Maybeboard` especially: it is
# where people park cards they are considering, and counting it would inflate
# every role while making the deck look 130 cards long.
NOT_THE_DECK = {"Sideboard", "Maybeboard", "Tokens"}
# A Commander deck is exactly 100 including its commander. The window allows
# for a deck whose commander is not tagged as one -- common enough on
# Archidekt that demanding 100 exactly would throw away good decks.
MIN_SIZE, MAX_SIZE = 98, 100


def raw_dir() -> Path:
    return Path(os.environ.get("DECKSMITH_RAW",
                               Path(__file__).resolve().parent.parent / "data" / "raw")
                ) / "archidekt"


def parse(payload: dict) -> dict | None:
    """One cached deck -> {commander: [...], main: [...], size} or None."""
    zones: dict[str, list[tuple[str, int]]] = {"commander": [], "main": []}
    for c in payload.get("cards") or []:
        cats = set(c.get("categories") or [])
        if cats & NOT_THE_DECK:
            continue
        oracle = ((c.get("card") or {}).get("oracleCard") or {}).get("name")
        if not oracle:
            continue
        zones["commander" if "Commander" in cats else "main"].append(
            (oracle, int(c.get("quantity") or 1)))
    size = sum(n for z in zones.values() for _, n in z)
    if not (MIN_SIZE <= size <= MAX_SIZE):
        return None
    return {**zones, "size": size}


def main() -> int:
    conn = db.connect_corpus()
    # Skip `_`-prefixed sidecars: the fetch index lives beside the payloads as
    # `_index.json` and is a LIST, not a deck. Belt and braces with the isinstance
    # check below, because "a stray file in the data directory" is not a thing
    # that should ever be able to abort an ingest.
    files = sorted(f for f in raw_dir().glob("*.json") if not f.name.startswith("_"))
    if not files:
        print(f"no cached decks under {raw_dir()}")
        return 1
    index = _name_index(conn)
    now = datetime.now(timezone.utc).isoformat()

    existing = conn.execute(
        "SELECT COUNT(*) FROM deck WHERE source=?", (SOURCE,)).fetchone()[0]
    if existing:
        # Replace wholesale rather than merge. A half-old, half-new population
        # is not a sample of anything, and the bands would describe neither.
        print(f"  replacing {existing} existing {SOURCE} decks")
        conn.execute("DELETE FROM deck WHERE source=?", (SOURCE,))
        conn.commit()

    stats = Counter()
    unresolved: Counter = Counter()
    for path in files:
        stats["files"] += 1
        try:
            payload = json.loads(path.read_text())
        except Exception:
            stats["unreadable"] += 1
            continue
        if not isinstance(payload, dict):
            stats["unreadable"] += 1
            continue
        deck = parse(payload)
        if not deck:
            stats["incomplete"] += 1
            continue

        rows, missing = [], 0
        for zone in ("commander", "main"):
            for name, qty in deck[zone]:
                hit = index.get(_name_key(name))
                if not hit:
                    unresolved[name] += 1
                    missing += 1
                    continue
                rows.append((hit[0], zone, qty))
        # A deck we cannot fully read is not a deck we can count roles in.
        # Dropping it is the same judgement COVERAGE_GATE makes downstream.
        if missing:
            stats["dropped_unresolved"] += 1
            continue

        cur = conn.execute(
            "INSERT INTO deck (name, format, source, source_ref, notes, created_at,"
            " target_bracket) VALUES (?,?,?,?,?,?,?)",
            (payload.get("name") or f"archidekt {payload.get('id')}", "commander",
             SOURCE, str(payload.get("id")),
             f"created {payload.get('createdAt')}", now,
             payload.get("edhBracket")))
        merged: dict[tuple, int] = {}
        for oid, zone, n in rows:
            merged[(oid, zone)] = merged.get((oid, zone), 0) + n
        conn.executemany(
            "INSERT INTO deck_card (deck_id, oracle_id, zone, quantity) VALUES (?,?,?,?)",
            [(cur.lastrowid, oid, zone, n) for (oid, zone), n in merged.items()])
        stats["decks"] += 1
        stats["cards"] += sum(merged.values())
        if stats["decks"] % 100 == 0:
            conn.commit()
    conn.commit()

    print(f"  files {stats['files']}  ->  ingested {stats['decks']} decks, "
          f"{stats['cards']:,} card slots")
    print(f"  skipped: {stats['incomplete']} incomplete "
          f"({MIN_SIZE}-{MAX_SIZE} required), "
          f"{stats['dropped_unresolved']} with an unresolvable card, "
          f"{stats['unreadable']} unreadable")
    with_bracket = conn.execute(
        "SELECT COUNT(*) FROM deck WHERE source=? AND target_bracket IS NOT NULL",
        (SOURCE,)).fetchone()[0]
    print(f"  self-declared bracket on {with_bracket} of them")
    if unresolved:
        print(f"  {len(unresolved)} distinct unresolved names "
              f"({sum(unresolved.values())} slots); most common:")
        for name, n in unresolved.most_common(15):
            print(f"    {n:4d}  {name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

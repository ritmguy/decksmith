"""Commander Spellbook combo ingest.

One 618MB bulk file rather than 400+ paged requests. Streamed with ijson so
memory stays flat. Cards carry `oracleId`, so this joins to our corpus with no
name matching.

`bracketTag` is Spellbook's per-combo power rating and is the missing input for
Commander bracket detection: a Ruthless combo disqualifies a low bracket even
when Game Changer count is zero.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

import ijson

from .scryfall import RAW_DIR

# Under DECKSMITH_RAW like every other bulk file. It was built from the source
# tree -- `/app/data/raw` inside the image, where nothing lives -- so the
# weekly `cron` run on 2026-09-13 found no file and, because the tables were
# emptied first, left the live corpus with ZERO combos: no combo findings, no
# combo upgrades, and bracket detection blind to two-card lines.
BULK = RAW_DIR / "cs_variants.json"
BATCH = 2000

TAGS = {"R": "Ruthless", "S": "Spicy", "P": "Powerful", "O": "Oddball",
        "C": "Core", "E": "Exhibition", "B": "Banned"}


def ingest(conn: sqlite3.Connection, path: Path = BULK) -> dict:
    # Refuse BEFORE deleting anything. A refresh that cannot read its input
    # must leave yesterday's combos in place, not an empty table that every
    # page then reads as "this deck has no combos" with full confidence.
    path = Path(path)
    if not path.is_file() or path.stat().st_size == 0:
        raise FileNotFoundError(
            f"no Commander Spellbook bulk file at {path} -- nothing was changed")
    known = {r[0] for r in conn.execute("SELECT oracle_id FROM card")}
    for t in ("combo_legality", "combo_produces", "combo_card", "combo"):
        conn.execute(f"DELETE FROM {t}")
    conn.commit()

    combos, cards, prod, legal = [], [], [], []
    stats = {"combos": 0, "cards": 0, "unmatched": 0, "skipped_no_card": 0}

    def flush():
        conn.executemany(
            "INSERT OR REPLACE INTO combo (id,status,identity,bracket_tag,"
            "popularity,mana_needed,mana_value_needed,card_count,template_count,"
            "description,notable_prereqs) VALUES (?,?,?,?,?,?,?,?,?,?,?)", combos)
        conn.executemany(
            "INSERT OR REPLACE INTO combo_card (combo_id,oracle_id,quantity,"
            "must_be_commander,zones) VALUES (?,?,?,?,?)", cards)
        conn.executemany(
            "INSERT OR REPLACE INTO combo_produces (combo_id,feature) VALUES (?,?)", prod)
        conn.executemany(
            "INSERT OR REPLACE INTO combo_legality (combo_id,format) VALUES (?,?)", legal)
        conn.commit()
        combos.clear(); cards.clear(); prod.clear(); legal.clear()

    with open(path, "rb") as fh:
        for v in ijson.items(fh, "variants.item"):
            cid = v.get("id")
            uses = v.get("uses") or []
            rows = []
            for u in uses:
                oid = (u.get("card") or {}).get("oracleId")
                if not oid:
                    continue
                if oid not in known:
                    stats["unmatched"] += 1
                    continue
                rows.append((cid, oid, u.get("quantity") or 1,
                             int(bool(u.get("mustBeCommander"))),
                             ",".join(u.get("zoneLocations") or [])))
            if not rows:
                stats["skipped_no_card"] += 1
                continue

            combos.append((
                cid, v.get("status"), v.get("identity"), v.get("bracketTag"),
                int(v.get("popularity") or 0), v.get("manaNeeded"),
                int(v.get("manaValueNeeded") or 0), len(rows),
                len(v.get("requires") or []),
                (v.get("description") or "")[:2000],
                (v.get("notablePrerequisites") or "")[:1000]))
            # dedupe: a combo may list the same card twice
            seen = set()
            for r in rows:
                if r[1] in seen:
                    continue
                seen.add(r[1]); cards.append(r)
            for p in v.get("produces") or []:
                name = (p.get("feature") or {}).get("name")
                if name:
                    prod.append((cid, name))
            for fmt, ok in (v.get("legalities") or {}).items():
                if ok:
                    legal.append((cid, fmt))

            stats["combos"] += 1
            stats["cards"] += len(seen)
            if len(combos) >= BATCH:
                flush()
                print(f"\r    {stats['combos']:,} combos", end="", flush=True)
    flush()
    print(f"\r    {stats['combos']:,} combos, {stats['cards']:,} card links "
          f"({stats['unmatched']} unmatched refs, {stats['skipped_no_card']} skipped)")
    return stats

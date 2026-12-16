"""Commander Spellbook combo ingest.

One bulk file rather than 400+ paged requests: 801 MB on 2026-12-10, streamed
with ijson so memory stays flat. Cards carry `oracleId`, so this joins to our
corpus with no name matching.

**`download` fetches it; until 2026-12-10 nothing did.** The weekly cron line
re-read one file downloaded by hand on 2026-08-31, so for three months live
held 108,573 combos while Spellbook published 132,320, and every run was
logged `ok`. Spellbook regenerates the export often (its Last-Modified was
half an hour old when probed on 2026-12-10), so the weekly run now fetches it
whenever the server's copy differs from the one on disk.

`bracketTag` is Spellbook's per-combo power rating and is the missing input for
Commander bracket detection: a Ruthless combo disqualifies a low bracket even
when Game Changer count is zero.
"""
from __future__ import annotations

import math
import os
import sqlite3
import urllib.request
from email.utils import parsedate_to_datetime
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

# Commander Spellbook's bulk export: S3 behind it, no gzip on offer (2026-12-10).
URL = "https://json.commanderspellbook.com/variants.json"
UA = "decksmith/0.1 (personal deck analysis tool)"

# A refresh may not shrink the combos below 90% of what is loaded unless
# forced. The count only grew between the two exports on record (108,573 on
# 2026-08-31, 132,320 on 2026-12-10), so a run that loses a tenth is a broken
# export, not curation. An empty table takes whatever parses: a first load.
MIN_SHARE = 0.9


class Refused(RuntimeError):
    """The export read back too thin to replace the combos. Nothing changed."""


def download(dest: Path | None = None) -> tuple[Path, str | None, bool]:
    """Fetch the export into `dest` (default `BULK`) unless the copy there is
    the server's already. Returns (path, the export's Last-Modified as ISO,
    whether it was downloaded).

    "The same" is size plus Last-Modified, which the download stamps onto the
    file as its mtime. Written to `.part`, checked against Content-Length and
    only then renamed over the old file, so a dropped connection leaves last
    week's export in place rather than half of this week's.
    """
    dest = Path(dest or BULK)
    dest.parent.mkdir(parents=True, exist_ok=True)
    head = urllib.request.Request(URL, method="HEAD", headers={"User-Agent": UA})
    with urllib.request.urlopen(head, timeout=60) as resp:
        size = int(resp.headers.get("Content-Length") or 0)
        when = _when(resp.headers.get("Last-Modified"))
    if (when and dest.is_file() and dest.stat().st_size == size
            and int(dest.stat().st_mtime) == int(when.timestamp())):
        print(f"  cached: {dest.name} (exported {when.date()})")
        return dest, when.isoformat(), False

    tmp = dest.with_name(dest.name + ".part")
    get = urllib.request.Request(URL, headers={"User-Agent": UA})
    with urllib.request.urlopen(get, timeout=600) as resp, open(tmp, "wb") as fh:
        # The GET's own headers: the export can be regenerated between the
        # HEAD and the GET, and the HEAD's size would then fail a good file.
        size = int(resp.headers.get("Content-Length") or 0)
        when = _when(resp.headers.get("Last-Modified")) or when
        print(f"  downloading Commander Spellbook's export"
              f" ({size / 1e6:,.0f} MB, exported {when.date() if when else 'undated'})...")
        got = 0
        while chunk := resp.read(1 << 20):
            fh.write(chunk)
            got += len(chunk)
    if size and got != size:
        tmp.unlink()
        raise OSError(f"the export stopped at {got:,} of {size:,} bytes; "
                      f"{dest.name} was kept as it was")
    if when:
        os.utime(tmp, (when.timestamp(), when.timestamp()))
    os.replace(tmp, dest)
    return dest, when.isoformat() if when else None, True


def _when(header: str | None):
    try:
        return parsedate_to_datetime(header) if header else None
    except (TypeError, ValueError):
        return None


def ingest(conn: sqlite3.Connection, path: Path = BULK, *, force: bool = False) -> dict:
    """Replace the combo tables with the export at `path`.

    The DELETE and every INSERT are ONE transaction (the precons' rule,
    `mtgjson.ingest_precons`). Until 2026-12-10 the tables were emptied and
    committed first and then refilled 2,000 at a time, so for the 2-2.5
    minutes of every Sunday's run the web app -- reading under WAL -- saw a
    deck's combos as missing or partial, and an export that failed to parse
    part way would have stayed half-loaded. Now a reader sees the old set or
    the new one, and a broken file, or one under `MIN_SHARE` of what is
    loaded, rolls back.
    """
    # Refuse BEFORE deleting anything. A refresh that cannot read its input
    # must leave yesterday's combos in place, not an empty table that every
    # page then reads as "this deck has no combos" with full confidence.
    path = Path(path)
    if not path.is_file() or path.stat().st_size == 0:
        raise FileNotFoundError(
            f"no Commander Spellbook bulk file at {path} -- nothing was changed")
    known = {r[0] for r in conn.execute("SELECT oracle_id FROM card")}
    current = conn.execute("SELECT COUNT(*) FROM combo").fetchone()[0]
    try:
        if not conn.in_transaction:
            conn.execute("BEGIN")
        stats = _replace(conn, path, known)
        floor = math.ceil(current * MIN_SHARE)
        if stats["combos"] < floor and not force:
            raise Refused(
                f"{path.name} held {stats['combos']:,} usable combos, fewer than "
                f"{floor:,} ({MIN_SHARE:.0%} of the {current:,} loaded), so they were kept. "
                f"Nothing changed. `--force` replaces them anyway.")
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    print(f"\r    {stats['combos']:,} combos, {stats['cards']:,} card links "
          f"({stats['unmatched']} unmatched refs, {stats['skipped_no_card']} skipped;"
          f" replaced {current:,})")
    return stats | {"replaced": current}


def _replace(conn: sqlite3.Connection, path: Path, known: set[str]) -> dict:
    """Empty the combo tables and load `path` into them, inside the caller's
    transaction: nothing here commits."""
    for t in ("combo_legality", "combo_produces", "combo_card", "combo"):
        conn.execute(f"DELETE FROM {t}")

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
    return stats

"""The card-role snapshot a fresh clone starts from, and restoring any export.

`data/annotations.json.gz` is git-tracked so a clone gets card roles without
paying for an annotation pass of its own (README quick start, install.md step
4). Until 2026-12-10 it was a plain `annotations export` of 2026-09-01 --
every version then present, v15 the broadest -- and three things made it the
wrong thing to ship:

- **It could not be imported.** 5 of its 85,059 rows sit on retired `A-`
  cards (A-Navigation Orb, A-Ominous Parcel, A-Phantom Carriage, A-Scout the
  Wilderness, A-Sprouting Goblin) that a fresh `ingest oracle` never creates.
  The foreign key refused them, the whole import rolled back, and a clone had
  no card roles at all. Found 2026-12-10 by running the install docs against
  an empty database.
- **It overwrote fresher data.** It carried the rule pass (v1), which `ingest
  oracle` recomputes from card text just before the import runs, so the
  September copy replaced December's rule output.
- **It was behind.** Live had read v18 since September; clones got v15.

`ship()` writes what a clone reads and nothing else: the hand baseline
(`BASELINE_VERSION`, what the Card data page scores against) and the active
paid pass (`active_version`), on cards that are not retired. No eval runs (v3
to v17 and v19 to v21 on 2026-12-10), which nothing outside `evaluate` reads.

`restore()` imports any export -- the shipped snapshot or the weekly backup --
and skips rows on a card this corpus lacks, counting them, instead of losing
every row to one. That also mends the old snapshot already in people's
clones.

Kept out of `annotate.py` on purpose: that module is the Anthropic-native
paid pipeline (CLAUDE.md), and moving rows between a file and a table is not.
"""
from __future__ import annotations

import gzip
import io
import json
import os
import sqlite3
from pathlib import Path

from . import db
from .annotate import BASELINE_VERSION, active_version

COLUMNS = "oracle_id, predicate, role, value, confidence, source, version"
QUALIFIED = ", ".join("p." + c for c in COLUMNS.split(", "))


def shipped_path() -> Path:
    """`data/annotations.json.gz`: the tracked file on the host, and the same
    file through the `./data` mount in a container (`/data`). Not a path from
    the package's own directory, which in the image is not the mount -- the
    mistake `cli.ANNOTATIONS_BACKUP`'s comment records."""
    return db.DB_DIR.parent / "annotations.json.gz"


def ship(conn: sqlite3.Connection, path: Path | str | None = None) -> dict:
    """Write the snapshot a clone imports. Byte-for-byte the same file for the
    same rows (sorted, no date inside, gzip timestamp zeroed), so re-shipping
    an unchanged corpus leaves git nothing to commit; git says when it
    changed."""
    active = active_version(conn)
    if active == BASELINE_VERSION:
        raise ValueError("no paid annotation pass covers more cards than the hand "
                         f"baseline (v{BASELINE_VERSION}): nothing worth shipping")
    keep = (BASELINE_VERSION, active)
    on = "FROM card_predicate p JOIN card c USING (oracle_id) WHERE p.version IN (?, ?)"
    rows = [list(r) for r in conn.execute(
        f"""SELECT {QUALIFIED} {on} AND c.retired_at IS NULL
             ORDER BY p.version, p.oracle_id, p.predicate, p.role""", keep)]
    retired = conn.execute(f"SELECT COUNT(*) {on} AND c.retired_at IS NOT NULL",
                           keep).fetchone()[0]
    if not rows:
        raise ValueError("no annotation rows to ship")
    cards = {v: len({r[0] for r in rows if r[6] == v}) for v in keep}
    payload = {"rows": rows, "n": len(rows),
               "shipped": {"baseline": BASELINE_VERSION, "active": active,
                           "cards": cards}}

    path = Path(path) if path else shipped_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", mtime=0) as gz:
        gz.write(json.dumps(payload, separators=(",", ":")).encode())
    # Beside it and renamed: a run killed halfway must not leave a truncated
    # file where the tracked one was.
    tmp = path.with_name(f".{path.name}.part")
    tmp.write_bytes(buf.getvalue())
    os.replace(tmp, path)
    return {"rows": len(rows), "cards": cards, "baseline": BASELINE_VERSION,
            "active": active, "retired_rows": retired, "path": str(path)}


def restore(conn: sqlite3.Connection, path: Path | str) -> dict:
    """Load an export into `card_predicate`: rows on a card this corpus has
    replace their twins, and rows on a card it lacks -- retired, or printed
    after its card data -- are skipped and counted. A corpus with no cards at
    all is refused, because every row would be skipped and the run would look
    like it worked."""
    path = str(path)
    opener = gzip.open if path.endswith(".gz") else open
    with opener(path, "rt") as fh:
        payload = json.load(fh)
    rows = [tuple(r) for r in payload["rows"]]
    have = {r[0] for r in conn.execute("SELECT oracle_id FROM card")}
    if not have:
        raise ValueError("this corpus has no cards yet: run `decksmith ingest oracle` "
                         "first, then import")
    kept = [r for r in rows if r[0] in have]
    lacking = {r[0] for r in rows if r[0] not in have}
    conn.executemany(f"INSERT OR REPLACE INTO card_predicate ({COLUMNS})"
                     " VALUES (?,?,?,?,?,?,?)", kept)
    conn.commit()
    return {"rows": len(kept), "skipped": len(rows) - len(kept),
            "skipped_cards": len(lacking), "versions": sorted({r[6] for r in kept})}

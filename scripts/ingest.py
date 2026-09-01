#!/usr/bin/env python3
"""Ingest Scryfall bulk data into the local corpus.

  ingest.py oracle      # unique gameplay cards (fast, ~150MB)
  ingest.py printings   # every print, prices, sets (~500MB)
  ingest.py all
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from decksmith import db, scryfall


def main(argv: list[str]) -> int:
    what = argv[1] if len(argv) > 1 else "all"
    force = "--force" in argv

    conn = db.connect()
    db.init_schema(conn)
    print(f"corpus: {db.CORPUS_PATH}")

    if what in ("oracle", "all"):
        print("[oracle-cards]")
        started = scryfall._now()
        path, updated = scryfall.download("oracle_cards", force)
        n = scryfall.ingest_oracle(conn, path)
        scryfall.log(conn, "scryfall", "oracle_cards", updated, n, started)

    if what in ("printings", "all"):
        print("[default-cards]")
        started = scryfall._now()
        path, updated = scryfall.download("default_cards", force)
        n = scryfall.ingest_printings(conn, path)
        scryfall.log(conn, "scryfall", "default_cards", updated, n, started)

    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

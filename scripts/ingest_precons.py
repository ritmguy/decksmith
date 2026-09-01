#!/usr/bin/env python3
"""Ingest MTGJSON Commander precons as a labelled bracket-2 corpus."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from decksmith import db, mtgjson

conn = db.connect_corpus()
conn.execute("DELETE FROM deck WHERE source='mtgjson_precon'")
conn.commit()
print("[mtgjson commander precons]")
mtgjson.ingest_precons(conn)

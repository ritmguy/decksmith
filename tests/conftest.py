"""Tests run against a disposable COPY of the database.

The annotation test writes and cleans up card_predicate rows. Pointed at the
real database that silently destroys live annotations -- which is exactly what
happened once. Isolate it before any test module imports decksmith.db.
"""
import os
import shutil
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REAL = ROOT / "data" / "db" / "decksmith.sqlite"

_tmp = Path(tempfile.mkdtemp(prefix="decksmith-test-")) / "test.sqlite"
if REAL.exists():
    shutil.copy2(REAL, _tmp)
    for suffix in ("-wal", "-shm"):
        side = REAL.with_name(REAL.name + suffix)
        if side.exists():
            shutil.copy2(side, _tmp.with_name(_tmp.name + suffix))
os.environ["DECKSMITH_DB"] = str(_tmp)

"""Tests run against a disposable COPY of both databases.

The annotation test writes and cleans up card_predicate rows. Pointed at the
real corpus that silently destroys live annotations -- which is exactly what
happened once. Isolate before any test module imports decksmith.db.

Both sides are copied: the shared corpus AND every user file, into one throwaway
directory that `DECKSMITH_DB_DIR` then points at.
"""
import os
import shutil
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REAL_DIR = ROOT / "data" / "db"

_tmp = Path(tempfile.mkdtemp(prefix="decksmith-test-"))
(_tmp / "users").mkdir()


def _copy(src: Path, dst: Path) -> None:
    if not src.exists():
        return
    shutil.copy2(src, dst)
    for suffix in ("-wal", "-shm"):
        side = src.with_name(src.name + suffix)
        if side.exists():
            shutil.copy2(side, dst.with_name(dst.name + suffix))


_copy(REAL_DIR / "corpus.sqlite", _tmp / "corpus.sqlite")
for _u in sorted((REAL_DIR / "users").glob("*.sqlite")) if (REAL_DIR / "users").exists() else []:
    _copy(_u, _tmp / "users" / _u.name)

os.environ["DECKSMITH_DB_DIR"] = str(_tmp)

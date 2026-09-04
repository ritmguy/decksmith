"""Tests run against a disposable COPY of both databases.

The annotation test writes and cleans up card_predicate rows. Pointed at the
real corpus that silently destroys live annotations -- which is exactly what
happened once. Isolate before any test module imports decksmith.db.

Both sides are copied: the shared corpus AND every user file, into one throwaway
directory that `DECKSMITH_DB_DIR` then points at.

THROWAWAY MEANS THROWAWAY. The copy runs at import time rather than in a
fixture -- it has to beat the first `import decksmith.db` -- and for a while
nothing deleted it again. At 586MB of corpus per run that reached 263 orphaned
directories and 132GB of /tmp, which is 15% of this disk. `atexit` is the
matching half of a module-level mkdtemp; set DECKSMITH_KEEP_TEST_DB=1 to hold
one open for debugging.
"""
import atexit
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


@atexit.register
def _cleanup() -> None:
    # Belt and braces: only ever remove a directory this module made, inside
    # the system temp dir. A stray DECKSMITH_DB_DIR must never be deletable
    # through here.
    if os.environ.get("DECKSMITH_KEEP_TEST_DB"):
        print(f"\n[conftest] kept {_tmp}")
        return
    root = Path(tempfile.gettempdir()).resolve()
    if _tmp.name.startswith("decksmith-test-") and _tmp.resolve().parent == root:
        shutil.rmtree(_tmp, ignore_errors=True)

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


def _operator(files: list[Path]) -> list[Path]:
    """The one member file the suite reads: `DECKSMITH_USER`, else the admin.

    The suite was written when Chris was the only member, and five modules
    still ask `db.resolve_user()` for "the" user at import time. The first pod
    sign-up (`pattrick`, 2026-11-17 21:33) made that raise SystemExit at
    collection: **no tests ran**, not a single red one. Copying every file
    would also copy another member's private decks into /tmp on every run.
    So the copy holds the operator alone, and the single-user premise is true
    of the copy whatever the live directory holds. Tests that need two members
    make them (test_tenancy, test_auth).
    """
    if len(files) <= 1:
        return files
    want = os.environ.get("DECKSMITH_USER")
    if want:
        return [f for f in files if f.stem == want]
    import sqlite3
    admins = []
    for f in files:
        c = sqlite3.connect(f"file:{f}?mode=ro", uri=True)
        try:
            row = c.execute("SELECT value FROM user_meta WHERE key='admin'").fetchone()
        finally:
            c.close()
        if row and row[0] == "1":
            admins.append(f)
    if len(admins) != 1:
        raise SystemExit(
            f"conftest: {len(files)} members and {len(admins)} admins -- name the "
            f"one the suite reads: DECKSMITH_USER=<name> pytest")
    return admins


_copy(REAL_DIR / "corpus.sqlite", _tmp / "corpus.sqlite")
_users = sorted((REAL_DIR / "users").glob("*.sqlite")) if (REAL_DIR / "users").exists() else []
for _u in _operator(_users):
    _copy(_u, _tmp / "users" / _u.name)

os.environ["DECKSMITH_DB_DIR"] = str(_tmp)


def pytest_configure(config) -> None:
    """Say WHY, once, when the corpus is not there.

    Measured 2026-09-11 on a tree with no `data/db`: **231 failed, 129 passed,
    37 errors, 0 skipped.** The suite does not pass vacuously -- the worry in
    `plans/INDEX.md` item 2 -- it fails hard, and it fails as 231 separate
    `no such table: card` tracebacks that say nothing about the cause. The
    tests that need a corpus are the majority and are not marked, so this does
    not skip them; it makes the wall legible instead of silent.
    """
    corpus = _tmp / "corpus.sqlite"
    if corpus.exists() and corpus.stat().st_size > 0:
        return
    config.stash  # touch, so a bare pytest still imports cleanly
    print(
        f"\n{'=' * 72}\n"
        f"  NO CORPUS at {REAL_DIR / 'corpus.sqlite'}\n\n"
        f"  ~230 of these tests measure against the shared corpus (cards,\n"
        f"  printings, the metagame, the 190 precons) and will fail with\n"
        f"  'no such table'. That is a missing 600MB database, not a broken\n"
        f"  tree. Build it with:  decksmith ingest all\n"
        f"{'=' * 72}\n")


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

"""The user database has two ways to come into existence, and they must agree.

`sql/user_schema.sql` provisions a NEW user. `db._migrate_user` brings an
EXISTING one forward on connect. Nothing forces the two to describe the same
database, and a divergence is silent: the older file is missing a column or a
table, every query against it raises at some unrelated moment, and the trigger
is "this user is older than that feature" -- which nobody thinks to check.
"""
import sqlite3
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from decksmith import db


def _schema(conn) -> set[str]:
    """Every table, index and column, as comparable text."""
    out = set()
    for name, kind in conn.execute(
            "SELECT name, type FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"):
        out.add(f"{kind}:{name}")
        if kind == "table":
            for r in conn.execute(f"PRAGMA table_info({name})"):
                out.add(f"column:{name}.{r[1]}:{r[2].upper()}")
    return out


def _fresh(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.executescript((db.ROOT / "sql" / "user_schema.sql").read_text())
    conn.commit()
    return conn


def test_a_provisioned_user_and_a_migrated_one_have_the_same_schema():
    with tempfile.TemporaryDirectory() as d:
        new = _fresh(Path(d) / "new.sqlite")
        migrated = _fresh(Path(d) / "old.sqlite")
        # Rewind it to the shape it had before the newest migration, then let
        # the migration bring it forward -- the actual upgrade path.
        for table, column, _ in db._USER_COLUMNS:
            cols = [r[1] for r in migrated.execute(f"PRAGMA table_info({table})")]
            if column in cols:
                migrated.execute(f"ALTER TABLE {table} DROP COLUMN {column}")
        for ddl in db._USER_TABLES:
            name = ddl.split("EXISTS", 1)[1].split("(", 1)[0].strip()
            migrated.execute(f"DROP TABLE IF EXISTS {name}")
        migrated.commit()
        db._migrate_user(migrated)
        assert _schema(migrated) == _schema(new)


def test_the_migration_is_idempotent():
    with tempfile.TemporaryDirectory() as d:
        conn = _fresh(Path(d) / "u.sqlite")
        db._migrate_user(conn)
        before = _schema(conn)
        db._migrate_user(conn)
        assert _schema(conn) == before


def test_old_runs_survive_the_move_to_a_run_table():
    """Runs used to be DISTINCT run_id over `finding`. A database written that
    way has history that would vanish from the page the moment runs() started
    reading deck_run instead."""
    with tempfile.TemporaryDirectory() as d:
        conn = _fresh(Path(d) / "u.sqlite")
        conn.execute("DROP TABLE deck_run")
        conn.execute("INSERT INTO deck (id, name, format) VALUES (1, 'd', 'modern')")
        conn.execute("""INSERT INTO finding
            (deck_id, layer, code, claim, severity, run_id, created_at)
            VALUES (1, 'measurement', 'X', 'c', 'info', 'abc123', '2026-01-01')""")
        conn.commit()
        db._migrate_user(conn)
        assert conn.execute("SELECT run_id, deck_id, created_at FROM deck_run"
                            ).fetchall() == [("abc123", 1, "2026-01-01")]

"""The user database has two ways to come into existence, and they must agree.

`sql/user_schema.sql` provisions a NEW user. `db._migrate_user` brings an
EXISTING one forward on connect. Nothing forces the two to describe the same
database, and a divergence is silent: the older file is missing a column or a
table, every query against it raises at some unrelated moment, and the trigger
is "this user is older than that feature" -- which nobody thinks to check.
"""
import sqlite3
import tempfile
from pathlib import Path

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


def test_a_new_user_and_an_old_one_converge_on_the_same_schema():
    """Both routes end at `_migrate_user`, so both are run here.

    `create_user()` writes user_schema.sql and the FIRST `connect()` migrates;
    an existing database just migrates. The test used to compare a raw
    provisioned file against a migrated one, which only held while everything
    in db.py was also mirrored in the SQL. The triggers are deliberately
    defined once, in `_USER_TRIGGERS`, so that comparison started failing for a
    reason that was not a bug. What must be true is that the two paths CONVERGE.
    """
    with tempfile.TemporaryDirectory() as d:
        new = _fresh(Path(d) / "new.sqlite")
        old = _fresh(Path(d) / "old.sqlite")
        # Rewind one to the shape it had before the newest migration.
        for table, column, _ in db._USER_COLUMNS:
            cols = [r[1] for r in old.execute(f"PRAGMA table_info({table})")]
            if column in cols:
                old.execute(f"ALTER TABLE {table} DROP COLUMN {column}")
        for ddl in db._USER_TABLES:
            old.execute("DROP TABLE IF EXISTS "
                        + ddl.split("EXISTS", 1)[1].split("(", 1)[0].strip())
        for ddl in db._USER_TRIGGERS:
            old.execute("DROP TRIGGER IF EXISTS "
                        + ddl.split("EXISTS", 1)[1].split("\n", 1)[0].strip())
        old.commit()
        db._migrate_user(new)
        db._migrate_user(old)
        assert _schema(old) == _schema(new)


def test_the_migration_creates_everything_it_is_the_only_source_of():
    """The triggers exist ONLY in `_USER_TRIGGERS`, so nothing else can catch a
    migration that quietly stopped creating them -- and a missing
    `deck_touch_*` is silent: edits still work, `updated_at` just stops moving
    and the Decks page sorts by a frozen timestamp."""
    with tempfile.TemporaryDirectory() as d:
        conn = _fresh(Path(d) / "u.sqlite")
        db._migrate_user(conn)
        got = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='trigger'")}
        assert got == {"deck_touch_insert", "deck_touch_update", "deck_touch_delete"}
        cols = {r[1] for r in conn.execute("PRAGMA table_info(deck)")}
        assert "updated_at" in cols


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


def test_builds_arrive_with_every_named_match_filed_under_its_deck():
    """plans/opponents.md O3: before builds a name had one named row, so the
    column's arrival files every log row of that name under it. Once."""
    with tempfile.TemporaryDirectory() as d:
        conn = _fresh(Path(d) / "old.sqlite")
        conn.execute("ALTER TABLE field_deck DROP COLUMN build_of")
        conn.execute("ALTER TABLE field_deck DROP COLUMN build")
        said = conn.execute("""INSERT INTO field_deck (format, name, seen_at, source, complete, cards)
                               VALUES ('historic', 'Goblins', 'x', 'said', 0, '[]')""").lastrowid
        logs = [conn.execute(f"""INSERT INTO field_deck (format, name, seen_at, source, complete,
                                     cards) VALUES ('historic', '{n}', 'x', 'log', 0, '[]')""").lastrowid
                for n in ("goblins", "Unplaced")]
        conn.commit()
        db._migrate_user(conn)
        got = [conn.execute("SELECT build_of FROM field_deck WHERE id=?", (i,)).fetchone()[0]
               for i in logs]
        assert got == [said, None]
        db._migrate_user(conn)                       # idempotent: nothing moves twice
        conn.close()

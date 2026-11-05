"""One corpus, one file per user, and the trap that arrangement creates.

`deck` and `deck_card` exist in BOTH databases -- the corpus holds the precons
(190, then 198 from the 2026-11-01 refresh) that `role_budget` derives its
bands from, the user's file holds their own
decks. SQLite resolves an unqualified name against `main` first, so bare `deck`
is always the user's, and a precon query that forgets `corpus.` returns nothing
at all rather than failing.

That is not a hypothetical. When the databases were first split, `baselines()`
kept reporting `n=190` while every median silently became 0.0, because
`deck_stats` read the user's `deck_card` for precon deck ids. These tests exist
to make that specific silence loud.
"""
import sqlite3
import tempfile
from pathlib import Path

from decksmith import audit, db, role_budget

assert "decksmith-test-" in str(db.CORPUS_PATH), (
    f"refusing to run against {db.CORPUS_PATH} -- conftest did not isolate the DB")


def _empty_user_conn():
    """A connection whose user database is EMPTY, corpus attached as normal.

    This is the fixture that catches an unqualified precon query: with no user
    decks at all, anything reading bare `deck` gets zero rows, so a query that
    should see 190 precons and instead sees the user's decks cannot hide behind
    a plausible-looking number.
    """
    tmp = Path(tempfile.mkdtemp(prefix="decksmith-empty-user-"))
    old = db.USERS_DIR
    db.USERS_DIR = tmp
    try:
        db.create_user("nobody")
        conn = db.connect("nobody")
    finally:
        db.USERS_DIR = old
    return conn


# --------------------------------------------------------------- resolution

def test_bare_names_resolve_to_the_users_own_tables():
    conn = db.connect()
    theirs = {r[0] for r in conn.execute("SELECT source FROM deck")}
    assert "mtgjson_precon" not in theirs, (
        "bare `deck` returned precons -- the corpus is shadowing the user file")


def test_corpus_tables_resolve_without_qualification():
    """`card`, `printing`, `card_predicate` exist only in the corpus, which is
    what lets the ~40 engine queries joining deck_card to card stay unchanged."""
    conn = db.connect()
    assert conn.execute("SELECT COUNT(*) FROM card").fetchone()[0] > 30_000
    assert conn.execute("SELECT COUNT(*) FROM card_predicate").fetchone()[0] > 0


def _precons(conn) -> int:
    return conn.execute(
        "SELECT COUNT(*) FROM corpus.deck WHERE source='mtgjson_precon'").fetchone()[0]


def test_precons_live_in_the_corpus_and_only_there():
    """Every precon the last good refresh wrote, and no fewer.

    This pinned 190, and went 190 -> 198 on the 2026-11-01 refresh (+5 FDC,
    +2 SLD, +1 FRC, none removed): a test about WHERE precons live had become
    a test about how many MTGJSON publishes. It reads the count from the
    refresh's own `ingest_log` row instead, while `mtgjson.ingest_precons`
    refuses a refresh that would leave under 90% of the current population
    (`MIN_SHARE`, test_mtgjson.py), and a corpus holding fewer than the
    refresh wrote still fails here."""
    conn = db.connect()
    logged = conn.execute(
        """SELECT row_count FROM corpus.ingest_log WHERE source='precons'
             AND status='ok' ORDER BY id DESC LIMIT 1""").fetchone()
    assert logged and logged[0] > 0, "no successful precon refresh is logged"
    assert _precons(conn) == logged[0]


# ------------------------------------------------------------------ the trap

def test_baselines_read_the_precons_not_the_user(capsys=None):
    """THE guard. An empty user database must not change the precon baselines.

    Any precon-population query left unqualified reads `main` instead, finds
    nothing, and every statistic collapses to zero while `n` stays at 190.
    """
    real = audit.baselines(db.connect(), "commander")
    empty = audit.baselines(_empty_user_conn(), "commander")
    # Every precon in the corpus, not a literal: 190 -> 198 on the 2026-11-01
    # refresh, and `n` is what this guard says survives the empty user file.
    assert empty["n"] == _precons(db.connect()), empty
    assert empty["lands"] > 0, (
        "precon baselines went to zero for a user with no decks -- "
        "a precon query is reading bare `deck_card` instead of corpus.deck_card")
    assert empty == real, (
        f"baselines depend on WHICH user is connected; they must not\n"
        f"  real  {real}\n  empty {empty}")


def test_empirical_bands_do_not_depend_on_the_connected_user():
    real = {k: (v[0], v[1]) for k, v in role_budget.effective_targets(db.connect()).items()}
    role_budget._BASELINE_CACHE.clear()
    empty = {k: (v[0], v[1]) for k, v in
             role_budget.effective_targets(_empty_user_conn()).items()}
    role_budget._BASELINE_CACHE.clear()
    assert real == empty, f"bands shifted with the user\n  {real}\n  {empty}"


# ------------------------------------------------------------- provisioning

def test_a_new_user_gets_the_same_schema_as_a_migrated_one():
    """`user add` and scripts/split_db.py must not drift apart."""
    tmp = Path(tempfile.mkdtemp(prefix="decksmith-newuser-"))
    old = db.USERS_DIR
    db.USERS_DIR = tmp
    try:
        db.create_user("fresh")
        fresh = sqlite3.connect(tmp / "fresh.sqlite")
    finally:
        db.USERS_DIR = old
    migrated = sqlite3.connect(db.user_path(db.users()[0]))
    q = ("SELECT name FROM sqlite_master WHERE type IN ('table','index') "
         "AND name NOT LIKE 'sqlite_%' ORDER BY name")
    assert {r[0] for r in fresh.execute(q)} == {r[0] for r in migrated.execute(q)}


def test_user_deck_card_has_no_cross_database_foreign_key():
    """SQLite enforces foreign keys only within one database, and `card` is in
    the corpus. The clause is dropped rather than left to fail at INSERT."""
    conn = sqlite3.connect(db.user_path(db.users()[0]))
    ddl = conn.execute(
        "SELECT sql FROM sqlite_master WHERE name='deck_card'").fetchone()[0]
    assert "REFERENCES card" not in ddl, ddl
    assert "REFERENCES deck" in ddl, "the intra-database cascade was lost too"


def test_resolve_user_refuses_to_guess_between_two_users():
    """One user is unambiguous and needs no flag. Two is the moment guessing
    would start silently reading the wrong person's decks."""
    tmp = Path(tempfile.mkdtemp(prefix="decksmith-two-"))
    old = db.USERS_DIR
    db.USERS_DIR = tmp
    try:
        db.create_user("alice")
        assert db.resolve_user() == "alice"
        db.create_user("bob")
        try:
            db.resolve_user()
        except SystemExit as e:
            assert "alice" in str(e) and "bob" in str(e)
        else:
            raise AssertionError("resolve_user guessed between two users")
    finally:
        db.USERS_DIR = old

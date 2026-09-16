"""The cache key that can see a change a COUNT(*) cannot.

Four caches were keyed on `COUNT(*)` proxies. `metagame.reresolve()` rewrites
`meta_deck_card.oracle_id` in place and `archetypes.classify_all()` fills
`meta_deck.archetype`; neither moves a count, so the baselines built on them
changed while the key did not and the stale answer was served until restart.
"""
import sqlite3
from pathlib import Path

from decksmith import db


def _corpus(tmp_path):
    p = tmp_path / "corpus.sqlite"
    c = sqlite3.connect(p)
    c.execute("CREATE TABLE meta_deck_card (deck_id INT, oracle_id TEXT)")
    c.executemany("INSERT INTO meta_deck_card VALUES (?,NULL)", [(1,), (2,), (3,)])
    c.commit(); c.close()
    return p


def _attached(tmp_path, corpus):
    """The shape `db.connect()` builds: user file as main, corpus ATTACHed."""
    r = sqlite3.connect(tmp_path / "user.sqlite")
    r.execute("ATTACH DATABASE ? AS corpus", (str(corpus),))
    return r


def test_epoch_sees_an_in_place_update_that_no_count_would(tmp_path):
    """This is the whole bug. `reresolve()` sets oracle_id on rows that already
    exist -- COUNT(*) before and after is 3 either way."""
    corpus = _corpus(tmp_path)
    reader = _attached(tmp_path, corpus)
    before_count = reader.execute("SELECT COUNT(*) FROM corpus.meta_deck_card").fetchone()[0]
    before_epoch = db.corpus_epoch(reader)

    writer = sqlite3.connect(corpus)          # cron / CLI, its own process
    writer.execute("UPDATE meta_deck_card SET oracle_id='fixed'")
    writer.commit(); writer.close()

    after_count = reader.execute("SELECT COUNT(*) FROM corpus.meta_deck_card").fetchone()[0]
    assert after_count == before_count, "the old key could not have noticed"
    assert db.corpus_epoch(reader) != before_epoch, "the new key must notice"


def test_epoch_is_stable_across_reads(tmp_path):
    """A key that moved on every read would make the cache a slow no-op."""
    reader = _attached(tmp_path, _corpus(tmp_path))
    first = db.corpus_epoch(reader)
    for _ in range(5):
        reader.execute("SELECT COUNT(*) FROM corpus.meta_deck_card").fetchone()
    assert db.corpus_epoch(reader) == first


def test_touch_corpus_covers_the_same_connection_case(tmp_path):
    """`data_version` does NOT bump for commits on the SAME connection
    (documented SQLite behaviour), which is a CLI that ingests then reads, or a
    test that writes annotations then asks for a baseline.

    The file stamp added on 2026-09-15 usually catches this case as well, but
    it is not the guarantee: two commits inside one mtime tick that leave the
    file the same size would look identical. `touch_corpus()` is the
    guarantee, and it is what mutators call.
    """
    corpus = _corpus(tmp_path)
    conn = sqlite3.connect(corpus)
    before = db.corpus_epoch(conn)
    conn.execute("UPDATE meta_deck_card SET oracle_id='x'"); conn.commit()
    assert conn.execute("PRAGMA main.data_version").fetchone()[0] == before[0], \
        "SQLite really does not bump here"
    db.touch_corpus()
    assert db.corpus_epoch(conn) != before


def test_epoch_reads_the_corpus_schema_not_the_users(tmp_path):
    """`connect()` makes the USER file `main` and attaches the corpus; a
    bare `PRAGMA data_version` would watch the wrong database and miss every
    corpus write. `connect_corpus()` makes the corpus `main`, so both work."""
    corpus = _corpus(tmp_path)
    reader = _attached(tmp_path, corpus)
    before = db.corpus_epoch(reader)
    # Write to the USER file only -- the corpus epoch must not move.
    other_user = sqlite3.connect(tmp_path / "user.sqlite")
    other_user.execute("CREATE TABLE deck (id INT)")
    other_user.execute("INSERT INTO deck VALUES (1)")
    other_user.commit(); other_user.close()
    assert db.corpus_epoch(reader) == before, "a user's own decks are not corpus content"
    # And the corpus-as-main shape resolves too.
    assert db.corpus_epoch(sqlite3.connect(corpus))


def test_no_cache_is_still_keyed_on_a_bare_count(tmp_path):
    """The bug was one pattern copied into four modules."""
    root = Path(__file__).resolve().parent.parent / "decksmith"
    bad = []
    for f in ("role_budget.py", "audit.py", "metagame.py", "sideboard.py"):
        src = (root / f).read_text()
        for marker in ('key = (source, ver, conn.execute(',
                       'ck = (fmt, zone, limit, winners_only, exclude_lands,\n          conn.execute(',
                       'key = conn.execute("SELECT COUNT(*) FROM card")'):
            if marker in src:
                bad.append(f"{f}: {marker[:40]}")
    assert bad == [], bad


# ------------------------------------------------------- corpus migrations
#
# `PRAGMA user_version` was 0, so "has this migration run?" was only answerable
# by reading `sqlite_master`, and every migration re-executed on EVERY ingest
# with a bare except swallowing the duplicate-column error each one raised.

def _sqldir(tmp_path):
    d = tmp_path / "sql"; d.mkdir(exist_ok=True)
    (d / "002_two.sql").write_text("CREATE TABLE two (a);")
    (d / "003_three.sql").write_text("ALTER TABLE two ADD COLUMN b;")
    # Filesystem order is not numeric order: 010 sorts before 002 as a string,
    # and applying it first would ALTER a table 002 has not created yet.
    (d / "010_ten.sql").write_text("ALTER TABLE two ADD COLUMN c;")
    return d


def test_migrations_apply_in_numeric_order_not_glob_order(tmp_path):
    """`glob` returned 003, 002, 006, 004, 005, 008, 007 on this repo, so
    `006_archetypes.sql` ALTERed `meta_deck` before `005` created it."""
    conn = sqlite3.connect(tmp_path / "c.sqlite")
    r = db.apply_migrations(conn, _sqldir(tmp_path))
    assert r["failed"] == [], r["failed"]
    cols = {c[1] for c in conn.execute("PRAGMA table_info(two)")}
    assert cols == {"a", "b", "c"}, "a later ALTER ran before its CREATE"
    assert r["to"] == 10, "stamped to the highest number, not the count"


def test_applied_migrations_do_not_re_run(tmp_path):
    conn = sqlite3.connect(tmp_path / "c.sqlite")
    db.apply_migrations(conn, _sqldir(tmp_path))
    again = db.apply_migrations(conn, _sqldir(tmp_path))
    assert again["applied"] == [], "an ingest should do no schema work twice"
    assert again["from"] == again["to"] == 10


def test_a_new_migration_applies_to_an_already_stamped_database(tmp_path):
    d = _sqldir(tmp_path)
    conn = sqlite3.connect(tmp_path / "c.sqlite")
    db.apply_migrations(conn, d)
    (d / "011_eleven.sql").write_text("ALTER TABLE two ADD COLUMN e;")
    r = db.apply_migrations(conn, d)
    assert r["applied"] == ["011_eleven.sql"] and r["to"] == 11


def test_a_real_failure_is_reported_not_swallowed(tmp_path):
    """The bare `except: pass` this replaces hid `006` failing against a table
    `005` had not created, and a fresh DB came up wrong until a second ingest."""
    d = _sqldir(tmp_path)
    (d / "004_broken.sql").write_text("SELECT * FROM a_table_that_is_not_there;")
    conn = sqlite3.connect(tmp_path / "c.sqlite")
    r = db.apply_migrations(conn, d)
    assert [n for n, _ in r["failed"]] == ["004_broken.sql"]
    assert r["to"] == 0, "a failed run must not stamp itself as done"


def test_an_existing_unstamped_corpus_stamps_without_damage(tmp_path):
    """Every corpus in the wild is at user_version 0 with all of them already
    applied. They re-apply once, harmlessly, because they are idempotent."""
    d = _sqldir(tmp_path)
    conn = sqlite3.connect(tmp_path / "c.sqlite")
    conn.executescript("CREATE TABLE two (a, b, c);")   # pretend: already applied
    r = db.apply_migrations(conn, d)
    assert r["failed"] == [], r["failed"]
    assert r["to"] == 10
    assert {c[1] for c in conn.execute("PRAGMA table_info(two)")} == {"a", "b", "c"}


def test_epoch_sees_another_process_when_the_reader_is_opened_afterwards(tmp_path):
    """The deployment shape: `web/app.py` opens a connection PER REQUEST, and
    `PRAGMA data_version` only moves for commits made while a connection is
    already open. Reproduced 2026-09-15 on plain sqlite: three commits from
    another process, and a connection opened after each one read `1` every
    time. Every corpus cache in the web process was therefore pinned to
    whatever the corpus held when the container started -- the nightly ingest
    was invisible until a deploy restarted it.
    """
    corpus = _corpus(tmp_path)
    before = db.corpus_epoch(_attached(tmp_path, corpus))   # request 1

    writer = sqlite3.connect(corpus)                        # cron, its own process
    writer.execute("UPDATE meta_deck_card SET oracle_id='fixed'")
    writer.commit(); writer.close()

    assert db.corpus_epoch(_attached(tmp_path, corpus)) != before   # request 2


def test_epoch_reads_the_corpus_this_connection_is_attached_to(tmp_path):
    """Two corpora, two keys. Keying on the configured path instead of the
    attached one would make a test's temporary corpus share a key with the real
    one -- a cache that misses every real change and hits on someone else's."""
    one = _corpus(tmp_path)
    other_dir = tmp_path / "other"; other_dir.mkdir()
    two = _corpus(other_dir)
    assert db.corpus_epoch(_attached(tmp_path, one)) != \
        db.corpus_epoch(_attached(other_dir, two))

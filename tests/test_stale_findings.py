"""Findings that know when they are stale (plans/stale-findings.md).

A deck's findings are rows recomputed only when something wrote to the deck.
After the 2026-09-15 deploy every page showed pre-sweep findings until each
deck was re-audited by hand, and both builds of 2026-10-13 needed the same hand
pass. A run now carries the engine that made it and when it was last
confirmed; `audit.refresh_stale` brings stale ones up to date, from the web
warmer at startup and from cron hourly -- never from a GET.

Each test works in a scratch member's file, so a refresh of "every stale deck"
cannot stamp or re-run the session's copy of Chris's decks.
"""
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from decksmith import audit as A, db, edit as E

assert "decksmith-test-" in str(db.CORPUS_PATH), (
    f"refusing to run against {db.CORPUS_PATH} -- conftest did not isolate the DB")

ROOT = Path(__file__).resolve().parent.parent
USER = "stalecheck"


@pytest.fixture
def conn():
    path = db.create_user(USER)
    c = db.connect(USER, corpus_readonly=True)
    try:
        yield c
    finally:
        c.close()
        for p in (path, path.with_name(path.name + "-wal"), path.with_name(path.name + "-shm")):
            p.unlink(missing_ok=True)


def _deck(conn, names, fmt="modern"):
    did = E.create_deck(conn, f"stale {len(names)}", fmt)
    for n in names:
        oid = conn.execute("SELECT oracle_id FROM corpus.card WHERE name=? AND layout"
                           " NOT IN ('token','art_series')", (n,)).fetchone()[0]
        conn.execute("INSERT INTO deck_card (deck_id, oracle_id, zone, quantity)"
                     " VALUES (?,?,'main',4)", (did, oid))
    conn.commit()
    A.persist(conn, did, A.audit(conn, did))
    return did


def _runs(conn, did):
    return conn.execute("SELECT run_id, engine, checked_at, created_at FROM deck_run"
                        " WHERE deck_id=? ORDER BY created_at", (did,)).fetchall()


def test_the_engine_is_a_stable_fingerprint_of_the_package():
    v = A.engine_version()
    assert len(v) == 12 and int(v, 16) >= 0
    assert A.engine_version() == v


def test_a_run_records_the_engine_that_made_it(conn):
    did = _deck(conn, ["Lightning Bolt", "Mountain"])
    (run,) = _runs(conn, did)
    assert run[1] == A.engine_version() and run[2] == run[3]
    assert not A.stale(conn, did)        # made after the copy's last ingest


def test_another_engine_is_stale_and_a_refresh_stamps_rather_than_reruns(conn):
    did = _deck(conn, ["Lightning Bolt", "Mountain"])
    conn.execute("UPDATE deck_run SET engine='0ld0ld0ld0ld' WHERE deck_id=?", (did,))
    conn.commit()
    assert A.stale(conn, did, since=datetime(2000, 1, 1, tzinfo=timezone.utc))
    assert A.refresh(conn, did) == "same"
    (run,) = _runs(conn, did)                   # still one run: the history is changes
    assert run[1] == A.engine_version() and run[2] > run[3]
    assert not A.stale(conn, did, since=datetime(2000, 1, 1, tzinfo=timezone.utc))


def test_a_run_checked_before_the_last_ingest_is_stale(conn):
    did = _deck(conn, ["Lightning Bolt", "Mountain"])
    later = datetime.now(timezone.utc) + timedelta(minutes=1)
    assert A.stale(conn, did, since=later)
    assert not A.stale(conn, did, since=later - timedelta(days=1))
    # The live copy's own ingest log is read when no time is given.
    assert A.last_ingest(conn) is not None


def test_changed_findings_make_a_new_run(conn):
    did = _deck(conn, ["Lightning Bolt", "Mountain"])
    oid = conn.execute("SELECT oracle_id FROM corpus.card WHERE name='Counterspell'"
                       " AND layout='normal'").fetchone()[0]
    conn.execute("INSERT INTO deck_card (deck_id, oracle_id, zone, quantity)"
                 " VALUES (?,?,'main',4)", (did, oid))
    conn.commit()
    before = len(_runs(conn, did))
    assert A.refresh(conn, did) == "new"
    assert len(_runs(conn, did)) == before + 1


def test_refresh_stale_touches_only_stale_decks_and_never_unaudited_ones(conn):
    fresh = _deck(conn, ["Lightning Bolt", "Mountain"])
    old = _deck(conn, ["Counterspell", "Island"])
    never = E.create_deck(conn, "never audited", "modern")
    conn.execute("UPDATE deck_run SET engine=NULL WHERE deck_id=?", (old,))
    conn.commit()
    got = A.refresh_stale(conn)
    assert set(got) == {old} and got[old] == "same", got
    assert not _runs(conn, never)
    assert A.refresh_stale(conn) == {}
    # `between` returning False stops before the next deck.
    conn.execute("UPDATE deck_run SET engine=NULL WHERE deck_id IN (?,?)", (fresh, old))
    conn.commit()
    assert A.refresh_stale(conn, between=lambda: False) == {}


def test_the_page_reads_when_a_run_was_last_checked(conn):
    from decksmith import findings as F
    did = _deck(conn, ["Lightning Bolt", "Mountain"])
    conn.execute("UPDATE deck_run SET engine=NULL WHERE deck_id=?", (did,))
    conn.commit()
    A.refresh(conn, did)
    (r,) = F.runs(conn, did)
    assert r["checked_at"] > r["created_at"]


def test_the_cron_command_re_audits_only_what_is_stale():
    """`decksmith audit --stale` against the test copy: it exits 0, and run a
    second time finds nothing left to do."""
    env = {"DECKSMITH_DB_DIR": str(db.DB_DIR), "PATH": "/usr/bin:/bin"}
    cmd = [sys.executable, "-m", "decksmith", "audit", "--stale"]
    first = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True)
    assert first.returncode == 0, first.stdout + first.stderr
    again = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True)
    assert again.returncode == 0 and again.stdout.strip() == "", again.stdout

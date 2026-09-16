"""The precon ingest refuses before it deletes (plans/sweep-fixes.md A1/S15).

The 190 MTGJSON precons are the ONLY Commander population. The monthly cron
(first due 2026-10-01) used to run `DELETE FROM deck WHERE source=...` and
commit BEFORE fetching anything, so one bad morning at MTGJSON emptied it --
and with zero precons `audit._commander_baselines` raised `KeyError: 'lands'`,
a 500 on every Commander page. Per-deck failures were swallowed, so a run that
fetched no deck at all was logged `ok`.

Every test here runs against a SCRATCH corpus in `tmp_path` with a fake
fetcher: no network, and never the shared test copy, which other tests read.
"""
import sqlite3
import urllib.error
from pathlib import Path

import pytest

from decksmith import cli, db, mtgjson

ROOT = Path(__file__).resolve().parent.parent
CARDS = [f"oid-{i}" for i in range(12)]


def _corpus(tmp_path, precons: int) -> Path:
    path = tmp_path / "corpus.sqlite"
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA foreign_keys = ON")
    db.init_schema(conn)
    db.apply_migrations(conn)
    conn.executemany("INSERT INTO card (oracle_id, name) VALUES (?, ?)",
                     [(o, f"Card {o}") for o in CARDS])
    for i in range(precons):
        cur = conn.execute(
            "INSERT INTO deck (name, format, source, source_ref) VALUES (?,?,?,?)",
            (f"Old {i}", "commander", "mtgjson_precon", f"old-{i}"))
        conn.execute("INSERT INTO deck_card (deck_id, oracle_id, zone, quantity)"
                     " VALUES (?,?,?,?)", (cur.lastrowid, CARDS[0], "main", 1))
    # A user-built deck in the corpus that no precon refresh may touch.
    conn.execute("INSERT INTO deck (name, format, source) VALUES ('Mine', 'commander', 'archidekt')")
    conn.commit()
    conn.close()
    return path


def _fetcher(n_index: int, fail=(), unknown=()):
    """A fake MTGJSON: `n_index` commander decks; slugs in `fail` raise, slugs
    in `unknown` hold only cards the corpus does not know."""
    def get(url):
        if url.endswith("/DeckList.json"):
            return {"data": [{"fileName": f"deck-{i}", "type": "Commander Deck",
                              "releaseDate": "2026-01-01"} for i in range(n_index)]
                    + [{"fileName": "not-a-precon", "type": "Starter Deck"}]}
        slug = url.rsplit("/", 1)[1].removesuffix(".json")
        if slug in fail:
            raise urllib.error.URLError("simulated outage")
        ids = ["not-in-corpus"] if slug in unknown else CARDS[1:4]
        card = lambda o, n=1: {"count": n, "identifiers": {"scryfallOracleId": o}}
        return {"data": {"name": slug, "code": "TST",
                         "commander": [card(ids[0])],
                         "mainBoard": [card(o) for o in ids] + [card(ids[0], 2)],
                         "sideBoard": []}}
    return get


def _open(path):
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def _precons(path) -> list[str]:
    return sorted(r[0] for r in _open(path).execute(
        "SELECT source_ref FROM deck WHERE source='mtgjson_precon'"))


def _log(path):
    return _open(path).execute(
        "SELECT status, bulk_type, row_count FROM ingest_log"
        " WHERE source='precons' ORDER BY id DESC").fetchone()


@pytest.fixture
def via_cli(tmp_path, monkeypatch):
    """Run `decksmith ingest precons` exactly as the cron line does, against
    the scratch corpus with the fake fetcher."""
    monkeypatch.setattr(mtgjson, "DELAY", 0)

    def run(path, get, *flags):
        monkeypatch.setattr(mtgjson, "_get", get)
        monkeypatch.setattr(db, "connect_corpus", lambda: db._tune(sqlite3.connect(path)))
        return cli._ingest(["precons", *flags])
    return run


def test_a_dead_network_deletes_nothing(tmp_path, via_cli):
    """THE regression: the index fetch fails outright on the 1st of the month.
    The old CLI path had already deleted and committed by then."""
    path = _corpus(tmp_path, 40)

    def down(url):
        raise urllib.error.URLError("simulated outage")
    with pytest.raises(urllib.error.URLError):
        via_cli(path, down)
    assert len(_precons(path)) == 40
    status, reason, _ = _log(path)
    assert status == "failed"
    assert "URLError" in reason and reason.startswith("mtgjson_precon")


def test_a_run_that_fetches_no_deck_is_not_logged_ok(tmp_path, via_cli):
    """The index answers but every deck fails. This used to return `decks: 0`
    and log `ok` over an empty population."""
    path = _corpus(tmp_path, 40)
    fail = {f"deck-{i}" for i in range(42)}
    assert via_cli(path, _fetcher(42, fail=fail)) == 1
    assert len(_precons(path)) == 40
    status, reason, _ = _log(path)
    assert status == "failed"
    assert "fetched 0 usable precons of 42" in reason
    assert "Nothing was deleted" in reason


def test_a_thin_fetch_is_refused(tmp_path, via_cli):
    """35 of 40 is below 90% of what is there (36): refused, nothing replaced."""
    path = _corpus(tmp_path, 40)
    fail = {f"deck-{i}" for i in range(35, 42)}
    assert via_cli(path, _fetcher(42, fail=fail)) == 1
    assert _precons(path)[0].startswith("old-")


def test_force_replaces_anyway(tmp_path, via_cli):
    path = _corpus(tmp_path, 40)
    fail = {f"deck-{i}" for i in range(10, 42)}
    assert via_cli(path, _fetcher(42, fail=fail), "--force") == 0
    assert _precons(path) == sorted(f"deck-{i}" for i in range(10))
    assert _log(path)[0] == "ok"


def test_a_full_fetch_replaces_the_population_and_nothing_else(tmp_path, via_cli):
    path = _corpus(tmp_path, 40)
    assert via_cli(path, _fetcher(42)) == 0
    conn = _open(path)
    assert _precons(path) == sorted(f"deck-{i}" for i in range(42))
    # Old precons' cards went with them (ON DELETE CASCADE), and no user deck
    # in the corpus was touched.
    assert conn.execute("SELECT COUNT(*) FROM deck_card dc LEFT JOIN deck d"
                        " ON d.id = dc.deck_id WHERE d.id IS NULL").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM deck WHERE source='archidekt'").fetchone()[0] == 1
    # Duplicate lines merge: the commander card appears once more in main.
    zones = dict(conn.execute(
        """SELECT dc.zone, SUM(dc.quantity) FROM deck_card dc JOIN deck d ON d.id = dc.deck_id
           WHERE d.source_ref = 'deck-0' GROUP BY dc.zone"""))
    assert zones == {"commander": 1, "main": 5}
    assert _log(path)[:1] == ("ok",) and _log(path)[2] == 42


def test_a_crash_mid_write_rolls_back_to_the_old_population(tmp_path):
    """DELETE and every INSERT are ONE transaction. The old loop committed every
    20 decks, so a crash at deck 30 left 20 or so decks as the population."""
    path = _corpus(tmp_path, 40)
    conn = _open(path)
    conn.execute("""CREATE TRIGGER boom BEFORE INSERT ON deck
                    WHEN NEW.source_ref = 'deck-30'
                    BEGIN SELECT RAISE(ABORT, 'simulated crash'); END""")
    conn.commit()
    with pytest.raises(sqlite3.IntegrityError):
        mtgjson.ingest_precons(conn, get=_fetcher(42), delay=0)
    assert len(_precons(path)) == 40


def test_an_empty_corpus_needs_thirty(tmp_path):
    path = _corpus(tmp_path, 0)
    conn = _open(path)
    fail = {f"deck-{i}" for i in range(29, 40)}
    with pytest.raises(mtgjson.Refused):
        mtgjson.ingest_precons(conn, get=_fetcher(40, fail=fail), delay=0)
    assert _precons(path) == []
    fail.discard("deck-29")
    assert mtgjson.ingest_precons(conn, get=_fetcher(40, fail=fail), delay=0)["decks"] == 30


def test_a_deck_matching_no_corpus_card_is_not_inserted(tmp_path):
    """An empty precon is not a precon: it drags every median toward zero."""
    path = _corpus(tmp_path, 0)
    conn = _open(path)
    r = mtgjson.ingest_precons(conn, get=_fetcher(40, unknown={"deck-3"}), delay=0)
    assert r["decks"] == 39 and r["failed"] == 1
    assert "deck-3" not in _precons(path)


def test_the_duplicate_script_is_gone():
    """`scripts/ingest_precons.py` carried its own copy of the delete-first
    path; a second entry point is a second place for the guard to be missing."""
    assert not (ROOT / "scripts" / "ingest_precons.py").exists()

"""Cards Scryfall stopped carrying are retired, not left frozen (sql/015).

On 2026-09-22 Arena reverted every rebalanced card to its original and
Scryfall deleted its `A-` entries. `ingest oracle` only ever added and
updated, so this corpus kept 216 of them Historic-legal beside their
originals -- which that morning's ingest had flipped to legal -- giving 198
cards two legal versions in one format. Scryfall itself never once had both
(0 of 203 pairs on the 2026-09-04 backup), so the engine never had to choose;
the contradiction was entirely this corpus's.
"""
import pytest

from decksmith import corpus, db, edit, names, scryfall

assert "decksmith-test-" in str(db.CORPUS_PATH), (
    f"refusing to run against {db.CORPUS_PATH} -- conftest did not isolate the DB")

FAKE = "00000000-0000-0000-0000-retiretest01"


@pytest.fixture
def conn():
    c = db.connect_corpus()
    db.apply_migrations(c)          # the copy may predate sql/015
    yield c
    c.execute("DELETE FROM legality WHERE oracle_id=?", (FAKE,))
    c.execute("DELETE FROM card WHERE oracle_id=?", (FAKE,))
    c.commit()
    c.close()


def _latest(c) -> str:
    return c.execute("SELECT MAX(ingested_at) FROM card").fetchone()[0]


def _fake(c, ingested_at: str) -> None:
    c.execute("""INSERT INTO card (oracle_id, name, layout, type_line, ingested_at)
                 VALUES (?, 'Retirement Probe', 'normal', 'Instant', ?)""",
              (FAKE, ingested_at))
    c.execute("INSERT INTO legality (oracle_id, format, status) VALUES (?, 'historic', 'legal')",
              (FAKE,))
    c.commit()


def test_a_card_the_latest_run_did_not_see_is_retired_and_loses_its_legality(conn):
    _fake(conn, "2000-01-01T00:00:00+00:00")
    live = conn.execute("SELECT COUNT(*) FROM card WHERE retired_at IS NULL").fetchone()[0]
    gone = scryfall.retire(conn, _latest(conn), live)
    assert "Retirement Probe" in gone
    row = conn.execute("SELECT retired_at FROM card WHERE oracle_id=?", (FAKE,)).fetchone()
    assert row[0] is not None, "the row is kept, marked"
    assert not conn.execute("SELECT 1 FROM legality WHERE oracle_id=?", (FAKE,)).fetchone()


def test_a_dump_too_small_to_be_scryfall_retires_nothing(conn):
    """A fixture or a truncated download must not strip the corpus."""
    _fake(conn, "2000-01-01T00:00:00+00:00")
    assert scryfall.retire(conn, _latest(conn), 10) is None
    assert conn.execute("SELECT retired_at FROM card WHERE oracle_id=?",
                        (FAKE,)).fetchone()[0] is None


def test_a_card_that_comes_back_is_unretired_by_the_upsert(conn):
    _fake(conn, "2000-01-01T00:00:00+00:00")
    conn.execute("UPDATE card SET retired_at='2026-10-08' WHERE oracle_id=?", (FAKE,))
    conn.execute(scryfall.CARD_UPSERT, scryfall._card_row(
        {"oracle_id": FAKE, "name": "Retirement Probe", "layout": "normal",
         "type_line": "Instant"}, _latest(conn)))
    assert conn.execute("SELECT retired_at FROM card WHERE oracle_id=?",
                        (FAKE,)).fetchone()[0] is None


def _oid(c, name):
    return c.execute("SELECT oracle_id FROM card WHERE name=?", (name,)).fetchone()[0]


def test_a_reverted_rebalance_resolves_to_the_card_arena_plays_now(conn):
    """Arena reverted Orcish Bowmasters' rebalance (the one with no enter
    trigger); a list that still says `A-Orcish Bowmasters` means the card."""
    for name in ("Orcish Bowmasters", "Cauldron Familiar"):
        assert names.resolve(conn, "A-" + name) == _oid(conn, name), name
        assert names.resolve(conn, name) == _oid(conn, name), name


def test_no_name_is_answered_by_two_legal_cards_in_one_format(conn):
    """The invariant. 198 Historic pairs broke it on 2026-10-08."""
    clash = corpus.name_collisions(conn)
    assert clash == [], clash[:5]


def test_the_add_box_does_not_offer_a_retired_card(conn):
    hits = [r["name"] for r in edit.search(conn, "Orcish Bowmasters")]
    assert "Orcish Bowmasters" in hits
    assert "A-Orcish Bowmasters" not in hits

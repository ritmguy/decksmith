"""Deck mutation, and the loop it exists for.

The point of writes is not that a row changes -- it is that changing a card
moves what the audit says. The last test here is the one that matters.
"""
import sys
import tempfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from decksmith import db, role_budget, edit as E  # noqa: E402

assert "decksmith-test-" in str(db.CORPUS_PATH), (
    f"refusing to run against {db.CORPUS_PATH} -- conftest did not isolate the DB")


def _deck():
    return db.connect().execute("SELECT id FROM deck ORDER BY id").fetchone()[0]


def _oid(name):
    return db.connect().execute(
        "SELECT oracle_id FROM card WHERE name=?", (name,)).fetchone()[0]


def _size(conn, did):
    return conn.execute(
        "SELECT COALESCE(SUM(quantity),0) FROM deck_card WHERE deck_id=?",
        (did,)).fetchone()[0] or 0


# ------------------------------------------------------------------- search

def test_search_prefers_a_prefix_match():
    """Typing 'sol' should surface Sol Ring, not the 200 cards with 'sol'
    buried mid-name."""
    hits = E.search(db.connect(), "sol r", 5)
    assert hits and hits[0]["name"] == "Sol Ring", [h["name"] for h in hits]


def test_search_ignores_a_stub_query():
    assert E.search(db.connect(), "s") == []
    assert E.search(db.connect(), "") == []


def test_search_marks_what_is_already_in_the_deck():
    conn, did = db.connect(), _deck()
    have = conn.execute(
        """SELECT c.name FROM deck_card dc JOIN card c USING(oracle_id)
           WHERE dc.deck_id=? LIMIT 1""", (did,)).fetchone()[0]
    hits = E.search(conn, have[:12], 40, deck_id=did)
    assert any(h["in_deck"] for h in hits), have


# ---------------------------------------------------------------- mutation

def test_add_then_remove_returns_the_deck_to_where_it_started():
    conn, did, oid = db.connect(), _deck(), _oid("Sol Ring")
    before = _size(conn, did)
    E.add_card(conn, did, oid)
    E.add_card(conn, did, oid)
    assert _size(conn, did) == before + 2
    E.remove_card(conn, did, oid, 1)
    assert _size(conn, did) == before + 1
    E.remove_card(conn, did, oid)
    assert _size(conn, did) == before


def test_a_depleted_entry_is_deleted_not_left_at_zero():
    """`coverage` counts ROWS while `deck_stats` sums quantity, so a 0-quantity
    row would keep inflating the annotated-coverage denominator."""
    conn, did, oid = db.connect(), _deck(), _oid("Sol Ring")
    E.add_card(conn, did, oid)
    E.remove_card(conn, did, oid, 1)
    assert conn.execute(
        "SELECT COUNT(*) FROM deck_card WHERE deck_id=? AND oracle_id=?",
        (did, oid)).fetchone()[0] == 0


def test_guards_refuse_the_three_impossible_writes():
    conn, did, oid = db.connect(), _deck(), _oid("Sol Ring")
    with pytest.raises(E.EditError, match="no deck"):
        E.add_card(conn, 999999, oid)
    with pytest.raises(E.EditError, match="no card"):
        E.add_card(conn, did, "not-an-oracle-id")
    with pytest.raises(E.EditError, match="not in this deck"):
        E.remove_card(conn, did, oid)
    with pytest.raises(E.EditError, match="unknown zone"):
        E.add_card(conn, did, oid, zone="nowhere")


def test_another_users_deck_is_not_reachable_for_writes():
    """Tenancy's whole promise, tested where breaking it would do damage."""
    tmp = Path(tempfile.mkdtemp(prefix="decksmith-edit-other-"))
    old, mine = db.USERS_DIR, _deck()
    try:
        db.USERS_DIR = tmp
        db.create_user("stranger")
        conn = db.connect("stranger")
        with pytest.raises(E.EditError, match="no deck"):
            E.add_card(conn, mine, _oid("Sol Ring"))
    finally:
        db.USERS_DIR = old


# -------------------------------------------------------------------- loop

def test_adding_a_ramp_card_moves_the_ramp_count():
    """The reason writes exist. If this passes and everything else fails, the
    feature still works; if this fails, nothing else matters."""
    conn, did, oid = db.connect(), _deck(), _oid("Sol Ring")
    ramp = lambda: [r["count"] for r in role_budget.evaluate(conn, did)["rows"]
                    if r["role"] == "ramp"][0]
    before = ramp()
    E.add_card(conn, did, oid)
    try:
        assert ramp() == before + 1, "the audit did not see the added card"
    finally:
        E.remove_card(conn, did, oid)
    assert ramp() == before


def test_cards_carries_the_roles_from_the_active_version():
    conn, did = db.connect(), _deck()
    rows = E.cards(conn, did)
    assert rows
    assert any(r["roles"] for r in rows), "no card carried a role"


# ------------------------------------------------------------------ artwork

def test_printings_prefers_the_copy_you_own():
    """A card has many printings and one oracle_id -- Enlightened Tutor has 14 --
    so something must choose. The collection knows which one is in the box."""
    conn = db.connect()
    oid = _oid("Enlightened Tutor")
    owned = conn.execute(
        """SELECT ci.scryfall_id FROM collection_item ci
           JOIN corpus.printing p ON p.scryfall_id = ci.scryfall_id
           WHERE p.oracle_id=?""", (oid,)).fetchone()
    got = E.printings(conn, [oid])[oid]
    if owned:
        assert got["scryfall_id"] == owned[0], "did not pick the owned printing"
        assert got["owned"] is True
    assert got["image_normal"].startswith("https://cards.scryfall.io/")


def test_every_card_in_a_deck_resolves_to_an_image():
    conn, did = db.connect(), _deck()
    rows = E.cards(conn, did)
    missing = [c["name"] for c in rows if not c["print"]]
    assert not missing, f"no printing with art for: {missing[:5]}"


def test_reprints_share_one_oracle_id():
    """The schema's first design decision. If this ever fails, deck_card rows
    would fragment across printings and every role join would undercount."""
    conn = db.connect()
    n = conn.execute(
        """SELECT COUNT(DISTINCT oracle_id) FROM corpus.printing
           WHERE oracle_id=(SELECT oracle_id FROM card WHERE name='Enlightened Tutor')"""
    ).fetchone()[0]
    prints = conn.execute(
        """SELECT COUNT(*) FROM corpus.printing
           WHERE oracle_id=(SELECT oracle_id FROM card WHERE name='Enlightened Tutor')"""
    ).fetchone()[0]
    assert n == 1 and prints > 1, f"{prints} printings across {n} oracle_ids"


# ------------------------------------------------------------- renaming

def test_rename_changes_the_name_and_reports_what_it_was():
    from decksmith import edit as E
    conn = db.connect()
    did = E.create_deck(conn, "before", "modern")
    try:
        got = E.rename_deck(conn, did, "after")
        assert got == {"deck_id": did, "name": "after", "was": "before",
                       "changed": True}
        assert conn.execute("SELECT name FROM deck WHERE id=?",
                            (did,)).fetchone()[0] == "after"
    finally:
        conn.execute("DELETE FROM deck WHERE id=?", (did,))
        conn.commit()


def test_rename_collapses_pasted_whitespace_rather_than_refusing_it():
    """The way a name acquires a newline is a paste, and failing a paste
    teaches the reader nothing."""
    from decksmith import edit as E
    conn = db.connect()
    did = E.create_deck(conn, "x", "modern")
    try:
        assert E.rename_deck(conn, did, "  Boros \n  Energy  ")["name"] == "Boros Energy"
    finally:
        conn.execute("DELETE FROM deck WHERE id=?", (did,))
        conn.commit()


def test_rename_refuses_an_empty_or_oversized_name():
    from decksmith import edit as E
    conn = db.connect()
    did = E.create_deck(conn, "x", "modern")
    try:
        for bad in ("", "   ", "\n\t", "n" * (E.MAX_DECK_NAME + 1)):
            with pytest.raises(E.EditError):
                E.rename_deck(conn, did, bad)
        assert conn.execute("SELECT name FROM deck WHERE id=?",
                            (did,)).fetchone()[0] == "x"
    finally:
        conn.execute("DELETE FROM deck WHERE id=?", (did,))
        conn.commit()


def test_renaming_a_deck_that_is_not_yours_is_refused_not_ignored():
    """An UPDATE with a bad id matches no rows and reports success. Every
    other mutation goes through the same `_deck` guard; this one must too."""
    from decksmith import edit as E
    with pytest.raises(E.EditError):
        E.rename_deck(db.connect(), 10**9, "whatever")


def test_rename_does_not_disturb_the_deck():
    from decksmith import edit as E
    conn = db.connect()
    did = E.create_deck(conn, "x", "modern")
    try:
        before = conn.execute("SELECT format, source, created_at FROM deck "
                              "WHERE id=?", (did,)).fetchone()
        E.rename_deck(conn, did, "y")
        after = conn.execute("SELECT format, source, created_at FROM deck "
                             "WHERE id=?", (did,)).fetchone()
        assert tuple(before) == tuple(after)
    finally:
        conn.execute("DELETE FROM deck WHERE id=?", (did,))
        conn.commit()


# ------------------------------------------------- updated_at, via triggers

def _stamp(conn, did):
    return conn.execute("SELECT updated_at FROM deck WHERE id=?", (did,)).fetchone()[0]


def _age(conn, did):
    """Force a distinguishable baseline. The trigger uses millisecond
    precision, and two edits in the same millisecond are indistinguishable --
    which made the first version of this test report a working trigger as
    broken."""
    conn.execute("UPDATE deck SET updated_at='2000-01-01T00:00:00Z' WHERE id=?", (did,))
    conn.commit()


def test_every_card_edit_bumps_updated_at_however_it_arrives():
    """Nine write paths across six modules touch a user's deck_card, and a
    tenth will appear. A trigger fires whichever one did the writing -- which
    is why this asserts a RAW SQL edit too, not just the edit.py helpers."""
    from decksmith import edit as E
    conn = db.connect()
    did = E.create_deck(conn, "touch probe", "modern")
    oid = conn.execute("SELECT oracle_id FROM card LIMIT 1").fetchone()[0]
    try:
        assert _stamp(conn, did), "a new deck must not start with a NULL stamp"
        for label, act in (
                ("add_card", lambda: E.add_card(conn, did, oid)),
                ("raw UPDATE deck_card", lambda: (conn.execute(
                    "UPDATE deck_card SET zone='commander' WHERE deck_id=?", (did,)),
                    conn.commit())),
                ("remove_card", lambda: E.remove_card(conn, did, oid, zone="commander")),
                ("rename_deck", lambda: E.rename_deck(conn, did, "touched"))):
            _age(conn, did)
            act()
            assert _stamp(conn, did) != "2000-01-01T00:00:00Z", label
    finally:
        conn.execute("DELETE FROM deck WHERE id=?", (did,))
        conn.commit()


def test_a_derived_write_does_not_count_as_an_edit():
    """`audit.persist` writes `detected_bracket` on every run. If that bumped
    the stamp, the nightly cron would make every deck look freshly worked on
    each morning and the Decks page would sort by when the audit last ran."""
    from decksmith import audit as A, edit as E
    conn = db.connect()
    did = E.create_deck(conn, "derived probe", "modern")
    try:
        _age(conn, did)
        A.persist(conn, did, A.audit(conn, did))
        assert _stamp(conn, did) == "2000-01-01T00:00:00Z"
    finally:
        conn.execute("DELETE FROM deck WHERE id=?", (did,))
        conn.commit()

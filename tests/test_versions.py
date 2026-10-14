"""Deck history as snapshots (plans/brew.md D25).

The promise is narrow and these hold it to it: a version is saved when a list
is REPLACED, at a checkpoint and by hand, never on a single-card edit; a
replace keeps the list it overwrote, so the deck is always the present and the
history is always the past; and a paste that changes nothing leaves no trace.
"""
import pytest

from decksmith import db, edit as E, measure as M, versions as V

assert "decksmith-test-" in str(db.CORPUS_PATH), (
    f"refusing to run against {db.CORPUS_PATH} -- conftest did not isolate the DB")

LIST = "4 Counterspell\n4 Consider\n4 Memory Deluge\n20 Island"


@pytest.fixture
def deck():
    conn = db.connect()
    did = E.import_text(conn, "version probe", "historic", LIST)["deck_id"]
    yield conn, did
    conn.execute("DELETE FROM deck WHERE id=?", (did,))
    conn.commit()


def _rows(conn, did):
    return [dict(r) for r in conn.execute(
        """SELECT oracle_id, zone, quantity FROM deck_card WHERE deck_id=?
           ORDER BY zone, oracle_id""", (did,))]


def test_save_snapshots_the_deck_as_it_stands(deck):
    conn, did = deck
    vid = V.save(conn, did, "manual", "  before   the meta shift ")
    assert V.cards(conn, vid) == _rows(conn, did)
    [row] = V.listing(conn, did)
    assert row == {"id": vid, "at": row["at"], "reason": "manual",
                   "label": "before the meta shift", "cards": 32}


def test_listing_is_newest_first_and_counts_the_deck_not_the_sideboard(deck):
    conn, did = deck
    first = V.save(conn, did, "checkpoint", "core")
    E.add_card(conn, did, conn.execute(
        "SELECT oracle_id FROM card WHERE name='Opt'").fetchone()[0], 2, zone="side")
    second = V.save(conn, did, "manual")
    assert [v["id"] for v in V.listing(conn, did)] == [second, first]
    # 32 in the deck either way: a sideboard card does not make the deck bigger.
    assert {v["cards"] for v in V.listing(conn, did)} == {32}


def test_a_replace_keeps_the_list_it_overwrote(deck):
    conn, did = deck
    before = _rows(conn, did)
    E.replace_from_text(conn, did, "4 Counterspell\n4 Opt\n22 Island")
    [v] = V.listing(conn, did)
    assert v["reason"] == "replace"
    assert V.cards(conn, v["id"]) == before, "the version is not the old list"
    assert _rows(conn, did) != before, "the deck is not the new list"


def test_a_replace_that_changes_nothing_saves_nothing(deck):
    """The deck's own export pasted back is a no-op (`test_edit` pins that),
    and a version identical to the deck is a row that says nothing."""
    conn, did = deck
    E.replace_from_text(conn, did, E.format_decklist(E.cards(conn, did)))
    assert V.listing(conn, did) == []


def test_replacing_an_empty_deck_saves_nothing():
    conn = db.connect()
    did = E.create_deck(conn, "empty version probe", "historic")
    try:
        E.replace_from_text(conn, did, LIST)
        assert V.listing(conn, did) == []
    finally:
        conn.execute("DELETE FROM deck WHERE id=?", (did,))
        conn.commit()


def test_single_card_edits_save_no_version(deck):
    """D25: not on every edit, or the versions that matter are buried."""
    conn, did = deck
    oid = lambda n: conn.execute("SELECT oracle_id FROM card WHERE name=?", (n,)).fetchone()[0]
    E.add_card(conn, did, oid("Opt"), 1)
    E.remove_card(conn, did, oid("Opt"), 1)
    E.swap_card(conn, did, oid("Consider"), oid("Opt"))
    assert V.listing(conn, did) == []


def test_a_refused_replace_saves_no_version(deck):
    """The snapshot rides in the replace's own transaction, so a paste that is
    refused leaves neither a change nor a version describing one."""
    conn, did = deck
    with pytest.raises(E.EditError):
        E.replace_from_text(conn, did, "4 Nonesuch Cardname")
    assert V.listing(conn, did) == []


def test_unknown_ids_and_reasons_are_refused(deck):
    conn, did = deck
    with pytest.raises(ValueError):
        V.save(conn, did, "autosave")
    with pytest.raises(M.NotFound):
        V.save(conn, 987654, "manual")
    with pytest.raises(M.NotFound):
        V.listing(conn, 987654)
    with pytest.raises(ValueError):
        V.cards(conn, 987654)


def test_versions_go_with_their_deck():
    conn = db.connect()
    did = E.import_text(conn, "cascade probe", "historic", LIST)["deck_id"]
    vid = V.save(conn, did, "manual")
    E.delete_deck(conn, did)
    with pytest.raises(M.NotFound):
        V.cards(conn, vid)


def test_replace_from_cards_writes_only_its_zones_and_keeps_the_old_list(deck):
    """Brew's Apply (brew-apply D38, D40): a list of ids written into some
    zones, the rest left alone, with the overwritten list kept as a labelled
    `replace` -- and nothing at all when nothing would change."""
    conn, did = deck
    opt = conn.execute("SELECT oracle_id FROM card WHERE name='Opt'").fetchone()[0]
    E.add_card(conn, did, opt, 2, zone="side")
    before = _rows(conn, did)
    main = [r for r in before if r["zone"] == "main"]
    assert E.replace_from_cards(conn, did, main, ("main",)) is False
    assert V.listing(conn, did) == []
    new = [dict(r, quantity=r["quantity"] - 1) for r in main] + \
          [{"oracle_id": opt, "zone": "side", "quantity": 4}]       # side: not written
    assert E.replace_from_cards(conn, did, new, ("main",), "before applying X") is True
    [v] = V.listing(conn, did)
    assert (v["reason"], v["label"]) == ("replace", "before applying X")
    assert V.cards(conn, v["id"]) == before
    after = _rows(conn, did)
    assert [r for r in after if r["zone"] == "side"] == \
        [{"oracle_id": opt, "zone": "side", "quantity": 2}]
    assert sum(r["quantity"] for r in after if r["zone"] == "main") == 32 - len(main)


def test_applied_is_a_reason(deck):
    conn, did = deck
    vid = V.save(conn, did, "applied", "applied to somewhere")
    assert V.listing(conn, did)[0]["reason"] == "applied" and V.get(conn, vid)["deck_id"] == did

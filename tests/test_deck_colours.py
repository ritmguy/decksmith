"""The colours a deck SHOWS (brew-polish item 3).

Brew 216, a Dimir deck, showed U B G pips: the pips were colour identity, and
Scryfall gives Tamiyo, Inquisitive Student `["G","U"]` because her flipped
side counts for Commander. A 60-card deck shows the colours it casts;
Commander keeps colour identity, which is its rule.
"""
from decksmith import audit, cards, combos, db, edit as E

assert "decksmith-test-" in str(db.CORPUS_PATH), (
    f"refusing to run against {db.CORPUS_PATH} -- conftest did not isolate the DB")

TAMIYO = "Tamiyo, Inquisitive Student // Tamiyo, Seasoned Scholar"


def _oid(conn, name):
    # The playable card, not the art-series row that shares its name.
    return conn.execute("SELECT oracle_id FROM card WHERE name=? AND layout <> 'art_series'",
                        (name,)).fetchone()[0]


def _deck(conn, fmt, names, zone="main"):
    did = E.create_deck(conn, f"colours {fmt} {len(names)}", fmt)
    conn.executemany("INSERT INTO deck_card (deck_id, oracle_id, zone, quantity) VALUES (?,?,?,1)",
                     [(did, _oid(conn, n), zone) for n in names])
    conn.commit()
    return did


def test_a_60_card_deck_shows_what_it_casts_not_its_identity():
    conn = db.connect()
    did = _deck(conn, "historic", [TAMIYO, "Sheoldred, the Apocalypse",
                                   "Clearwater Pathway // Murkwater Pathway",
                                   "Sink into Stupor // Soporific Springs"])
    try:
        assert combos.deck_identity(conn, did) == {"G", "U", "B"}, "the old pips"
        assert cards.cast_colours(conn, did) == {"U", "B"}
        assert audit.deck_colours(conn, did, "historic") == ["U", "B"]
    finally:
        conn.execute("DELETE FROM deck WHERE id=?", (did,)); conn.commit()


def test_lands_and_colourless_cards_add_no_colour():
    conn = db.connect()
    did = _deck(conn, "modern", ["Watery Grave", "Island", "Ornithopter"])
    try:
        assert cards.cast_colours(conn, did) == set()
    finally:
        conn.execute("DELETE FROM deck WHERE id=?", (did,)); conn.commit()


def test_commander_keeps_colour_identity():
    conn = db.connect()
    did = _deck(conn, "commander", [TAMIYO])
    try:
        assert audit.deck_colours(conn, did, "commander") == ["U", "G"]
    finally:
        conn.execute("DELETE FROM deck WHERE id=?", (did,)); conn.commit()


def test_the_sideboard_is_not_the_decks_colours():
    conn = db.connect()
    did = _deck(conn, "modern", ["Lightning Bolt"], zone="side")
    try:
        assert cards.cast_colours(conn, did) == set()
    finally:
        conn.execute("DELETE FROM deck WHERE id=?", (did,)); conn.commit()

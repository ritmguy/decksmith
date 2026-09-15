"""Deck mutation, and the loop it exists for.

The point of writes is not that a row changes -- it is that changing a card
moves what the audit says. The last test here is the one that matters.
"""
import tempfile
from pathlib import Path

import pytest

from decksmith import db, role_budget, edit as E  # noqa: E402
from decksmith.metagame import _NOT_PLAYABLE, _NP_Q  # noqa: E402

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



# ------------------------------------------------- the _NOT_PLAYABLE family

def test_search_never_offers_something_that_cannot_be_played():
    """The add box is a WRITE affordance, so an unplayable row here is not a
    miscount -- it is a button that corrupts a deck.

    Measured 2026-09-12, before the fix: `search("sol ring")` returned two
    rows, the second `Sol Ring // Sol Ring`, layout `art_series`, type_line
    `Card // Card` -- no mana cost, no legality, no price. Same shape for
    "lightning bolt" and "forest". 2,243 art cards duplicate a real name.
    """
    conn = db.connect()
    for term in ("sol ring", "lightning bolt", "forest"):
        for hit in E.search(conn, term, 40):
            layout = conn.execute(
                "SELECT layout FROM card WHERE oracle_id=?",
                (hit["oracle_id"],)).fetchone()[0]
            assert layout not in _NOT_PLAYABLE, (term, hit["name"], layout)
            assert "Card // Card" not in (hit["type_line"] or ""), hit["name"]


def test_the_write_itself_refuses_an_unplayable_oracle_id():
    """`search` and `resolve_entries` filter NAMES; this takes an id off the
    wire. A token's id is a real id, and `reresolve()` -- which heals exactly
    this for `meta_deck_card` -- has no `deck_card` counterpart, so a row that
    lands here is permanent. Refuse at the write."""
    conn, did = db.connect(), _deck()
    bad = conn.execute(
        f"SELECT oracle_id, name FROM card WHERE layout IN ({_NP_Q}) LIMIT 1",
        _NOT_PLAYABLE).fetchone()
    assert bad, "corpus has no non-playable rows -- this test proves nothing"
    before = _size(conn, did)
    with pytest.raises(E.EditError):
        E.add_card(conn, did, bad[0])
    assert _size(conn, did) == before, "a refused write still changed the deck"


def test_no_deck_in_this_corpus_holds_an_unplayable_entity():
    """The standing guard for the family `/CLAUDE.md` says to expect again.

    It has arrived three times: tokens (2,881 maindeck slots over 761 decks),
    `front_card` (65 slots over 22 decks, 2026-09-06), and `art_series` +
    `planar` + `scheme` + `vanguard` (2026-09-12, caught in the editor rather
    than the corpus). This fails on the fourth.
    """
    conn = db.connect()
    rows = conn.execute(
        f"""SELECT d.name, c.name, c.layout FROM deck_card dc
            JOIN deck d ON d.id = dc.deck_id
            JOIN card c ON c.oracle_id = dc.oracle_id
            WHERE c.layout IN ({_NP_Q})""", _NOT_PLAYABLE).fetchall()
    assert not rows, [tuple(r) for r in rows]


def test_a_damaged_row_can_be_repointed_at_the_real_card():
    """The repair path, proved on a row built to look like the one found live.

    `deck_card` has no raw `card_name`, so the ONLY handle on a damaged row is
    the non-playable card's own name -- which for this family is always the
    real card's name. If that stops being true the repair stops working, and
    this is where it would show.
    """
    conn, did = db.connect(), _deck()
    art = conn.execute(
        """SELECT oracle_id, name FROM card
           WHERE layout='art_series' AND name LIKE '% // %'
             AND substr(name,1,instr(name,' // ')-1) IN (
               SELECT substr(name,1,instr(name,' // ')-1) FROM card
               WHERE layout <> 'art_series' AND name LIKE '% // %')
           LIMIT 1""").fetchone()
    assert art, "corpus has no art card duplicating a real split name"

    # Snapshot and restore, rather than deleting what the repair created. The
    # repair turns the planted art card into a REAL one, so the deck ends a
    # card HEAVIER than it started -- and that shifts the empty-slot count
    # every undersized-deck test in this suite measures. It is how this test
    # first announced itself: two unrelated failures in `test_manafix` and
    # `test_upgrade`, both `assert 4 == 5`, with nothing pointing here.
    before = conn.execute(
        "SELECT oracle_id, zone, quantity FROM deck_card WHERE deck_id=?",
        (did,)).fetchall()
    conn.execute(
        """INSERT INTO deck_card (deck_id, oracle_id, zone, quantity)
           VALUES (?,?, 'main', 1)
           ON CONFLICT(deck_id, oracle_id, zone) DO NOTHING""", (did, art[0]))
    conn.commit()
    try:
        healed = E.reresolve_deck_cards(conn)
        mine = [h for h in healed if h["from"] == art[1]]
        assert mine, healed
        assert not conn.execute(
            "SELECT 1 FROM deck_card WHERE deck_id=? AND oracle_id=?",
            (did, art[0])).fetchone(), "the damaged row survived the repair"
        assert mine[0]["to"].split(" // ")[0] == art[1].split(" // ")[0], mine
    finally:
        conn.execute("DELETE FROM deck_card WHERE deck_id=?", (did,))
        conn.executemany(
            """INSERT INTO deck_card (deck_id, oracle_id, zone, quantity)
               VALUES (?,?,?,?)""",
            [(did, *tuple(r)) for r in before])
        conn.commit()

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


# --------------------------------------------------------------------- swap

def _qty(conn, did, oid, zone="main"):
    r = conn.execute(
        "SELECT quantity FROM deck_card WHERE deck_id=? AND oracle_id=? AND zone=?",
        (did, oid, zone)).fetchone()
    return r[0] if r else 0


def test_a_swap_keeps_the_deck_the_same_size_throughout():
    """The reason `swap_card` exists rather than the caller doing two writes.

    Done as remove-then-add through the web layer, `_mutate` persists an audit
    between them, so a 100-card Commander deck is measured at 99 and every band
    that depends on size is reported against a deck that never existed.
    """
    conn, did = db.connect(), _deck()
    out = conn.execute(
        """SELECT dc.oracle_id FROM deck_card dc JOIN card c USING(oracle_id)
           WHERE dc.deck_id=? AND dc.zone='main' AND dc.quantity=1
           LIMIT 1""", (did,)).fetchone()[0]
    into = conn.execute(
        """SELECT oracle_id FROM card WHERE layout='normal' AND oracle_id NOT IN
             (SELECT oracle_id FROM deck_card WHERE deck_id=?) LIMIT 1""",
        (did,)).fetchone()[0]
    before = _size(conn, did)
    try:
        E.swap_card(conn, did, out, into)
        assert _size(conn, did) == before, "a swap changed the deck's size"
        assert _qty(conn, did, out) == 0
        assert _qty(conn, did, into) == 1
    finally:
        E.swap_card(conn, did, into, out)
    assert _qty(conn, did, out) == 1 and _size(conn, did) == before


def test_a_swap_stays_in_its_zone_which_is_how_a_commander_changes():
    """The add path defaults to `main`, so before this the command zone could
    be emptied and never refilled: no affordance in the app could put a
    commander back."""
    conn = db.connect()
    row = conn.execute(
        """SELECT deck_id, oracle_id FROM deck_card
           WHERE zone='commander' LIMIT 1""").fetchone()
    if not row:
        pytest.skip("no commander deck in this corpus")
    did, out = row
    into = conn.execute(
        """SELECT oracle_id FROM card
           WHERE type_line LIKE 'Legendary Creature%' AND layout='normal'
             AND oracle_id NOT IN (SELECT oracle_id FROM deck_card WHERE deck_id=?)
           LIMIT 1""", (did,)).fetchone()[0]
    try:
        E.swap_card(conn, did, out, into, zone="commander")
        assert _qty(conn, did, into, "commander") == 1
        assert _qty(conn, did, out, "commander") == 0
        assert _qty(conn, did, into, "main") == 0, "the new commander fell into main"
    finally:
        E.swap_card(conn, did, into, out, zone="commander")


def test_a_swap_validates_both_cards_before_it_cuts_anything():
    """Discovering the incoming card is unknown AFTER the cut would leave the
    deck a card short with nothing to put back."""
    conn, did = db.connect(), _deck()
    out = conn.execute(
        "SELECT oracle_id FROM deck_card WHERE deck_id=? AND zone='main' LIMIT 1",
        (did,)).fetchone()[0]
    before = _size(conn, did)
    for bad in ("not-an-oracle-id",
                conn.execute(
                    f"SELECT oracle_id FROM card WHERE layout IN ({_NP_Q}) LIMIT 1",
                    _NOT_PLAYABLE).fetchone()[0]):
        with pytest.raises(E.EditError):
            E.swap_card(conn, did, out, bad)
        assert _size(conn, did) == before, f"the cut happened anyway ({bad})"


def test_a_swap_refuses_to_take_more_copies_than_are_there():
    conn, did = db.connect(), _deck()
    out, have = conn.execute(
        """SELECT oracle_id, quantity FROM deck_card
           WHERE deck_id=? AND zone='main' LIMIT 1""", (did,)).fetchone()
    into = conn.execute(
        """SELECT oracle_id FROM card WHERE layout='normal' AND oracle_id NOT IN
             (SELECT oracle_id FROM deck_card WHERE deck_id=?) LIMIT 1""",
        (did,)).fetchone()[0]
    before = _size(conn, did)
    with pytest.raises(E.EditError):
        E.swap_card(conn, did, out, into, quantity=have + 1)
    assert _size(conn, did) == before


def test_quantity_moves_more_than_one_copy_at_a_time():
    """The engine always took a quantity; the API never passed one, so cutting
    a 4-of was eight clicks and four full re-audits."""
    conn, did = db.connect(), _deck()
    oid = conn.execute(
        """SELECT oracle_id FROM card WHERE layout='normal' AND oracle_id NOT IN
             (SELECT oracle_id FROM deck_card WHERE deck_id=?) LIMIT 1""",
        (did,)).fetchone()[0]
    before = _size(conn, did)
    try:
        E.add_card(conn, did, oid, quantity=4)
        assert _qty(conn, did, oid) == 4
        assert _size(conn, did) == before + 4
        E.remove_card(conn, did, oid, 3)
        assert _qty(conn, did, oid) == 1
    finally:
        E.remove_card(conn, did, oid, None)
    assert _size(conn, did) == before


# ------------------------------------------------------- paste-to-update

def _restore(conn, did, rows):
    conn.execute("DELETE FROM deck_card WHERE deck_id=?", (did,))
    conn.executemany(
        "INSERT INTO deck_card (deck_id, oracle_id, zone, quantity) VALUES (?,?,?,?)",
        [(did, *tuple(r)) for r in rows])
    conn.commit()


def _rows(conn, did):
    return conn.execute(
        """SELECT oracle_id, zone, quantity FROM deck_card
           WHERE deck_id=? ORDER BY zone, oracle_id""", (did,)).fetchall()


def test_pasting_a_decks_own_export_changes_nothing():
    """The round trip that has to hold before any of the rest is trustworthy:
    `format_decklist` is `parse_decklist`'s inverse, so a deck's own export
    pasted back onto it is a no-op. If this ever reports a change, the dialect
    has drifted and every diff shown to a player is suspect."""
    conn, did = db.connect(), _deck()
    d = E.diff_text(conn, did, E.format_decklist(E.cards(conn, did)))
    assert d["changes"] == 0, (d["add"], d["cut"], d["change"])
    assert d["unresolved"] == []
    assert d["cards"] == d["was_cards"]


def test_a_diff_names_the_add_the_cut_and_the_quantity_change():
    conn, did = db.connect(), _deck()
    lines = E.format_decklist(E.cards(conn, did)).splitlines()
    body = [ln for ln in lines if ln[:1].isdigit()]
    assert len(body) >= 2, lines
    # cut the first entry outright, and bump the second
    q, name = body[1].split(" ", 1)
    edited = "\n".join(
        [ln for ln in lines if ln != body[0]]).replace(
        body[1], f"{int(q) + 2} {name}")
    d = E.diff_text(conn, did, edited)
    assert [r["name"] for r in d["cut"]] == [body[0].split(" ", 1)[1]], d["cut"]
    assert any(r["now"] == int(q) + 2 for r in d["change"]), d["change"]
    assert _rows(conn, did), "a preview must not have written anything"


def test_a_diff_reports_the_lines_it_could_not_resolve():
    """Reported, not failed -- and here it matters more than on import: an
    unresolved line on a REPLACE would otherwise read as a cut nobody asked
    for."""
    conn, did = db.connect(), _deck()
    d = E.diff_text(
        conn, did, E.format_decklist(E.cards(conn, did)) + "\n1 Nonesuch Cardname")
    assert d["unresolved"] == ["Nonesuch Cardname"], d["unresolved"]


def test_replace_makes_the_deck_be_the_list():
    conn, did = db.connect(), _deck()
    before = _rows(conn, did)
    keep = [ln for ln in E.format_decklist(E.cards(conn, did)).splitlines()
            if ln[:1].isdigit()][:3]
    try:
        out = E.replace_from_text(conn, did, "\n".join(keep))
        assert _size(conn, did) == sum(int(ln.split(" ", 1)[0]) for ln in keep)
        assert len(_rows(conn, did)) == len(keep)
        assert out["changes"] > 0
    finally:
        _restore(conn, did, before)
    assert _rows(conn, did) == before


def test_replace_refuses_a_list_where_nothing_resolved():
    """The guard that stops paste-to-update being a delete button. A list of
    100 misspelled lines parses fine and resolves to nothing; without this it
    would empty the deck and insert none."""
    conn, did = db.connect(), _deck()
    before = _rows(conn, did)
    with pytest.raises(E.EditError):
        E.replace_from_text(conn, did, "4 Nonesuch Cardname\n3 Also Not Real")
    assert _rows(conn, did) == before, "a refused paste still changed the deck"


def test_replace_keeps_the_zones_the_list_declares():
    """A sideboard pasted as a sideboard stays one -- the same zone fidelity
    the row-level swap has, on the bulk path."""
    conn = db.connect()
    did = E.create_deck(conn, "paste zone probe", "modern")
    try:
        names = [n for (n,) in conn.execute(
            """SELECT name FROM card WHERE layout='normal'
                 AND name NOT LIKE '% // %' LIMIT 2""")]
        E.replace_from_text(
            conn, did, f"Deck\n4 {names[0]}\n\nSideboard\n2 {names[1]}")
        zones = dict(conn.execute(
            "SELECT zone, SUM(quantity) FROM deck_card WHERE deck_id=? GROUP BY zone",
            (did,)))
        assert zones == {"main": 4, "side": 2}, zones
    finally:
        conn.execute("DELETE FROM deck WHERE id=?", (did,))
        conn.execute("DELETE FROM deck_card WHERE deck_id=?", (did,))
        conn.commit()

"""`legality.problems` against the real corpus copy.

Every assertion names a real card, because the rules this module encodes are
read off the card (type line, oracle text, the `legality` row) and a synthetic
fixture would only test that the fixture agrees with itself.
"""
import sqlite3

import pytest

from decksmith import db, legality as L


def _oid(conn, name):
    return conn.execute(
        """SELECT oracle_id FROM card WHERE name = ?
           AND layout NOT IN ('token','double_faced_token','emblem','front_card')
           ORDER BY (SELECT COUNT(*) FROM legality l
                      WHERE l.oracle_id = card.oracle_id AND l.status = 'legal') DESC
           LIMIT 1""", (name,)).fetchone()[0]


def _e(conn, name, qty=1, zone="main"):
    return {"oracle_id": _oid(conn, name), "name": name,
            "quantity": qty, "zone": zone}


def _codes(ps):
    return {(p["name"], p["code"]) for p in ps}


def test_banned_and_not_legal_are_illegal_cards():
    conn = db.connect_shared()
    ps = L.problems(conn, "modern", [
        _e(conn, "Phlage, Titan of Fire's Fury"), _e(conn, "Sol Ring"),
        _e(conn, "Lightning Bolt", 4), _e(conn, "Mountain", 20)])
    assert _codes(ps) == {("Phlage, Titan of Fire's Fury", L.ILLEGAL_CARD),
                          ("Sol Ring", L.ILLEGAL_CARD)}
    phlage = next(p for p in ps if p["name"].startswith("Phlage"))
    assert phlage["detail"] == "banned in Modern"


def test_a_playset_spans_main_and_sideboard():
    """Four in the main and one in the side is five copies."""
    conn = db.connect_shared()
    ps = L.problems(conn, "modern", [_e(conn, "Lightning Bolt", 4),
                                     _e(conn, "Lightning Bolt", 1, "side")])
    assert _codes(ps) == {("Lightning Bolt", L.COPY_LIMIT)}
    assert ps[0]["detail"] == "5 copies — Modern allows 4"


def test_maybe_is_never_part_of_the_deck():
    conn = db.connect_shared()
    assert L.problems(conn, "modern", [
        _e(conn, "Lightning Bolt", 4),
        _e(conn, "Lightning Bolt", 4, "maybe"),
        _e(conn, "Phlage, Titan of Fire's Fury", 1, "maybe")]) == []


def test_commander_counts_the_commander_zone_and_ignores_side():
    conn = db.connect_shared()
    assert _codes(L.problems(conn, "commander", [
        _e(conn, "Sol Ring", 1, "commander"), _e(conn, "Sol Ring")])) == {
        ("Sol Ring", L.COPY_LIMIT)}
    # Commander has no sideboard, so a side zone is not counted.
    assert L.problems(conn, "commander", [
        _e(conn, "Sol Ring"), _e(conn, "Sol Ring", 1, "side")]) == []


def test_basic_lands_and_any_number_cards_are_exempt():
    """`verify_draft` used to flag `Relentless Rats x30` as over the limit."""
    conn = db.connect_shared()
    assert L.problems(conn, "commander", [
        _e(conn, "Relentless Rats", 30), _e(conn, "Mountain", 40)]) == []
    assert L.problems(conn, "modern", [
        _e(conn, "Relentless Rats", 30), _e(conn, "Mountain", 20)]) == []


def test_up_to_n_is_read_off_the_oracle_text():
    conn = db.connect_shared()
    assert L.problems(conn, "commander", [_e(conn, "Seven Dwarves", 7)]) == []
    ps = L.problems(conn, "commander", [_e(conn, "Seven Dwarves", 8)])
    assert ps[0]["detail"] == "8 copies — Commander allows 7"
    assert L.copy_limit("Creature — Wraith Knight",
                        "A deck can have up to nine cards named Nazgûl.", 1) == 9


def test_a_basic_creature_is_not_a_basic_land():
    """The corpus holds `Omnipresent Impostor`, type `Basic Creature`."""
    assert L.copy_limit("Basic Creature — Shapeshifter", "", 4) == 4
    assert L.copy_limit("Basic Snow Land — Island", "", 4) is None


def test_restricted_is_legal_at_one_copy():
    conn = db.connect_shared()
    assert L.problems(conn, "vintage", [_e(conn, "Mox Jet")]) == []
    ps = L.problems(conn, "vintage", [_e(conn, "Mox Jet", 2)])
    assert _codes(ps) == {("Mox Jet", L.COPY_LIMIT)}
    assert "restricted" in ps[0]["detail"]


def test_no_legality_rows_emits_nothing():
    """An empty legality table is a corpus gap, not sixty illegal cards."""
    conn = db.connect_shared()
    conn.execute("CREATE TEMP TABLE legality (oracle_id TEXT, format TEXT, status TEXT)")
    assert L.problems(conn, "modern", [
        _e(conn, "Sol Ring", 9), _e(conn, "Lightning Bolt", 9)]) == []


def test_every_live_deck_can_be_checked():
    """Runs over the copied user files: every stored deck produces a list
    (usually empty) without raising, whatever its format."""
    for user in db.users():
        conn = db.connect(user)
        for deck_id, fmt in conn.execute("SELECT id, format FROM deck").fetchall():
            assert isinstance(
                L.problems(conn, fmt, L.deck_entries(conn, deck_id)), list)


def _pending(conn):
    """One card whose every printing is still in the future, or None.

    Found by QUERY, never by name. Today's previewed card is next month's
    ordinary one, so `assert unreleased(Academic Ascent)` would start failing
    on 2026-10-02 -- and it would fail for the wrong reason, which is the one
    thing a regression test must not do.
    """
    return conn.execute(
        """SELECT c.oracle_id, c.name, MIN(p.released_at)
             FROM card c JOIN printing p ON p.oracle_id = c.oracle_id
            WHERE c.layout NOT IN ('token','double_faced_token','emblem','front_card')
              AND NOT EXISTS (SELECT 1 FROM printing q
                               WHERE q.oracle_id = c.oracle_id
                                 AND q.released_at <= date('now'))
            GROUP BY c.oracle_id ORDER BY c.name LIMIT 1""").fetchone()


def test_an_unreleased_card_is_not_an_illegal_one():
    """Scryfall says `not_legal` for a card that is merely unreleased.

    Measured 2026-09-21: 468 cards were wholly future-dated and all 468 read
    `not_legal` in commander, so before this the audit called 300 Reality
    Fracture cards illegal eleven days before they were legal everywhere.
    """
    conn = db.connect_shared()
    row = _pending(conn)
    if row is None:
        pytest.skip("no previewed cards in the corpus right now")
    oid, name, when = row
    assert L.unreleased(conn, [oid]) == {oid: when}
    ps = L.problems(conn, "commander", [
        {"oracle_id": oid, "name": name, "quantity": 1, "zone": "main"},
        _e(conn, "Sol Ring")])
    assert _codes(ps) == {(name, L.UNRELEASED_CARD)}
    assert ps[0]["detail"] == f"not released until {when}"


def test_unreleased_needs_a_future_date_not_a_missing_one():
    """The claim is only ever made on positive evidence.

    A card with no printing, or a printing with no date, must NOT read as
    unreleased: that would turn a gap in the corpus into a confident sentence
    about a release date, which is the failure this whole change is undoing.
    The real corpus cannot exercise it -- 0 printings have a NULL
    `released_at` and 0 cards lack a printing (2026-09-21) -- so the rule is
    pinned here instead.
    """
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE printing (oracle_id TEXT, released_at TEXT)")
    conn.executemany("INSERT INTO printing VALUES (?,?)", [
        ("future", "2099-01-01"),
        ("twice", "2099-05-05"), ("twice", "2098-02-02"),
        ("reprinted", "2099-01-01"), ("reprinted", "2001-01-01"),
        ("undated", None),
        ("out", "2001-01-01")])
    assert L.unreleased(conn, [
        "future", "twice", "reprinted", "undated", "out", "no-printing-row"]) == {
        "future": "2099-01-01",
        # The EARLIEST future date, because that is the day it is playable.
        "twice": "2098-02-02"}
    assert L.unreleased(conn, []) == {}


def test_audit_calls_an_unreleased_card_early_not_broken():
    """`warn` with the date, and never the ILLEGAL_CARD claim.

    The aggregate claim is why this is a separate code: one finding reading
    "12 cards aren't allowed in Modern" about twelve cards that are allowed
    next month is the same wrong answer in a shorter sentence.
    """
    from decksmith import audit as A, edit as E
    conn = db.connect()
    row = _pending(conn)
    if row is None:
        pytest.skip("no previewed cards in the corpus right now")
    _oid_, name, when = row
    text = "\n".join(["Deck", f"1 {name}", "4 Lightning Bolt", "20 Mountain"])
    did = E.import_text(conn, "Unreleased probe", "modern", text)["deck_id"]
    try:
        found = A.audit(conn, did)
        pending = [f for f in found if f["code"] == L.UNRELEASED_CARD]
        assert len(pending) == 1, [f["code"] for f in found]
        assert pending[0]["severity"] == "warn"
        assert when in pending[0]["claim"] or any(
            when in (c.get("detail") or "")
            for c in (pending[0]["evidence"] or {}).get("cards", []))
        illegal = [f for f in found if f["code"] == L.ILLEGAL_CARD]
        assert not any(name in (c.get("name") or "")
                       for f in illegal
                       for c in (f["evidence"] or {}).get("cards", [])), (
            f"{name} is unreleased, not illegal")
    finally:
        conn.execute("DELETE FROM deck WHERE id=?", (did,))
        conn.commit()

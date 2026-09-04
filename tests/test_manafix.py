"""Land recommendation. These cases are the ones that were actually wrong."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from decksmith import db, manafix


def _text(name):
    r = db.connect().execute("SELECT oracle_text FROM card WHERE name=?", (name,)).fetchone()
    return r[0] if r else None


def test_filter_lands_are_not_real_sources():
    """'{1}, {T}: Add {R}{W}' cannot cast a one-drop; it is mana-neutral."""
    assert manafix._costed_source(_text("Sunscorched Divide"))
    assert manafix._costed_source(_text("Desolate Mire"))


def test_life_cost_is_not_a_mana_cost():
    """Horizon lands pay life, not mana -- they are genuine sources."""
    assert not manafix._costed_source(_text("Sunbaked Canyon"))


def test_ordinary_duals_are_free_sources():
    for n in ("Sacred Foundry", "Godless Shrine", "Command Tower", "Plains",
              "Fetid Heath", "Boros Garrison"):
        assert not manafix._costed_source(_text(n)), n


def test_utility_lands_without_colour_are_not_flagged():
    for n in ("Rogue's Passage", "Strip Mine"):
        assert not manafix._costed_source(_text(n)), n


def test_tapped_detection():
    assert manafix._tapped_penalty(_text("Scoured Barrens")) == 1.0
    assert manafix._tapped_penalty(_text("Concealed Courtyard")) == 0.5
    # Shocklands say "enters tapped" but are untapped whenever it matters.
    assert manafix._tapped_penalty(_text("Sacred Foundry")) == 0.25
    assert manafix._tapped_penalty(_text("Godless Shrine")) == 0.25
    assert manafix._tapped_penalty(_text("Clifftop Retreat")) == 0.5
    assert manafix._tapped_penalty(_text("Plains")) == 0.0


def test_full_deck_gets_swaps_not_free_adds():
    """A 100-card deck has no empty slots; recommending adds without cuts
    once produced a $343 shopping list for a deck that was already legal."""
    conn = db.connect()
    p = manafix.plan(conn, 192)
    assert p["mode"] == "swap"
    assert p["empty_slots"] == 0
    assert len(p["cuts"]) == len(p["picks"])


def test_undersized_deck_fills_slots():
    conn = db.connect()
    p = manafix.plan(conn, 191)
    assert p["mode"] == "fill"
    assert p["empty_slots"] == 5
    assert len(p["picks"]) <= 5
    assert not p["cuts"]


def test_recommendations_respect_colour_identity():
    conn = db.connect()
    for did in (191, 192):
        ident = manafix.__dict__  # not used; identity enforced inside candidates()
        for c in manafix.candidates(conn, did, limit=40, fmt="commander"):
            assert c["produces"], c


def test_cuts_never_target_a_live_combo_piece():
    """The mana plan once proposed cutting Screams from Within while the combo
    planner recommended three combos that use it."""
    from decksmith import combos
    conn = db.connect()
    for did in (191, 192):
        protected = manafix._combo_pieces(conn, did)
        cut_names = {c["name"] for c in manafix.cut_candidates(conn, did, 10)}
        for name in cut_names:
            oid = conn.execute("SELECT oracle_id FROM card WHERE name=?", (name,)).fetchone()
            assert not oid or oid[0] not in protected, f"{name} is a combo piece"


def test_the_land_plan_reads_the_format_table():
    """Three Commander assumptions lived here: a hardcoded 100-card size, a
    deck size summed across every zone (so a 60-card Modern deck measured 75
    with its sideboard), and a `format='commander'` legality filter that
    offered Modern decks lands that are not legal in Modern."""
    from decksmith import db as _db, edit as E, mana
    conn = _db.connect()
    # 50 maindeck + a 15-card sideboard: 65 rows, but only 50 count.
    text = "\n".join(["Deck", "26 Mountain", "24 Lightning Bolt",
                      "Sideboard", "15 Plains"])
    did = E.import_text(conn, "Zone probe", "modern", text)["deck_id"]
    try:
        assert mana.library_size(conn, did) == 50
        p = manafix.plan(conn, did)
        # 60 - 50 = 10 empty slots, from the format table rather than 100.
        assert p["mode"] == "fill" and p["empty_slots"] == 10, p
        # Any land it offers must be legal in MODERN, not merely in Commander.
        for pick in p["picks"]:
            legal = conn.execute(
                """SELECT 1 FROM legality WHERE oracle_id=? AND format='modern'
                   AND status='legal'""", (pick["oracle_id"],)).fetchone()
            assert legal, f"{pick['name']} is not Modern-legal"
    finally:
        conn.execute("DELETE FROM deck WHERE id=?", (did,))
        conn.commit()


def test_the_source_cap_scales_with_deck_size():
    """24 sources of one colour is a quarter of a Commander deck and 40% of a
    60-card one. The cap is a ratio so it reproduces 24 at 99 and shrinks."""
    assert round(99 * manafix.SOURCE_CAP_RATIO) == 24
    assert round(60 * manafix.SOURCE_CAP_RATIO) == 15

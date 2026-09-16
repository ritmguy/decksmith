"""Combo completion. Cases here encode the rules, not just the code."""
from decksmith import combos, db


def test_two_card_infinite_is_barred_from_bracket_2_even_when_weak():
    """WotC's rule is about the effect, not the power tier. An 'Exhibition'
    tagged infinite still breaks a bracket-2 deck's social contract."""
    assert combos.bracket_floor("E", 2, 3, "Infinite creature ETB") == 3


def test_cheap_strong_infinite_is_bracket_4():
    assert combos.bracket_floor("R", 2, 3, "Infinite mana") == 4


def test_expensive_infinite_is_allowed_from_bracket_3():
    assert combos.bracket_floor("R", 2, 9, "Infinite mana") == 3


def test_non_infinite_combo_is_bracket_2_safe():
    assert combos.bracket_floor("C", 2, 4, "Draw two cards") == 2


def test_three_card_lines_are_not_the_two_card_rule():
    assert combos.bracket_floor("R", 3, 2, "Infinite mana") == 2


def test_infinite_detection():
    assert combos.is_infinite("Infinite creature ETB")
    assert combos.is_infinite("Near-infinite damage")
    assert combos.is_infinite("Each opponent sacrifices nearly infinite creatures")
    assert combos.is_infinite("Phase out any number of creatures any number of times")


def test_an_outcome_is_not_a_loop():
    """S3. "loses the game" names what happens, not that it repeats. Peer into
    the Abyss + Underworld Dreams kills once, and counting it as an infinite
    moved 282 two-card combos into the bracket-3/4 rule (audited 2026-09-15)."""
    assert not combos.is_infinite("Each opponent loses the game")
    assert not combos.is_infinite("Win the game at the beginning of your next upkeep")
    assert not combos.is_infinite("Destroy any number of creatures")
    assert not combos.is_infinite("Draw two cards; gain 3 life")
    assert not combos.is_infinite(None)


def test_ceiling_actually_narrows_results():
    conn = db.connect()
    wide = combos.plan(conn, 192, max_bracket=4, limit=8)
    tight = combos.plan(conn, 192, max_bracket=2, limit=8)
    assert len(tight["picks"]) < len(wide["picks"])
    assert tight["over_bracket"]


def test_recommendations_stay_in_colour_identity():
    conn = db.connect()
    for did in (191, 192):
        ident = combos.deck_identity(conn, did)
        for r in combos.one_away(conn, did, limit=25):
            card = conn.execute("SELECT color_identity FROM card WHERE oracle_id=?",
                                (r["add_oracle_id"],)).fetchone()
            import json as _j
            assert set(_j.loads(card[0])) <= ident, (r["add"], ident)


def test_full_deck_is_flagged_as_needing_a_cut():
    conn = db.connect()
    assert combos.plan(conn, 192)["needs_cut"] is True
    assert combos.plan(conn, 191)["needs_cut"] is False


def test_one_away_only_offers_combos_legal_in_the_decks_own_format():
    """`one_away` asked `combo_legality` for 'commander' whatever deck it was
    looking at, so a Modern deck was offered lines it cannot legally play --
    the identical bug `audit.combos_present` documents having already fixed on
    its own side. Measured 2026-09-04 on deck 194: 15 candidate combos under
    Commander legality, 10 under Modern, so a third of the suggestions were
    illegal.

    Deck 194 is the only non-Commander deck in the corpus, which is exactly why
    this survived; the seen-count assertion keeps the test from passing
    vacuously if it ever stops returning rows."""
    conn = db.connect()
    seen = 0
    for did in (194, 196):
        row = conn.execute("SELECT format FROM deck WHERE id=?", (did,)).fetchone()
        if not row:
            continue
        fmt = row[0]
        for r in combos.one_away(conn, did, limit=25):
            seen += 1
            legal = conn.execute(
                "SELECT 1 FROM combo_legality WHERE combo_id=? AND format=?",
                (r["combo_id"], fmt)).fetchone()
            assert legal, f"{fmt} deck {did} offered {r['add']!r} (combo {r['combo_id']})"
    assert seen, "no combos came back at all -- the assertion above proved nothing"

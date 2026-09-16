from decksmith import audit, db

BASE = {"gc": 0, "mass_land_denial": 0, "extra_turn": 0, "combo_2card_strong": 0}


def _detect(**over):
    return audit.detect_bracket(db.connect(), BASE | over)


def test_clean_list_reports_1_2_not_1():
    """Brackets 1 and 2 share hard constraints; claiming 1 would overclaim."""
    b, why = _detect()
    assert b == 1 and why, "a clean list must carry the 1-vs-2 caveat"


def test_one_game_changer_forces_bracket_3():
    assert _detect(gc=1)[0] == 3


def test_four_game_changers_exceeds_bracket_3():
    assert _detect(gc=4)[0] == 4


def test_mass_land_denial_forces_bracket_4():
    assert _detect(mass_land_denial=1)[0] == 4


def test_strong_two_card_combo_pushes_past_bracket_2():
    assert _detect(combo_2card_strong=1)[0] >= 3


def test_reasons_are_sentences_not_rule_keys():
    """E4: the page printed `game_changers=4 exceeds max 3`."""
    b, why = _detect(gc=4)
    assert b == 4 and why == ["4 Game Changers — bracket 3 allows 3"]
    b, why = _detect(mass_land_denial=1)
    assert why == ["Mass land destruction — not allowed below bracket 4"]
    assert not any("=" in w for w in _detect(gc=1)[1])


def test_bracket_3_reads_carry_a_reason():
    b, why = _detect(gc=1)
    assert b == 3 and why == ["1 Game Changer — bracket 2 allows none"]


def test_one_and_two_are_not_called_mechanically_identical():
    """S9: extra turns are forbidden at 1 and discouraged at 2."""
    b, why = _detect()
    assert "identical" not in why[0]
    assert _detect(extra_turn=1)[0] == 2


def test_detection_follows_the_combos_effect():
    """S3. Deck 193's Aggravated Assault + Neheb is tagged Spicy at mana value
    0 -- a cheap two-card infinite. The rule table read it as a strong two-card
    combo (bracket 3) while the upgrade ceiling called the same combo bracket 4.
    Detection now takes the higher of the two."""
    combo = {"tag": "S", "n": 2, "mv": 0, "pieces": "Aggravated Assault + Neheb",
             "produces": "Infinite combat phases"}
    b, why = audit.detect_bracket(db.connect(), BASE | {"combo_2card_strong": 1},
                                  [combo])
    assert b == 4
    assert why == ["Aggravated Assault + Neheb — a cheap two-card infinite combo, "
                   "not allowed below bracket 4"]
    # An Exhibition-tagged infinite breaks no tag rule and still is not 1-2.
    weak = combo | {"tag": "E"}
    assert audit.detect_bracket(db.connect(), BASE, [weak])[0] == 3
    # A three-card line is never the two-card rule.
    assert audit.detect_bracket(db.connect(), BASE, [combo | {"n": 3}])[0] == 1


def test_a_live_deck_detects_with_its_assembled_combos():
    """Every stored Commander deck: detection with its combos is never below
    the rule table alone."""
    from decksmith import formats
    conn = db.connect()
    for did, fmt in conn.execute("SELECT id, format FROM deck").fetchall():
        if not formats.get(fmt).has_commander:
            continue
        s = audit.deck_stats(conn, did, fmt=fmt)
        alone = audit.detect_bracket(conn, s)[0]
        both = audit.detect_bracket(conn, s, audit.combos_present(conn, did, fmt=fmt))[0]
        assert both >= alone

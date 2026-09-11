"""One answer to "is this a land", and the case where there are two questions.

`type_line LIKE '%Land%'` matched the whole string of a double-faced card, so
82 cards whose land is only on the BACK counted as lands at ~20 measuring
sites. These pin the distinction that fixed it.
"""
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from decksmith.cards import casts_as_spell, is_land, land_sql, nonland_sql

JOURNEY = "Legendary Enchantment — Aura // Legendary Land"   # transform
AGADEEM = "Sorcery // Land"                                   # modal_dfc


def test_back_face_land_you_can_never_play_is_not_a_land():
    """Journey to Eternity // Atzal is an Aura you cast for {1}{B}{G}. Atzal
    appears only after the enchanted creature dies, so it can never be a land
    drop. Deck 196 runs one and read LANDS 38 against a real 37."""
    assert not is_land(JOURNEY, "transform")


def test_modal_back_face_land_is_a_land():
    """Agadeem's Awakening may be PLAYED as a land, unlike a transform back."""
    assert is_land(AGADEEM, "modal_dfc")


def test_ordinary_cards_are_unchanged():
    assert is_land("Land — Island Swamp", "normal")
    assert is_land("Land Creature — Forest Dryad", "normal")      # Dryad Arbor
    assert not is_land("Instant", "normal")
    assert not is_land(None, "normal")


def test_curve_asks_a_different_question_than_the_mana_base():
    """`casts_as_spell` is NOT `not is_land`, and a modal_dfc is why: it holds
    a land slot AND is a sorcery you may cast. A curve that dropped all 50 of
    them would understate the spells of 240 corpus decks."""
    assert is_land(AGADEEM, "modal_dfc") and casts_as_spell(AGADEEM)
    # A transform back-face land is a spell and nothing else.
    assert not is_land(JOURNEY, "transform") and casts_as_spell(JOURNEY)
    # A real land is neither cast nor on a curve.
    assert not casts_as_spell("Land — Island")


def _rows():
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE card (name TEXT, type_line TEXT, layout TEXT)")
    c.executemany("INSERT INTO card VALUES (?,?,?)", [
        ("Journey", JOURNEY, "transform"), ("Agadeem", AGADEEM, "modal_dfc"),
        ("Island", "Basic Land — Island", "normal"), ("Bolt", "Instant", "normal"),
        ("Nameless", None, "normal"), ("Pathway", "Land // Land", "modal_dfc"),
    ])
    return c


def test_sql_and_python_forms_agree():
    """Two implementations of one rule is how they drift apart."""
    c = _rows()
    for name, tl, layout, sql_says in c.execute(
            f"SELECT name, type_line, layout, {land_sql('card')} FROM card"):
        assert bool(sql_says) == is_land(tl, layout), name


def test_land_and_nonland_partition_every_row():
    """`coherence.plan_density` divides by a nonland count and
    `role_budget.coverage` uses one as its denominator. A row counted in both
    -- or in neither, which a NULL type_line silently did -- breaks them."""
    c = _rows()
    n, lands, nonlands = c.execute(
        f"SELECT COUNT(*), SUM({land_sql('card')}), SUM({nonland_sql('card')}) FROM card").fetchone()
    assert lands + nonlands == n
    # The NULL row must land on the nonland side, not vanish from both.
    assert c.execute(
        f"SELECT {nonland_sql('card')} FROM card WHERE name='Nameless'").fetchone()[0] == 1


def test_no_module_still_tests_the_whole_type_line():
    """The bug was one LIKE copied ~20 times. annotate.py is exempt: the
    pipeline is off limits, and its only consequence is 82 cards not offered
    to the model."""
    root = Path(__file__).resolve().parent.parent / "decksmith"
    offenders = [p.name for p in root.glob("*.py")
                 if p.name not in ("annotate.py", "cards.py")
                 and "type_line LIKE '%Land%'" in p.read_text()]
    assert offenders == [], offenders

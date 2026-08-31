import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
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

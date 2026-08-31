import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from decksmith import copies, formats


def test_commander_is_exact_modern_is_minimum():
    assert formats.size_error(formats.get("commander"), 95)
    assert formats.size_error(formats.get("commander"), 101)
    assert formats.size_error(formats.get("commander"), 100) is None
    assert formats.size_error(formats.get("modern"), 58)
    assert formats.size_error(formats.get("modern"), 60) is None
    assert formats.size_error(formats.get("modern"), 75) is None


def test_singleton_and_copy_limits():
    assert formats.get("commander").max_copies == 1
    assert formats.get("modern").max_copies == 4
    assert formats.get("modern").sideboard == 15
    assert formats.get("commander").sideboard == 0


def test_unknown_format_falls_back_to_commander():
    assert formats.get("nonsense").name == "Commander"
    assert formats.get(None).name == "Commander"


def test_a_single_card_is_never_reliable_in_constructed():
    """Even a full playset is ~60% by turn 6. Redundant EFFECTS, not copies,
    are how constructed decks buy consistency."""
    assert copies.copies_needed(4, target=0.90) is None
    assert copies.p_see(4, 6, 60) < 0.65


def test_copies_curve_is_monotonic():
    for t in (1, 3, 6):
        probs = [p for _, p in copies.table(t)]
        assert probs == sorted(probs)


def test_singleton_makes_the_question_vanish():
    assert copies.p_see(1, 5, deck_size=99) < 0.15

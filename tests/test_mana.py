"""Mana math. Probabilities are checked against hand-computed values so a
refactor that silently changes the model fails loudly."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from decksmith import mana


def test_hypergeometric_against_hand_calc():
    # 18 white sources in 94 cards, opening 7. P(no white) = prod (76-i)/(94-i).
    expect_miss = 1.0
    for i in range(7):
        expect_miss *= (76 - i) / (94 - i)
    assert abs(mana.p_have(1, 7, 18, 94) - (1 - expect_miss)) < 1e-12


def test_p_have_edges():
    assert mana.p_have(0, 7, 0, 99) == 1.0          # needing nothing always succeeds
    assert mana.p_have(3, 7, 2, 99) == 0.0          # cannot draw 3 of only 2
    assert mana.p_have(1, 99, 1, 99) == 1.0         # drawing the whole deck


def test_sources_needed_is_monotonic():
    prev = 0
    for k in (1, 2, 3):
        n = mana.sources_needed(k, 10, 99)
        assert n > prev, "more pips must never need fewer sources"
        prev = n


def test_split_card_is_not_double_counted():
    # Two faces each needing one W is NOT a two-pip card.
    assert mana.faces("{2}{W} // {3}{W}") == [{"W": 1}, {"W": 1}]
    assert mana.pips("{2}{W} // {3}{W}") == {"W": 1}


def test_hybrid_costs_nothing_specific():
    assert mana.pips("{R/W}{R/W}") == {}


def test_plain_cost():
    assert mana.pips("{1}{W}{W}") == {"W": 2}
    assert mana.pips("{2}{R}{W}") == {"W": 1, "R": 1}


def test_cards_seen():
    assert mana.cards_seen(1) == 7
    assert mana.cards_seen(4) == 10

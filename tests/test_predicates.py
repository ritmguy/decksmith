import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from decksmith import coherence, predicates


def test_tutor_classification():
    assert predicates.classify_search("a card") == "tutor_broad"
    assert predicates.classify_search("an artifact or enchantment card") == "tutor_typed"
    assert predicates.classify_search("a Goblin card") == "tutor_typed"
    assert predicates.classify_search("a basic land card") == "tutor_land"


def test_land_search_is_not_a_tutor():
    """Cultivate ramps; it must not count against bracket tutor limits."""
    assert predicates.classify_search("a basic land card") == "tutor_land"


def test_mass_land_denial_paraphrase():
    assert ("mass_land_denial", "is") in predicates.extract("destroy all lands")
    assert ("mass_land_denial", "is") in predicates.extract(
        "players can't untap more than one land during their untap steps")


def test_spot_land_destruction_is_not_mld():
    assert ("mass_land_denial", "is") not in predicates.extract("destroy target land")


def test_shroud_grant_vs_strip():
    assert coherence.grants_shroud("equipped creature has haste and shroud.")
    assert not coherence.grants_shroud(
        "creatures your opponents control lose hexproof and shroud and can't have hexproof or shroud.")
    assert not coherence.grants_shroud("permanents your opponents control lose shroud until end of turn.")


def test_extra_turn_counts_more_than_one():
    """Time Stretch and Teferi, Master of Time give TWO turns and were missed
    by `takes? an extra turn`. `extra_turns` is forbidden at bracket 1, so the
    hardest card in the category was the one audit() could not see."""
    for text in ("target player takes two extra turns after this one.",
                 "-10: take two extra turns after this one.",
                 "take an extra turn after this one."):
        assert ("extra_turn", "produces") in predicates.extract(text), text


def test_extra_turn_does_not_match_denial_or_restriction():
    """3 corpus cards say "extra turns"; only 2 grant any. Anchoring on `take`
    is what keeps the other one out."""
    assert ("extra_turn", "produces") not in predicates.extract(
        "medomai the ageless can't attack during extra turns.")
    assert ("extra_turn", "produces") not in predicates.extract(
        "if a player would begin an extra turn, that player skips that turn instead.")

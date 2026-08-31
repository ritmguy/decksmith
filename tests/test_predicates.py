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

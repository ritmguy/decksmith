"""The player-facing role names (first-look D4) cover the taxonomy exactly.

A role added to `roles.ROLES` without a name would still render -- `display`
falls back to the spaced key -- but as engine words, which is the thing D4
removed. A name for a role that no longer exists is dead weight in a file two
builds read.
"""
from decksmith.role_names import NAMES, display
from decksmith.roles import ROLES


def test_every_role_has_exactly_one_player_name():
    assert set(NAMES) == set(ROLES)


def test_names_are_distinct_and_not_engine_keys():
    assert len(set(NAMES.values())) == len(NAMES)
    assert not any("_" in n for n in NAMES.values())


def test_display_falls_back_to_the_spaced_key():
    assert display("removal_mass") == "board wipes"
    assert display("not_a_role") == "not a role"

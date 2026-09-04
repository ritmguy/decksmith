import sqlite3
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from decksmith import copies, formats


def _deck(fmt: str, **zones: int) -> sqlite3.Connection:
    """A deck as two tables and nothing else -- `slots` reads only these."""
    conn = sqlite3.connect(":memory:")
    conn.executescript("""
        CREATE TABLE deck (id INTEGER PRIMARY KEY, format TEXT);
        CREATE TABLE deck_card (deck_id INTEGER, zone TEXT, quantity INTEGER);
    """)
    conn.execute("INSERT INTO deck VALUES (1, ?)", (fmt,))
    for zone, n in zones.items():
        conn.execute("INSERT INTO deck_card VALUES (1, ?, ?)", (zone, n))
    return conn


def test_a_full_modern_deck_has_no_room_for_its_sideboard():
    """THE regression. A 60-card Modern deck with a legal 15-card sideboard is
    full, and every recommendation to it must be a swap.

    Both of the implementations this replaced said otherwise: they counted all
    75 cards against a hardcoded 100 and reported **25 empty slots**, so the
    combo planner would offer 25 additions to a deck with no room. Measured on
    deck 194 (2026-09-04). It hid because it needs a non-main zone to show, and
    every deck was Commander until one was not."""
    assert formats.slots(_deck("modern", main=60, side=15), 1) == (0, True)


def test_slots_uses_the_format_size_not_a_hardcoded_hundred():
    assert formats.slots(_deck("commander", main=94, commander=1), 1) == (5, False)
    assert formats.slots(_deck("commander", main=99, commander=1), 1) == (0, True)
    # 60 of a 60-card format is full; 64 is still full, not negative.
    assert formats.slots(_deck("modern", main=64), 1) == (0, True)
    assert formats.slots(_deck("modern", main=57), 1) == (3, False)


def test_only_main_and_commander_are_the_deck():
    """`edit.ZONES` has four. `side` and `maybe` are not being measured."""
    assert formats.SIZE_ZONES == ("main", "commander")
    assert formats.slots(_deck("commander", main=99, commander=1,
                               side=10, maybe=25), 1) == (0, True)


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


def test_the_lookup_refuses_to_guess():
    """`get` used to fall back to Commander for an unknown name, with a strict
    twin beside it. Every measuring path moved to the strict one and nothing
    was left calling the tolerant version, so the fallback existed only to be
    reached by accident: a typo'd format silently auditing a 60-card deck
    against 190 Commander precons, which looks like an answer.

    It can only raise if a boundary check was missed -- `edit.create_deck` and
    `/api/build` both reject an unknown format long before this."""
    import pytest
    for bad in ("nonsense", "", None, "COMMANDER "):
        with pytest.raises(ValueError):
            formats.get(bad)
    assert formats.get("modern").name == "Modern"
    assert formats.get("COMMANDER").name == "Commander"   # case only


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

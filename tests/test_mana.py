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


# --- source counting: two Commander-singleton bugs, both roughly halving it ---

def test_fetch_types_reads_what_a_land_can_search_out():
    assert mana.fetch_types(
        "{T}, Pay 1 life, Sacrifice this land: Search your library for a "
        "Mountain or Plains card, put it onto the battlefield, then shuffle."
    ) == (["Plains", "Mountain"], False)
    # "basic land card" means every basic type, basics only
    types, basics = mana.fetch_types(
        "{T}, Sacrifice this land: Search your library for a basic land card, "
        "put it onto the battlefield tapped, then shuffle.")
    assert set(types) == set(mana.BASIC_TYPES) and basics is True
    # a land that taps for mana is not a fetch, and neither is a search to hand
    assert mana.fetch_types("({T}: Add {R} or {W}.)") is None
    assert mana.fetch_types(
        "Search your library for a land card, reveal it, put it into your "
        "hand, then shuffle.") is None


def test_source_counts_counts_copies_and_fetchlands():
    """`11x Plains` is eleven white sources, and a fetch is worth what it can
    actually find HERE. Counting rows and ignoring fetches reported this deck
    at W 14 / B 14 when a hand count says 26 of each."""
    from decksmith import db as _db, edit as E
    conn = _db.connect()
    text = "\n".join(["Deck", "11 Plains", "4 Arid Mesa", "4 Sacred Foundry",
                      "1 Lightning Bolt"])
    did = E.import_text(conn, "Source counting probe", "modern", text)["deck_id"]
    try:
        src = mana.source_counts(conn, did)
        # 11 Plains + 4 Sacred Foundry = 15 white, + 4 Arid Mesa that can find
        # either a Plains or Sacred Foundry (a Mountain Plains) = 19.
        assert src["W"] == 19, src
        # No red producer but Sacred Foundry, plus the fetches that reach it.
        assert src["R"] == 8, src
        assert src["U"] == src["B"] == src["G"] == 0, src

        # A fetch that can reach nothing in the deck is worth nothing.
        plain = E.import_text(conn, "No targets probe", "modern",
                              "Deck\n4 Arid Mesa\n10 Island")["deck_id"]
        try:
            assert mana.source_counts(conn, plain)["R"] == 0
            assert mana.source_counts(conn, plain)["U"] == 10   # copies counted
        finally:
            conn.execute("DELETE FROM deck WHERE id=?", (plain,))
    finally:
        conn.execute("DELETE FROM deck WHERE id=?", (did,))
        conn.commit()

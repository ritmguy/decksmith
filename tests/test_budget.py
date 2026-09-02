"""Budget planning. The knapsack cases encode failures that actually happened."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from decksmith import budget, db


def test_budget_buys_the_win_condition_not_five_cheap_cards():
    """Ratio-greedy scored a $0.18 impact-6 card at 33 and a $3.14 card that
    WINS THE GAME at 3.2, so a $25 budget skipped the win condition."""
    conn = db.connect()
    p = budget.upgrade_plan(conn, 191, budget=25)
    assert any(x["impact"] == 10 for x in p["picks"]), \
        "highest-impact item must survive a generous budget"


def test_never_recommends_more_cards_than_slots():
    """A 95-card Commander deck has room for exactly five."""
    conn = db.connect()
    for b in (10, 25, 100):
        p = budget.upgrade_plan(conn, 191, budget=b)
        assert len(p["picks"]) <= p["slots"] == 5, (b, len(p["picks"]))


def test_budget_is_respected():
    conn = db.connect()
    for b in (5, 10, 25):
        assert budget.upgrade_plan(conn, 191, budget=b)["spend"] <= b


def test_more_budget_never_buys_less_impact():
    conn = db.connect()
    prev = -1
    for b in (5, 10, 25, 60):
        got = budget.upgrade_plan(conn, 191, budget=b)["total_impact"]
        assert got >= prev, f"impact fell at ${b}"
        prev = got


def test_full_deck_pairs_every_add_with_a_cut():
    """Every add is either paired with a cut or counted as unpaired.

    This asserted `len(swaps) == len(picks)`, which held only while there were
    always enough badly-castable cards to cut. Once source counting stopped
    undercounting basics and fetchlands, this deck had just two spells under
    75% castable against five recommendations — and `unpaired` is exactly the
    field the planner keeps for that. Nothing may be silently dropped.
    """
    conn = db.connect()
    p = budget.upgrade_plan(conn, 192, budget=25)
    assert p["needs_cut"]
    assert len(p["swaps"]) + p["unpaired"] == len(p["picks"])
    assert all(s["cut"] for s in p["swaps"])


def test_undersized_deck_needs_no_swaps():
    conn = db.connect()
    p = budget.upgrade_plan(conn, 191, budget=25)
    assert not p["needs_cut"] and p["swaps"] == []


def test_no_duplicate_recommendations():
    conn = db.connect()
    for did in (191, 192):
        names = [x["add"] for x in budget.upgrade_plan(conn, did, budget=100)["picks"]]
        assert len(names) == len(set(names))

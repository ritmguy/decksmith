"""The deck-page panel's server half (plans/deck-panel.md B1-B3, 2026-10-16).

Until then the Upgrades rows were text: a row said "Basking Broodscale" and a
player typed the name into the Cards tab by hand, and on a brew the tab offered
back cards the build had cut on purpose (brew 218: two Krang, Master Mind and
two Thoughtcast, removed in batch 6 and suggested again three days later).
"""
import pytest

from decksmith import auth, brew, db, findings as F
from fastapi.testclient import TestClient
from web.app import app

client = TestClient(app)
client.cookies.set("ws_session", auth.issue(db.resolve_user(),
                                            auth.epoch(db.connect(db.resolve_user()))))


def _deck_in(fmt: str) -> int:
    row = db.connect().execute(
        "SELECT id FROM deck WHERE format=? ORDER BY id LIMIT 1", (fmt,)).fetchone()
    if not row:
        pytest.skip(f"no {fmt} deck in the user database")
    return row[0]


def _rows(payload: dict) -> list[dict]:
    return [c for b in payload["blocks"] + payload["fits"] for c in b["cards"]]


def test_every_upgrade_row_carries_the_card_it_names():
    """B1: an id on every row, and the RIGHT one -- a name resolved to a
    token or an Arena rebalance would add the wrong card from a button that
    says the right one."""
    got = client.get(f"/api/deck/{_deck_in('commander')}/upgrade").json()
    rows = _rows(got)
    if not rows:
        pytest.skip("no upgrade rows for this deck")
    conn = db.connect()
    for c in rows:
        assert c.get("oracle_id"), f"{c['name']} has no oracle_id"
        name = conn.execute("SELECT name FROM card WHERE oracle_id=?",
                            (c["oracle_id"],)).fetchone()[0]
        assert c["name"] in (name, name.split(" // ")[0]), (c["name"], name)


def test_a_paired_swap_carries_its_cut_as_data():
    """B2: the engine's cut rides as a field, so Add starts with it chosen;
    `_YOUR_CALL` is a remark about the deck and never becomes a card."""
    plan = {"needs_cut": True,
            "swaps": [{"add": "Sol Ring", "cut": "Mind Stone", "cut_reason": "slow",
                       "why": "ramp"}],
            "unpaired_picks": [{"add": "Arcane Signet", "why": "ramp"}]}
    cards = F.upgrade_lists(plan)[0]["cards"]
    assert cards[0]["cut"] == "Mind Stone"
    assert "cut" not in cards[1]


def test_a_finding_row_is_unchanged():
    """`oracle_id` and `cut` ride only when known: every finding's card_list
    row keeps exactly the five keys the page and the advisor already read."""
    assert set(F._card("Sol Ring", 1.0)) == {"name", "price", "owned", "tag", "detail"}


def _batch(status, add=(), remove=(), struck=(), at="2026-10-13T00:00:00Z"):
    card = lambda oid, qty=1, zone="main": {"oracle_id": oid, "name": oid, "qty": qty,
                                             "zone": zone}
    return {"status": status, "at": at, "add": [card(*a) for a in add],
            "remove": [card(*r) for r in remove],
            "struck": [{"oracle_id": o, "zone": z} for o, z in struck]}


def test_only_a_kept_unstruck_maindeck_removal_is_a_cut():
    """B3's fold: a pencilled batch is a proposal, a struck removal never
    happened, a sideboard removal says nothing about the maindeck, and a later
    kept add puts a card back."""
    got = brew._net_cuts([
        _batch("kept", remove=[("krang", 2), ("cast", 2), ("side", 1, "side")]),
        _batch("pencilled", remove=[("monitor", 1)]),
        _batch("kept", remove=[("struck", 1)], struck=[("struck", "main")]),
        _batch("kept", add=[("cast", 1)], at="2026-10-14T00:00:00Z"),
        _batch("kept", remove=[("krang", 1)], at="2026-10-15T00:00:00Z"),
    ])
    assert got == {"krang": {"qty": 3, "at": "2026-10-15T00:00:00Z"}}


def test_brew_218s_kept_cuts_reach_its_upgrade_rows():
    """The case that found it, on the copied data: batch 6 (kept 2026-10-13)
    removed two Krang, Master Mind and two Thoughtcast."""
    conn = db.connect()
    if not conn.execute("SELECT 1 FROM brew WHERE deck_id=218").fetchone():
        pytest.skip("brew 218 is absent from this database")
    cuts = brew.kept_cuts(conn, 218)
    named = {conn.execute("SELECT name FROM card WHERE oracle_id=?", (o,)).fetchone()[0]: v
             for o, v in cuts.items()}
    assert named["Krang, Master Mind"]["qty"] == 2
    assert named["Thoughtcast"]["qty"] == 2
    assert named["Thoughtcast"]["at"].startswith("2026-10-13")
    rows = {c["name"]: c for c in _rows(client.get("/api/deck/218/upgrade").json())}
    for name in ("Krang, Master Mind", "Thoughtcast"):
        if name in rows:
            assert rows[name]["brew_cut"]["qty"] == 2

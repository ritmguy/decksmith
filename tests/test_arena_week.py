"""Each deck's MTGA record over the last week, on its Decks tile
(plans/brew-merge.md M13, Chris 2026-11-05): `arenalog.week_records` and the
`arena` field of `/api/decks`.

A raw record counted in MATCHES, as the deck page's "on MTGA" line counts
them, and credited to the deck that line credits -- never a win rate, since
a week is a handful of matches (Chris's first log: 6). The synthetic logs and
the two-member pod are `test_arenalog`'s and `test_mtga`'s.
"""
from datetime import datetime, timedelta, timezone

from decksmith import arenalog as AL, db

assert "decksmith-test-" in str(db.CORPUS_PATH), (
    f"refusing to run against {db.CORPUS_PATH} -- conftest did not isolate the DB")

from test_arenalog import (MAIN_A, MAIN_B, add_deck, match, member, oids,  # noqa: E402,F401
                           parsed, resolver)
from test_mtga import OPP, grp_map, players  # noqa: E402,F401
from test_web_brew import _declared  # noqa: E402

NOW = datetime(2026, 11, 5, 12, 0, 0, tzinfo=timezone.utc)


def _at(delta: timedelta, now: datetime = NOW) -> str:
    return (now - delta).strftime("%Y-%m-%dT%H:%M:%SZ")


def _deck_a(conn, oids, name="Affinity"):
    """A deck whose main is MAIN_A's sixty, as `grp_map` reads those ids."""
    o, _ = oids
    return add_deck(conn, name, {o[i]: 4 for i in range(15)})[0]


def test_the_window_is_the_last_seven_days_edges_included(member, oids):
    m = grp_map(oids)
    did = _deck_a(member, oids)
    AL.ingest(member, parsed(
        match("in-now", MAIN_A, won=True, opp=OPP, played=_at(timedelta(0))),
        match("in-edge", MAIN_A, won=False, opp=OPP, played=_at(timedelta(days=7))),
        match("in-6d", MAIN_A, won=True, opp=OPP, played=_at(timedelta(days=6, hours=23))),
        match("out-7d1s", MAIN_A, won=True, opp=OPP,
              played=_at(timedelta(days=7, seconds=1))),
        match("out-old", MAIN_A, won=True, opp=OPP, played="2026-10-01T09:00:00Z")),
        resolve=resolver(m))
    assert AL.week_records(member, now=NOW, resolve=resolver(m)) == {
        did: {"matches": 3, "won": 2, "lost": 1}}
    # A week on, everything has left the window: no record, not 0-0.
    assert AL.week_records(member, now=NOW + timedelta(days=8), resolve=resolver(m)) == {}
    assert AL.week_records(member, now=NOW, days=1, resolve=resolver(m)) == {
        did: {"matches": 1, "won": 1, "lost": 0}}


def test_won_lost_and_a_match_with_no_result(member, oids):
    """`_add`'s counting: a match with no result is a match, neither won nor
    lost -- so matches can exceed won + lost, as on the deck page."""
    m = grp_map(oids)
    did = _deck_a(member, oids)
    games = [{"n": 1, "won": None, "on_play": True, "mulligans": 0, "turns": 3,
              "opp_cards": []}]
    AL.ingest(member, parsed(
        match("w1", MAIN_A, won=True, opp=OPP, played=_at(timedelta(hours=1))),
        match("w2", MAIN_A, won=True, opp=OPP, played=_at(timedelta(hours=2))),
        match("l1", MAIN_A, won=False, opp=OPP, played=_at(timedelta(hours=3))),
        match("nr", MAIN_A, won=None, opp=OPP, games=games, played=_at(timedelta(hours=4)))),
        resolve=resolver(m))
    assert AL.week_records(member, now=NOW, resolve=resolver(m))[did] == {
        "matches": 4, "won": 2, "lost": 1}


def test_a_match_with_no_deck_of_theirs_is_ignored(member, oids):
    """Chris's 7th match on 2026-11-04 links to no deck: it is in the log and
    in no tile's record. MAIN_B's ids name no card this member holds."""
    m = grp_map(oids)
    did = _deck_a(member, oids)
    AL.ingest(member, parsed(
        match("mine", MAIN_A, won=False, opp=OPP, played=_at(timedelta(hours=1))),
        match("not-mine", MAIN_B, won=True, opp=OPP, played=_at(timedelta(hours=2)))),
        resolve=resolver(m))
    assert AL.week_records(member, now=NOW, resolve=resolver(m)) == {
        did: {"matches": 1, "won": 0, "lost": 1}}


def test_the_tile_and_the_deck_page_credit_the_same_deck(member, oids):
    """One reading (`_placed`) for both: the brew holding the same sixty does
    not take the original's matches, on the tile or on the page."""
    m = grp_map(oids)
    did = _deck_a(member, oids)
    o, _ = oids
    add_deck(member, "Affinity (brew)", {o[i]: 4 for i in range(15)}, brew=True)
    AL.ingest(member, parsed(
        match("a", MAIN_A, won=True, opp=OPP, played=_at(timedelta(days=1))),
        match("b", MAIN_A, won=False, opp=OPP, played=_at(timedelta(days=2)))),
        resolve=resolver(m))
    week = AL.week_records(member, now=NOW, resolve=resolver(m))
    page = AL.for_deck(member, did, resolve=resolver(m))
    assert list(week) == [did]
    assert week[did] == {"matches": page["matches"], "won": page["wins"],
                         "lost": page["losses"]}


def test_the_listing_carries_the_week_and_only_the_members_own(players, oids):
    """`/api/decks` gains `arena`, null on a deck with no match this week; and
    a member's file holds only their matches, so another member's deck with
    the very same sixty shows nothing."""
    o, _ = oids
    mine = db.connect("player")
    played = _deck_a(mine, oids)
    idle = add_deck(mine, "Never played", {o[40 + i]: 4 for i in range(15)})[0]
    now = datetime.now(timezone.utc)
    AL.ingest(mine, parsed(
        match("p1", MAIN_A, won=True, opp=OPP, played=_at(timedelta(hours=5), now)),
        match("p2", MAIN_A, won=False, opp=OPP, played=_at(timedelta(days=3), now)),
        match("p3", MAIN_A, won=False, opp=OPP, played=_at(timedelta(days=30), now))),
        resolve=resolver(players.map))
    mine.close()
    theirs = db.connect("other")
    twin = _deck_a(theirs, oids, name="Same sixty")
    theirs.close()

    rows = {d["id"]: d for d in players.me.get("/api/decks").json()["decks"]}
    assert rows[played]["arena"] == {"matches": 2, "won": 1, "lost": 1}
    assert rows[idle]["arena"] is None
    assert all(set(_declared("DeckSummary")) <= set(d) for d in rows.values())
    [row] = players.other.get("/api/decks").json()["decks"]
    assert row["id"] == twin and row["arena"] is None

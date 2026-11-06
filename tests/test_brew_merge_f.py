"""Your field on Sideboard (brew-merge M7, lane F): `arenalog.field_record` and
`GET /api/field/{fmt}/record`.

The record is counted from MATCHES. Chris's file on 2026-11-05 held 12
Historic field rows for 7 matches -- the 5 opponents he named each have a
`said` twin that naming writes (D54) -- and a count over rows read every named
deck twice. His real answer, checked read-only against his file while this
was built: Mono Black Aggro, Dimir Mill, Goblins and Azorious Control 1 lost
each, Weenie White 1 won, 2 not named (won 2); 7 matches, 3 won.
"""
import json

from decksmith import arenalog as AL, db

from test_arenalog import member, oids  # noqa: F401
from test_mtga import declared, players  # noqa: F401


def _row(conn, name, source, fmt="historic", dropped=None):
    return conn.execute(
        """INSERT INTO field_deck (format, name, seen_at, source, complete, cards, dropped_at)
           VALUES (?,?,?,?,?,?,?)""",
        (fmt, name, "2026-11-04", source, 0, "[]", dropped)).lastrowid


def _match(conn, mid, won, ref, *, fmt="historic", played="2026-11-04T12:00:00Z"):
    conn.execute(
        """INSERT INTO arena_match (match_id, played_at, event, format, bo, won, games,
               deck_name, deck_cards, opp_cards, field_ref)
           VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
        (mid, played, "Historic_Play", fmt, 1, won, "[]", "Historic Azorius Affinity",
         json.dumps({"main": {}, "side": {}}), "[]", ref))


def _chris_shape(conn):
    """Chris's file in small: named log rows with their `said` twins, two
    still Unplaced -- plus the cases his file doesn't have yet: a "Don't know",
    an opponent who showed nothing, a name typed in another case, a result
    the log never saw, and a match in another format."""
    t = "2026-11-04T{}:00Z"
    mb = _row(conn, "Mono Black Aggro", "log")
    ww = _row(conn, "Weenie White", "log")
    u1 = _row(conn, AL.UNPLACED, "log")
    gob = _row(conn, "goblins", "log")              # typed lower-case in the dialog
    gob2 = _row(conn, "Goblins", "log")
    u2 = _row(conn, AL.UNPLACED, "log")
    gone = _row(conn, AL.UNPLACED, "log", dropped="2026-11-05T00:00:00Z")
    for n in ("Mono Black Aggro", "Weenie White", "Goblins"):
        _row(conn, n, "said")                        # the twins naming writes
    _match(conn, "m1", 0, mb, played=t.format("11:53"))
    _match(conn, "m2", 1, ww, played=t.format("11:54"))
    _match(conn, "m3", 1, u1, played=t.format("12:00"))
    _match(conn, "m4", 0, gob, played=t.format("23:18"))
    _match(conn, "m5", 1, u2, played=t.format("23:22"))
    _match(conn, "m6", None, gob2, played="2026-11-06T20:00:00Z")   # result unknown
    _match(conn, "m7", 1, gone, played=t.format("23:40"))           # "Don't know"
    _match(conn, "m8", 0, None, played=t.format("23:50"))           # showed nothing
    _match(conn, "s1", 1, _row(conn, "Mono Red", "log", fmt="standard"), fmt="standard")
    conn.commit()


def test_a_named_deck_counts_once_with_its_twin_and_its_other_spelling(member):
    _chris_shape(member)
    r = AL.field_record(member, "historic")
    assert set(r) == declared("FieldRecord")
    assert r["decks"] == [
        # Goblins: two matches, one lost and one with no result, so faced 2.
        # Shown as the field spells it, not as it was typed in the dialog.
        {"name": "Goblins", "faced": 2, "won": 0, "lost": 1},
        {"name": "Mono Black Aggro", "faced": 1, "won": 0, "lost": 1},
        {"name": "Weenie White", "faced": 1, "won": 1, "lost": 0},
    ]
    # Two Unplaced and the one who showed nothing; the "Don't know" is not here.
    assert r["unnamed"] == {"faced": 3, "won": 2, "lost": 1}


def test_dont_know_stays_in_the_record_but_is_listed_nowhere(member):
    _chris_shape(member)
    r = AL.field_record(member, "historic")
    listed = sum(d["faced"] for d in r["decks"]) + r["unnamed"]["faced"]
    assert (r["matches"], r["won"], listed) == (8, 4, 7)
    assert (r["first_at"], r["last_at"]) == ("2026-11-04T11:53:00Z", "2026-11-06T20:00:00Z")


def test_each_format_is_its_own_record(member):
    _chris_shape(member)
    std = AL.field_record(member, "standard")
    assert std["matches"] == 1 and std["decks"] == [
        {"name": "Mono Red", "faced": 1, "won": 1, "lost": 0}]
    assert AL.field_record(member, "modern") == {
        "format": "modern", "matches": 0, "won": 0, "first_at": None, "last_at": None,
        "decks": [], "unnamed": {"faced": 0, "won": 0, "lost": 0}}


def test_the_record_is_a_read(member):
    _chris_shape(member)
    before = member.total_changes
    AL.field_record(member, "historic")
    assert member.total_changes == before


def test_the_route_answers_the_contract_and_only_for_its_member(players):
    conn = db.connect("player")
    _chris_shape(conn)
    conn.close()
    r = players.me.get("/api/field/Historic/record")
    assert r.status_code == 200 and set(r.json()) == declared("FieldRecord")
    body = r.json()
    assert body["format"] == "historic" and body["matches"] == 8 and body["won"] == 4
    assert all(set(d) == {"name", "faced", "won", "lost"} for d in body["decks"])
    assert set(body["unnamed"]) == {"faced", "won", "lost"}
    # Another member's field is theirs alone: here it is empty, not chris's.
    theirs = players.other.get("/api/field/historic/record").json()
    assert theirs["matches"] == 0 and theirs["decks"] == []
    assert "Goblins" not in players.other.get("/api/field/historic/record").text

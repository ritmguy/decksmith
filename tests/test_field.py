"""The member's own field, tidied by hand and proposed by Brew (UI revamp U6,
2026-11-05).

Chris named five of seven MTGA opponents on his first upload, one of them
"Azorious Control" -- the game spells it Azorius. The name stands as typed;
these are the ways to put two spellings of one deck right afterwards, and the
"Don't know" that stops an opponent nobody can name from being asked forever.
"""
import json

import pytest

from decksmith import arenalog as AL, brew, db, field as FD, tools

from test_arenalog import MAIN_A, Log, bo1, member, oids, resolver  # noqa: F401
from test_brew import Script, _new, _turn, call_args, conn, engine, say  # noqa: F401
from test_mtga import OPP, declared, grp_map, one_match  # noqa: F401


def _said(conn, name, cards=(), fmt="historic", mentions=1):
    return conn.execute(
        """INSERT INTO field_deck (format, name, seen_at, source, complete, cards, mentions)
           VALUES (?,?,?,?,?,?,?)""",
        (fmt, name, "2026-11-05", "said", 0,
         json.dumps([{"oracle_id": o, "name": n, "zone": "main", "quantity": 0}
                     for o, n in cards]), mentions)).lastrowid


def _log(conn, name, fmt="historic"):
    return conn.execute(
        """INSERT INTO field_deck (format, name, seen_at, source, complete, cards)
           VALUES (?,?,?,?,?,?)""", (fmt, name, "2026-11-05", "log", 0, "[]")).lastrowid


def test_rename_moves_the_log_matches_filed_under_the_old_name(member):
    a = _said(member, "Azorious Control")
    logs = [_log(member, "Azorious Control"), _log(member, "azorious control")]
    other = _log(member, "Goblins")
    r = FD.rename(member, a, "  Azorius   Control ")
    assert r == {"id": a, "name": "Azorius Control", "matches": 2}
    names = {i: n for i, n in member.execute("SELECT id, name FROM field_deck")}
    assert all(names[i] == "Azorius Control" for i in logs) and names[other] == "Goblins"
    with pytest.raises(ValueError, match="already called"):
        FD.rename(member, a, "Azorius Control")
    b = _said(member, "Goblins")
    with pytest.raises(ValueError, match="merge the two"):
        FD.rename(member, b, "azorius control")
    with pytest.raises(LookupError):
        FD.rename(member, other, "anything")          # a log row is not an entry


def test_merge_keeps_the_picked_name_and_adds_up_both(member, oids):
    o, _ = oids
    a = _said(member, "Azorius Control", [(o[0], "A"), (o[1], "B")], mentions=3)
    b = _said(member, "Azorious Control", [(o[1], "B"), (o[2], "C")], mentions=2)
    la, lb = _log(member, "Azorius Control"), _log(member, "Azorious Control")
    r = FD.merge(member, a, b, "Azorius Control")
    assert r["id"] == a and r["mentions"] == 5 and r["key_cards"] == ["A", "B", "C"]
    assert r["matches"] == 2
    assert member.execute("SELECT 1 FROM field_deck WHERE id=?", (b,)).fetchone() is None
    assert {n for (n,) in member.execute("SELECT name FROM field_deck WHERE id IN (?,?)",
                                          (la, lb))} == {"Azorius Control"}
    with pytest.raises(ValueError, match="two different"):
        FD.merge(member, a, a)
    with pytest.raises(LookupError):
        FD.merge(member, a, b)                          # b is gone


def test_forget_sends_its_matches_back_to_be_named(member):
    a = _said(member, "Goblins")
    la = _log(member, "Goblins")
    r = FD.forget(member, a)
    assert r == {"id": a, "name": "Goblins", "unplaced": 1}
    assert member.execute("SELECT name FROM field_deck WHERE id=?", (la,)).fetchone()[0] \
        == AL.UNPLACED


def test_dont_know_is_never_asked_again_and_the_match_stays(member, oids):
    """U6: "Don't know" = dropped. Not in `unplaced`, not counted to name,
    not re-placed by a rematch, not in Brew's field -- and still a match."""
    m = grp_map(oids)
    up = AL.upload(member, one_match(), resolve=resolver(m))
    fid = up["unplaced"][0]["field_id"]
    st = AL.status(member)
    assert st["to_name"] == 1 and set(st) == declared("MtgaStatus")
    u = st["unplaced"][0]
    assert set(u) == declared("MtgaUnplaced") and u["won"] is True and u["format"] == "historic"
    assert FD.drop(member, fid) == {"field_id": fid, "dropped": True}
    st = AL.status(member)
    assert st["unplaced"] == [] and st["to_name"] == 0 and st["matches"] == 1
    AL.rematch(member, resolve=resolver(m))
    assert tuple(member.execute("SELECT name, dropped_at IS NOT NULL FROM field_deck WHERE id=?",
                                (fid,)).fetchone()) == (AL.UNPLACED, 1)
    assert brew.log_groups(member, "historic") == []
    with pytest.raises(LookupError):
        FD.drop(member, 999999)
    named = _log(member, "Goblins")
    with pytest.raises(ValueError, match="already named"):
        FD.drop(member, named)


def test_entries_and_likely_pairs(member, oids):
    o, _ = oids
    a = _said(member, "Azorius Control", [(o[i], str(i)) for i in range(3)])
    b = _said(member, "Azorious Control", [(o[i], str(i)) for i in range(2)])
    c = _said(member, "Goblins", [(o[i], str(i)) for i in range(10, 20)])
    d = _said(member, "Mono-Red Goblins", [(o[i], str(i)) for i in range(10, 17)])
    _log(member, "Goblins")
    es = FD.entries(member, "historic")
    assert [e["name"] for e in es] == ["Azorious Control", "Azorius Control", "Goblins",
                                       "Mono-Red Goblins"]
    assert set(es[0]) == declared("FieldEntry")
    assert next(e for e in es if e["id"] == c)["matches"] == 1
    pairs = FD.likely_same(member, "historic")
    assert {tuple(p["ids"]) for p in pairs} == {(a, b), (c, d)}
    assert next(p for p in pairs if p["ids"] == [c, d])["shared"] == 7


# ===================================================================== Brew

def test_brew_proposes_and_never_applies(conn, engine):
    """The proposal is a typed turn result: an event, and the button's data on
    the saved answer. Nothing in the field changes until the member presses.

    "Tempo", not "Control": `conn` is a copy of chris's file, which has an
    "Azorious Control" of its own, and since builds (plans/opponents.md O3) a
    second row of that name is a second BUILD of it, which merge refuses."""
    did = _new(conn)
    a = _said(conn, "Azorius Tempo")
    b = _said(conn, "Azorious Tempo")
    conn.commit()
    try:
        events = _turn(conn, did, "those two are the same deck", Script("anthropic",
                       [call_args("propose_field_edit",
                                  {"action": "merge", "ids": [a, b], "name": "Azorius Tempo"})],
                       [say("Proposed merging them as Azorius Tempo.")]))
        edits = [e["field_edit"] for e in events if "field_edit" in e]
        assert len(edits) == 1 and set(edits[0]) == declared("FieldEdit")
        assert edits[0]["text"] == "Merge “Azorius Tempo” and “Azorious Tempo” as “Azorius Tempo”"
        assert not edits[0]["stale"]
        assert conn.execute("SELECT COUNT(*) FROM field_deck WHERE id IN (?,?)",
                            (a, b)).fetchone()[0] == 2           # nothing applied
        msgs = brew.state(conn, did)["messages"]
        assert msgs[-1]["field_edits"][0]["ids"] == [a, b]
        assert msgs[0]["field_edits"] == []
        # The press, through the field module; the saved proposal goes stale.
        FD.merge(conn, a, b, "Azorius Tempo")
        assert brew.state(conn, did)["messages"][-1]["field_edits"][0]["stale"]
        # A bad proposal is refused and the model hears why.
        script = Script("anthropic", [call_args("propose_field_edit",
                                                {"action": "rename", "ids": [999999], "name": "x"})],
                        [say("ok")])
        _turn(conn, did, "rename it", script)
        assert "no deck 999999" in script.seen[1]["messages"][-1]["result"]["error"]
    finally:
        conn.execute("DELETE FROM field_deck WHERE id IN (?,?)", (a, b))
        conn.commit()


def test_field_lists_a_likely_pair_for_brew_to_ask_about(conn, engine):
    did = _new(conn)
    a = _said(conn, "Azorius Tempo")
    b = _said(conn, "Azorious Tempo")
    conn.commit()
    try:
        ctx = tools.Ctx(conn=conn, deck_id=did, fmt="historic", bo=3)
        got = tools.call(ctx, "field", {})
        assert [a, b] in [p["ids"] for p in got.get("likely_same", [])]
        assert "propose_field_edit" in brew.BREW_PREAMBLE
    finally:
        conn.execute("DELETE FROM field_deck WHERE id IN (?,?)", (a, b))
        conn.commit()


# ===================================================================== routes

from test_mtga import body, players  # noqa: E402,F401


def test_the_routes_are_thin_and_the_members_own(players):
    me, other = players.me, players.other
    me.post("/api/mtga/log", json=body(one_match()))
    fid = me.get("/api/mtga").json()["unplaced"][0]["field_id"]
    assert other.post(f"/api/mtga/opponent/{fid}/drop").status_code == 404
    r = me.post(f"/api/mtga/opponent/{fid}/drop")
    assert r.status_code == 200 and set(r.json()) == declared("MtgaDropped")
    assert me.get("/api/mtga").json()["to_name"] == 0
    c = db.connect("player")
    a, b = _said(c, "Azorius Control"), _said(c, "Azorious Control")
    c.commit()
    es = me.get("/api/field?format=historic").json()["entries"]
    assert {e["id"] for e in es} == {a, b} and other.get("/api/field").json()["entries"] == []
    assert me.post(f"/api/field/{a}/rename", json={"name": " "}).status_code == 400
    assert other.post(f"/api/field/{a}/rename", json={"name": "x"}).status_code == 404
    assert me.post(f"/api/field/{b}/rename", json={"name": "Azorius Control"}).status_code == 400
    assert me.post(f"/api/field/{a}/merge", json={"other": "b"}).status_code == 400
    r = me.post(f"/api/field/{a}/merge", json={"other": b, "name": "Azorius Control"})
    assert r.status_code == 200 and r.json()["mentions"] == 2
    assert me.post(f"/api/field/{a}/rename", json={"name": "UW Control"}).json()["name"] \
        == "UW Control"
    assert me.post(f"/api/field/{a}/forget").status_code == 200
    assert me.get("/api/field").json()["entries"] == []


# ==================================================================== builds

def _built(conn, name, build_of, cards=()):
    """A log row (an opponent) filed under `name`, as build `build_of`."""
    return conn.execute(
        """INSERT INTO field_deck (format, name, seen_at, source, complete, cards, build_of)
           VALUES (?,?,?,?,?,?,?)""",
        ("historic", name, "2026-11-17", "log", 0,
         json.dumps([{"oracle_id": o, "name": n, "zone": "main", "quantity": 0} for o, n in cards]),
         build_of)).lastrowid


def _row(conn, i):
    return conn.execute("SELECT name, build, build_of FROM field_deck WHERE id=?", (i,)).fetchone()


def test_a_build_moves_under_another_name_and_back(member):
    """plans/opponents.md O3, D6. Chris named a Thune deck "Mono White Aggro"
    to keep it apart from the Heliod "Weenie White" he'd met: "it was just
    like weenie white but spicier". Made a build of Weenie White, it keeps its
    old name as its label and its match, so making it its own deck again is
    the exact undo."""
    w = _said(member, "Weenie White", [("h", "Heliod, Sun-Crowned")])
    m = _said(member, "Mono White Aggro", [("t", "Archangel of Thune")])
    lw, lm = _built(member, "Weenie White", w), _built(member, "Mono White Aggro", m)
    member.commit()
    assert FD.make_build_of(member, m, "weenie white") == {
        "id": m, "name": "Weenie White", "builds": 2, "matches": 1}
    assert tuple(_row(member, m)) == ("Weenie White", "Mono White Aggro", None)
    assert tuple(_row(member, lm)) == ("Weenie White", None, m)        # still that build
    assert [(e["build"], e["builds"]) for e in FD.entries(member, "historic")] == [
        (None, 2), ("Mono White Aggro", 2)]
    with pytest.raises(ValueError, match="already Weenie White"):
        FD.make_build_of(member, m, "Weenie White")
    with pytest.raises(LookupError):
        FD.make_build_of(member, w, "Izzet Wizards")
    assert FD.own_deck(member, m) == {"id": m, "name": "Mono White Aggro", "matches": 1}
    assert tuple(_row(member, m)) == ("Mono White Aggro", None, None)
    assert tuple(_row(member, lm)) == ("Mono White Aggro", None, m)
    assert tuple(_row(member, lw)) == ("Weenie White", None, w)        # untouched
    with pytest.raises(ValueError, match="no other build"):
        FD.own_deck(member, w)


def test_rename_and_forget_take_every_build_of_the_name(member):
    w = _said(member, "Weenie White")
    m = _said(member, "Weenie White")
    loose = _log(member, "Weenie White")                               # build not settled
    member.commit()
    assert FD.rename(member, m, "White Weenie")["matches"] == 1
    assert {_row(member, i)["name"] for i in (w, m, loose)} == {"White Weenie"}
    assert FD.label_build(member, m, "  the   Thune one ")["build"] == "the Thune one"
    assert FD.label_build(member, m, "")["build"] is None
    assert FD.forget(member, w)["unplaced"] == 1
    assert member.execute("SELECT COUNT(*) FROM field_deck WHERE source='said'").fetchone()[0] == 0
    assert tuple(_row(member, loose)) == (FD.UNPLACED, None, None)


def test_merge_joins_spellings_or_builds_but_never_moves_builds(member):
    """Merge still means one deck under two spellings (U6). Two builds of one
    name can become one; a name WITH builds goes under another name by "make
    it a build of", which can be undone, never by a merge, which can't."""
    a = _said(member, "Weenie White", [("h", "Heliod")])
    b = _said(member, "Weenie White", [("t", "Thune")])
    g = _said(member, "Goblins")
    lb = _built(member, "Weenie White", b)
    member.commit()
    with pytest.raises(ValueError, match="has builds"):
        FD.merge(member, g, a)
    r = FD.merge(member, a, b)
    assert r["name"] == "Weenie White" and set(r["key_cards"]) == {"Heliod", "Thune"}
    assert _row(member, lb)["build_of"] == a                            # its match follows
    assert len(FD.entries(member, "historic")) == 2


def test_naming_says_which_build(member):
    """The naming step (D11) asks which build; the engine's own default, for a
    caller that doesn't ask, is the build that shares the most of what they
    showed, never a new one."""
    h = _said(member, "Weenie White", [("h1", "Heliod"), ("h2", "Cleric Class")])
    t = _built(member, FD.UNPLACED, None, [("t1", "Thune"), ("t2", "Ocelot Pride")])
    x = _built(member, FD.UNPLACED, None, [("h1", "Heliod"), ("z", "Plains")])
    g = _said(member, "Goblins")
    member.commit()
    r = AL.name_opponent(member, t, "weenie white", build="new", label="the Thune one")
    assert r["new_build"] and r["build"] != h
    assert tuple(_row(member, r["build"])) == ("Weenie White", "the Thune one", None)
    assert tuple(_row(member, t)) == ("weenie white", None, r["build"])    # as typed (U6)
    r2 = AL.name_opponent(member, x, "Weenie White")
    assert r2["build"] == h and not r2["new_build"]
    with pytest.raises(ValueError, match="isn't one of"):
        AL.name_opponent(member, x, "Weenie White", build=g)
    fresh = _built(member, FD.UNPLACED, None, [("q", "Krenko")])
    member.commit()
    r3 = AL.name_opponent(member, fresh, "Izzet Wizards", build=h)   # a new name: its first build
    assert r3["new_build"] is False and _row(member, r3["build"])["name"] == "Izzet Wizards"

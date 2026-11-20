"""The MTGA log's page half (plans/brew-import.md D56-D59): the three routes,
the deck page's "on MTGA" line, D58's bill and what Brew's model reads.

The parse and ingest underneath are `test_arenalog.py`'s; its synthetic-log
builders are reused here rather than written twice. Every shape is checked
against the MTGA section of webapp/src/lib/types.ts, read as text (no node on
the host), because the page was built against that file in parallel.
"""
import json
import re
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest

from decksmith import arenacards, arenalog as AL, auth, brew, db, edit as E, wildcards as W

assert "decksmith-test-" in str(db.CORPUS_PATH), (
    f"refusing to run against {db.CORPUS_PATH} -- conftest did not isolate the DB")

from fastapi.testclient import TestClient  # noqa: E402
from web import app as webapp  # noqa: E402
from web.app import app  # noqa: E402

from test_arenalog import (ACCT, MAIN_A, NAME, Log, add_deck, bo1, match,  # noqa: E402,F401
                           member, oids, parsed, resolver)
from test_brew import Script, _new, _turn, call_args, conn, engine, say  # noqa: E402,F401

TYPES = Path(__file__).resolve().parent.parent / "webapp" / "src" / "lib" / "types.ts"
OPP = [301, 302, 303, 304, 305]


def declared(block: str) -> set[str]:
    """Top-level keys types.ts declares for one type (test_web_brew's reading),
    plus the one-line types this section uses (`MtgaUnplaced`, `MtgaNamed`)."""
    src = TYPES.read_text()
    one = re.search(rf"^export type {block} = (?:\w+ & )?\{{(.*)\}}\s*$", src, re.M)
    if one:
        flat = one.group(1)
        while re.search(r"\{[^{}]*\}", flat):
            flat = re.sub(r"\{[^{}]*\}", "", flat)
        return set(re.findall(r"(?:^|;)\s*(\w+)\??:", flat))
    m = re.search(rf"export type {block} = (?:\w+ & )?\{{(.*?)\n\}}", src, re.S)
    assert m, f"{block} not found in types.ts"
    return set(re.findall(r"^  (\w+)\??:", m.group(1), re.M))


def grp_map(oids) -> dict[int, str]:
    """Arena ids for MAIN_A (60 cards) and an opponent's five, onto real cards
    no Historic tournament list holds, so nothing gets placed by accident."""
    o, _ = oids
    return {g: o[i] for i, g in enumerate(MAIN_A)} | {g: o[30 + i] for i, g in enumerate(OPP)}


def one_match(mid="M-1", won=True, **kw) -> list[tuple[str, str]]:
    log = Log()
    bo1(log, mid, MAIN_A, won=won, opp=OPP, **kw)
    return [("Player.log", log.text())]


# ===================================================================== upload

def test_an_upload_answers_the_contract_and_counts_once(member, oids):
    m = grp_map(oids)
    up = AL.upload(member, one_match(), resolve=resolver(m))
    assert set(up) == declared("MtgaUpload")
    assert (up["added"], up["already"], up["unfinished"]) == (1, 0, 0)
    assert up["record"] == {"won": 1, "lost": 0, "unknown": 0}
    assert up["matches"][0]["opponent"] == "Unplaced" and up["matches"][0]["deck"] is None
    assert set(up["unplaced"][0]) == declared("MtgaUnplaced")
    assert len(up["unplaced"][0]["cards"]) == 5 and not up["warnings"]
    assert set(up["inventory"] or {}) <= declared("MtgaInventory") | {"mythic", "rare",
                                                                     "uncommon", "common"}
    again = AL.upload(member, one_match(), resolve=resolver(m))
    assert (again["added"], again["already"]) == (0, 1)
    st = AL.status(member)
    assert set(st) == declared("MtgaStatus")
    assert st["matches"] == 1 and st["record"] == {"won": 1, "lost": 0}
    assert st["last"]["added"] == 0 and len(st["unplaced"]) == 1


def test_a_list_played_or_saved_is_offered_as_text_the_import_reads(member, oids):
    """D51: offered, never imported. The offer is a decklist `/api/import`
    takes as it is -- every card comes back -- and only a full list in a
    format this engine has: Alchemy has none, a 40-card list is not a deck."""
    m = grp_map(oids)
    log = Log()
    bo1(log, "M-1", MAIN_A, opp=OPP, deck=("DECK-A", "Deck A"))
    log.set_deck("DECK-Z", "Alchemy pile", MAIN_A, fmt="Alchemy")
    log.set_deck("DECK-S", "Draft deck", {101: 4, 102: 4, 103: 4, 104: 4, 105: 4,
                                         106: 4, 107: 4, 108: 4, 109: 4, 110: 4})
    up = AL.upload(member, [("Player.log", log.text())], resolve=resolver(m))
    assert [b["name"] for b in up["bring_in"]] == ["Deck A"]
    offer = up["bring_in"][0]
    assert offer["format"] == "historic" and offer["main"] == 60
    assert offer["text"].startswith("Deck\n4 ")
    got = E.import_text(member, "Brought in", "historic", offer["text"])
    assert got["cards"] == 60 and not got["unresolved"]
    # Once it is a deck here (D48), it is not offered again.
    again = AL.upload(member, [("Player.log", log.text())], resolve=resolver(m))
    assert again["bring_in"] == []


def test_warnings_are_sentences_a_player_can_act_on(member, oids):
    m = grp_map(oids)
    up = AL.upload(member, [("notes.txt", "my shopping list\neggs\n")])
    assert up["added"] == 0 and "doesn't look like an MTGA log" in up["warnings"][0]
    assert member.execute("SELECT COUNT(*) FROM arena_upload").fetchone()[0] == 0

    off = Log("DISABLED")
    off.set_deck("D", "x", MAIN_A)
    w = AL.upload(member, [("Player.log", off.text())], resolve=resolver(m))["warnings"]
    assert any("Detailed Logs (Plugin Support)" in x for x in w)
    on = Log("ENABLED")
    on.set_deck("D", "x", MAIN_A)
    w = AL.upload(member, [("Player.log", on.text())], resolve=resolver(m))["warnings"]
    assert any("holds no games" in x for x in w)

    # The marker said DISABLED and the games are there: no Detailed Logs advice
    # (Chris's first log), and a stray file among good ones is named.
    w = AL.upload(member, one_match("M-2") + [("notes.txt", "eggs")],
                  resolve=resolver(m))["warnings"]
    assert w == ["notes.txt doesn't look like an MTGA log, so it was left out."]

    late = Log()
    late.connect(MAIN_A)
    late.room("M-3", "MatchGameRoomStateType_Playing")
    late.state("M-3", turn=2)
    up = AL.upload(member, [("Player.log", late.text())], resolve=resolver(m))
    assert up["unfinished"] == 1 and any("still being played" in x for x in up["warnings"])


# ===================================================================== routes

@pytest.fixture
def players(monkeypatch, tmp_path, oids):
    """Two empty members. Card ids resolve through a fake `arena_card`: the
    test corpus is a copy of the live one, which has no migration 016 until
    its next ingest."""
    monkeypatch.setattr(db, "USERS_DIR", tmp_path)
    db.create_user("player")
    db.create_user("other")
    m = grp_map(oids)
    monkeypatch.setattr(arenacards, "lookup", lambda conn, ids: resolver(m)(ids))

    def client(name):
        c = TestClient(app)
        c.cookies.set("ws_session", auth.issue(name, auth.epoch(db.connect(name))))
        return c
    return SimpleNamespace(me=client("player"), other=client("other"), map=m)


def body(files):
    return {"files": [{"name": n, "text": t} for n, t in files]}


def test_the_upload_route_refuses_plainly_and_never_echoes_the_log(players, monkeypatch):
    me = players.me
    assert me.post("/api/mtga/log", json={}).status_code == 400
    assert me.post("/api/mtga/log", json={"files": []}).status_code == 400
    assert me.post("/api/mtga/log", json={"files": [{"name": "x", "text": 5}]}).status_code == 400
    monkeypatch.setattr(AL, "MAX_UPLOAD_FILES", 1)
    assert me.post("/api/mtga/log", json=body(one_match() * 2)).status_code == 413
    monkeypatch.setattr(AL, "MAX_UPLOAD_FILES", 40)
    monkeypatch.setattr(AL, "MAX_UPLOAD_CHARS", 100)
    r = me.post("/api/mtga/log", json=body(one_match()))
    assert r.status_code == 413 and "60 MB" in r.json()["detail"]
    monkeypatch.setattr(AL, "MAX_UPLOAD_CHARS", 60_000_000)

    r = me.post("/api/mtga/log", json=body(one_match()))
    assert r.status_code == 200 and set(r.json()) == declared("MtgaUpload")
    assert r.json()["added"] == 1
    # D50: no account id, no player name, no raw line comes back.
    assert ACCT not in r.text and NAME not in r.text and "Match to" not in r.text
    assert me.post("/api/mtga/log", json=body(one_match())).json()["added"] == 0


def test_status_and_naming_are_the_members_own(players, monkeypatch):
    me, other = players.me, players.other
    me.post("/api/mtga/log", json=body(one_match()))
    st = me.get("/api/mtga").json()
    assert set(st) == declared("MtgaStatus") and st["matches"] == 1
    assert other.get("/api/mtga").json()["matches"] == 0             # O7: per member
    fid = st["unplaced"][0]["field_id"]
    assert me.post(f"/api/mtga/opponent/{fid}", json={"name": "  "}).status_code == 400
    assert other.post(f"/api/mtga/opponent/{fid}", json={"name": "Goblins"}).status_code == 404
    assert me.post("/api/mtga/opponent/999999", json={"name": "Goblins"}).status_code == 404
    r = me.post(f"/api/mtga/opponent/{fid}", json={"name": "Goblins"})
    assert r.status_code == 200 and set(r.json()) == declared("MtgaNamed")
    assert r.json()["name"] == "Goblins"
    assert me.get("/api/mtga").json()["unplaced"] == []
    # Not behind the provider: reading a log costs no model call.
    monkeypatch.setattr(webapp.advisor, "available", lambda: False)
    assert me.get("/api/mtga").status_code == 200


# =================================================================== deck page

def test_the_deck_page_says_when_mtga_still_has_an_older_list(member, oids):
    """Live, 2026-10-16: deck 217 was applied on 10/14 and MTGA played its
    v5, "before applying" -- the one sentence `behind` exists for."""
    m = grp_map(oids)
    o, _ = oids
    played = {o[i]: 4 for i in range(15)}
    now = {k: v for k, v in played.items() if k != o[14]} | {o[16]: 4}
    did, (vid,) = add_deck(member, "Affinity", now,
                           versions=[("replace", "before applying Affinity (brew)", played)])
    assert AL.for_deck(member, did, resolve=resolver(m)) is None
    AL.ingest(member, parsed(match("M-1", MAIN_A, won=True, opp=OPP)), resolve=resolver(m))
    fd = AL.for_deck(member, did, resolve=resolver(m))
    assert set(fd) == declared("DeckMtga")
    assert (fd["matches"], fd["wins"], fd["win_rate"], fd["reliable"], fd["min_games"]) == \
           (1, 1, None, False, 25)
    assert fd["behind"]["label"] == "before applying Affinity (brew)"
    v = fd["versions"][0]
    assert set(v) == {"version_id", "current", "exact", "label", "at", "matches", "games",
                      "wins", "losses"}
    assert (v["version_id"], v["current"], v["exact"]) == (vid, False, True)
    r = fd["recent"][0]
    assert set(r) == declared("MtgaMatch")
    assert r["version_label"] == "before applying Affinity (brew)"
    assert r["opponent"] == "Unplaced" and len(r["opp_cards"]) == 5
    # Played as the list stands: no `behind`, and the version reads as current.
    did2, _ = add_deck(member, "Same", played)
    fd2 = AL.for_deck(member, did2, resolve=resolver(m))
    assert fd2 is None or fd2["behind"] is None


def test_the_deck_bundle_carries_mtga(players):
    """DeckBundle.mtga: null for a member with no log, and the key is there."""
    conn = db.connect("player")
    did = E.create_deck(conn, "Empty", "historic")
    conn.commit()
    b = players.me.get(f"/api/deck/{did}").json()
    assert "mtga" in b and b["mtga"] is None


# ======================================================================= D58

def _deck(conn, name, fmt, cards, *, is_brew=False, versions=()):
    did = conn.execute("INSERT INTO deck (name, format, created_at) VALUES (?,?,?)",
                       (name, fmt, "2026-10-01")).lastrowid
    conn.executemany("INSERT INTO deck_card (deck_id, oracle_id, zone, quantity) VALUES (?,?,?,?)",
                     [(did, o, "main", q) for o, q in cards.items()])
    if is_brew:
        conn.execute("INSERT INTO brew (deck_id, created_at, updated_at) VALUES (?,?,?)",
                     (did, "2026-10-01", "2026-10-01"))
    for reason, label, vcards in versions:
        conn.execute("INSERT INTO deck_version (deck_id, at, reason, label, cards) VALUES (?,?,?,?,?)",
                     (did, "2026-10-02", reason, label,
                      json.dumps([{"oracle_id": o, "zone": "main", "quantity": q}
                                  for o, q in vcards.items()])))
    conn.commit()
    return did


@pytest.fixture
def arena_cards(member):
    """Four real non-basic cards with an Arena printing, and an Island."""
    rows = [r[0] for r in member.execute(
        """SELECT DISTINCT p.oracle_id FROM corpus.printing p
             JOIN corpus.card c ON c.oracle_id = p.oracle_id
            WHERE p.games LIKE '%arena%' AND p.rarity IN ('rare', 'mythic')
              AND c.type_line NOT LIKE '%Basic%' AND c.type_line NOT LIKE '%Land%'
            ORDER BY p.oracle_id LIMIT 4""")]
    island = member.execute("SELECT oracle_id FROM corpus.card WHERE name='Island'").fetchone()[0]
    assert len(rows) == 4
    return rows, island


def test_the_bill_counts_what_the_player_is_known_to_own(member, arena_cards, monkeypatch):
    (x, y, z, w), island = arena_cards
    me = _deck(member, "The brew", "historic", {x: 4, y: 2, z: 4, island: 10}, is_brew=True)
    _deck(member, "Other historic", "historic", {x: 2})
    _deck(member, "Other modern", "modern", {x: 3})          # max, not 2 + 3
    _deck(member, "A standard deck", "standard", {y: 2})     # not a source (Chris)
    _deck(member, "Another brew", "historic", {z: 4}, is_brew=True)   # a draft, not owned
    # An Apply wrote z into this deck; its list before applying had none.
    _deck(member, "Applied", "historic", {z: 4, w: 4},
          versions=[("replace", "before applying The brew", {w: 4})])
    rarity = {o: r for o, (r, _) in W._arena(member, [x, y, z]).items()}

    b = W.bill(member, me)
    assert set(b) == declared("CraftBill")
    need = {c["name"]: c["need"] for c in b["cards"]}
    assert sorted(need.values()) == [1, 2, 4]                # x 4-3, y 2, z 4
    assert b["owned_copies"] == 3 and b["draft_copies"] == 10  # the Island is free
    assert all(set(c) == {"name", "rarity", "in_draft", "owned", "need"} for c in b["cards"])
    want = {"mythic": 0, "rare": 0, "uncommon": 0, "common": 0, "unknown": 0}
    for o, n in ((x, 1), (y, 2), (z, 4)):
        want[rarity[o] or "unknown"] += n
    assert b["to_craft"] == want and b["on_hand"] is None

    # A list MTGA PLAYED is proof: Arena does not start a match with a card
    # you do not own. Two copies of z were played.
    monkeypatch.setattr(arenacards, "lookup", lambda conn, ids: {900: z} if 900 in ids else {})
    member.execute("""INSERT INTO arena_match (match_id, games, deck_cards, opp_cards)
                      VALUES ('P-1', '[]', ?, '[]')""",
                   (json.dumps({"main": {"900": 2}, "side": {}}),))
    member.execute("""INSERT INTO arena_upload (at, files, inventory)
                      VALUES ('2026-10-16T15:34:08Z', '[]', ?)""",
                   (json.dumps({"wildcards": {"rare": 33, "mythic": 30, "uncommon": 1,
                                              "common": 2}, "gems": 450, "gold": 9,
                                "at": "2026-10-16T15:34:08Z"}),))
    member.commit()
    b = W.bill(member, me)
    assert sorted(c["need"] for c in b["cards"]) == [1, 2, 2]
    assert b["on_hand"]["rare"] == 33 and b["on_hand"]["at"].startswith("2026-10-16")


# ====================================================================== Brew

def test_the_field_groups_log_opponents_so_pasted_decks_stay(member):
    """30+ matches a week, one row each, would push every pasted or named deck
    out of the field's 30 inside a week."""
    card = {"oracle_id": "x", "name": "Goblin Warchief", "zone": "main", "quantity": 0}
    rows = ([("Goblins", "log", json.dumps([card]))] * 20 + [("Unplaced", "log", "[]")] * 15
            + [(f"Pasted {i}", "paste", "[]") for i in range(3)])
    member.executemany(
        """INSERT INTO field_deck (format, name, seen_at, source, complete, cards)
           VALUES ('historic', ?, '2026-10-16', ?, 0, ?)""", rows)
    member.commit()
    out = brew.field_lists(member, "historic")
    assert len([e for e in out if e["source"] == "paste"]) == 3
    logs = [e for e in out if e["source"] == "log"]
    assert [(e["name"], e["matches"]) for e in logs] == [("Goblins", 20), ("Unplaced", 15)]
    assert logs[0]["cards_seen"] == [{"name": "Goblin Warchief", "in": 20}]


def test_brew_tells_the_model_what_mtga_says(member, oids, monkeypatch):
    m = grp_map(oids)
    o, _ = oids
    monkeypatch.setattr(arenacards, "lookup", lambda conn, ids: resolver(m)(ids))
    played = {o[i]: 4 for i in range(15)}
    now = {k: v for k, v in played.items() if k != o[14]} | {o[16]: 4}
    orig, _ = add_deck(member, "Affinity", now,
                       versions=[("replace", "before applying Affinity (brew)", played)])
    bid, _ = add_deck(member, "Affinity (brew)", now)
    member.execute("INSERT INTO brew (deck_id, seed, created_at, updated_at) VALUES (?,?,?,?)",
                   (bid, json.dumps({"kind": "list", "deck_id": orig}), "2026-10-01",
                    "2026-10-01"))
    member.commit()
    assert not [x for x in brew._mtga_lines(member, bid, "historic") if "MTGA --" in x]
    AL.ingest(member, parsed(match("M-1", MAIN_A, won=True, opp=OPP)))
    text = "\n".join(brew._mtga_lines(member, bid, "historic"))
    assert "1 Historic match, won 1, lost 0" in text and "too few games" in text
    assert "(this build's original)" in text and "MTGA STILL HAS AN OLDER LIST" in text
    assert "UNPLACED opponents" in text and "add_to_field" in text
    assert "wildcards to craft this draft, at most" in text


def test_a_deck_named_in_a_turn_rematches_the_log(conn, engine, monkeypatch):
    """D56: "that was Goblins" said in Brew places the log's Goblins matches
    without being asked twice -- and a rematch that fails costs the turn
    nothing, because the filing has already landed."""
    calls = []
    monkeypatch.setattr(AL, "rematch", lambda c, **kw: calls.append(1) or {"decks": 0,
                                                                          "placed": 0})
    did = _new(conn)
    try:
        _turn(conn, did, "I keep seeing goblins", Script(
            "anthropic", [call_args("add_to_field", {"name": "Goblins"})], [say("Noted.")]))
        assert calls == [1]

        def boom(c, **kw):
            raise sqlite3.OperationalError("no such table: arena_card")
        monkeypatch.setattr(AL, "rematch", boom)
        _turn(conn, did, "and elves", Script(
            "anthropic", [call_args("add_to_field", {"name": "Elves"})], [say("Noted.")]))
        assert conn.execute("""SELECT COUNT(*) FROM field_deck WHERE brew_id=?
                                AND source='said'""", (did,)).fetchone()[0] == 2
    finally:
        conn.execute("DELETE FROM field_deck WHERE brew_id=?", (did,))
        conn.commit()


def test_a_rematch_never_trades_stored_cards_for_none(member, oids):
    """Until `arena_card` exists (migration 016 runs at the first ingest after
    a deploy) nothing resolves; a rematch then must keep what was filed."""
    m = grp_map(oids)
    AL.ingest(member, parsed(match("M-1", MAIN_A, opp=OPP)), resolve=resolver(m))
    before = member.execute("SELECT cards FROM field_deck WHERE source='log'").fetchone()[0]
    AL.rematch(member, resolve=lambda ids: {})
    assert member.execute("SELECT cards FROM field_deck WHERE source='log'").fetchone()[0] == before


def test_an_opponent_unreadable_at_upload_is_filed_once_its_cards_can_be_named(member, oids):
    m = grp_map(oids)
    AL.ingest(member, parsed(match("M-1", MAIN_A, opp=OPP)), resolve=lambda ids: {})
    assert member.execute("SELECT COUNT(*) FROM field_deck").fetchone()[0] == 0
    AL.rematch(member, resolve=resolver(m))
    row = member.execute("SELECT name, cards FROM field_deck WHERE source='log'").fetchone()
    assert row[0] == "Unplaced" and len(json.loads(row[1])) == 5
    assert member.execute("SELECT field_ref FROM arena_match").fetchone()[0] is not None


def test_ask_hears_the_decks_results_on_mtga(member, oids, monkeypatch):
    from decksmith import advisor
    m = grp_map(oids)
    monkeypatch.setattr(arenacards, "lookup", lambda conn, ids: resolver(m)(ids))
    o, _ = oids
    played = {o[i]: 4 for i in range(15)}
    did, _ = add_deck(member, "Affinity", played)
    assert "ON MTGA" not in advisor.deck_context(member, did)
    AL.ingest(member, parsed(match("M-1", MAIN_A, won=False, opp=OPP)), resolve=resolver(m))
    ctx = advisor.deck_context(member, did)
    assert "ON MTGA (the player's own uploaded logs): 1 match, won 0, lost 1" in ctx
    assert "too few games for a win rate" in ctx


def test_ask_and_brew_read_the_decks_checked_notes(member, oids, monkeypatch):
    """game-memory B5: a deck's checked notes go to Ask with its record, and to
    Brew for the brew AND its original (K2 a), each with the engine's count.
    Retired ones go in a block that says they did not hold (K1 c)."""
    from decksmith import advisor
    m = grp_map(oids)
    monkeypatch.setattr(arenacards, "lookup", lambda conn, ids: resolver(m)(ids))
    o, _ = oids
    played = {o[i]: 4 for i in range(15)}
    orig, _ = add_deck(member, "Affinity", played)
    bid, _ = add_deck(member, "Affinity (brew)", played)
    member.execute("INSERT INTO brew (deck_id, seed, created_at, updated_at) VALUES (?,?,?,?)",
                   (bid, json.dumps({"kind": "list", "deck_id": orig}), "2026-10-01",
                    "2026-10-01"))
    member.commit()
    AL.ingest(member, parsed(match("M-1", MAIN_A, won=False, opp=OPP)), resolve=resolver(m))
    assert "NOTES FROM THE PLAYER'S OWN GAMES" not in advisor.deck_context(member, orig)

    def note(claim, held, status="checked"):
        c = {"unit": "game", "games": 4, "units": 4, "held": held,
             "new": {"games": 0, "units": 0, "held": 0}}
        member.execute("""INSERT INTO arena_note (deck, at, match_id, game, claim, query, status,
                              count) VALUES (?,?,?,?,?,?,?,?)""",
                       (f"deck:{orig}", "2026-11-18T10:00:00Z", "M-1", 1, claim, "SELECT 1",
                        status, json.dumps(c)))
        member.commit()
    note("You lose the long games.", 3)
    note("You cast Portable Hole when you can.", 1)
    note("A note the checker turned down.", 4, status="rejected")

    ctx = advisor.deck_context(member, orig)
    assert '- hunch: "You lose the long games." -- held in 3 of 4 games.' in ctx
    assert ctx.index("NOTES THAT DID NOT HOLD") < ctx.index("Portable Hole")
    assert "checker turned down" not in ctx
    text = "\n".join(brew._mtga_lines(member, bid, "historic"))
    assert ('- hunch (from Affinity, this build\'s original): "You lose the long games."'
            in text)
    assert "checker turned down" not in text


def test_opponents_answer_their_contract_with_builds(players):
    """plans/opponents.md D1, D2, O3: the Match log's Opponents section and the
    naming step read one route. The second opponent showed the same cards, so
    naming the first placed it too; naming it again as a NEW build splits the
    name's record in two."""
    me, other = players.me, players.other
    me.post("/api/mtga/log", json=body(one_match("M-1", won=True)))
    st = me.get("/api/mtga").json()
    shown = st["unplaced"][0]["shown"]
    assert len(shown) == 5 and set(shown[0]) == declared("ShownCard")
    first = st["unplaced"][0]["field_id"]
    me.post(f"/api/mtga/opponent/{first}", json={"name": "Weenie White"})
    me.post("/api/mtga/log", json=body(one_match("M-2", won=False)))
    o = me.get("/api/mtga/opponents").json()
    assert set(o) == declared("MtgaOpponents")
    f = o["formats"][0]
    assert set(f) == declared("OpponentsFormat") and set(f["unnamed"]) == declared("OpponentTally")
    deck = f["decks"][0]
    assert set(deck) == declared("OpponentDeck") and set(deck["builds"][0]) == declared("OpponentBuild")
    assert (deck["name"], deck["faced"], deck["by"], len(deck["builds"])) == ("Weenie White", 2, "you", 1)
    log2 = [r for r in db.connect("player").execute(
        "SELECT id FROM field_deck WHERE source='log' ORDER BY id").fetchall()][1][0]
    bad = me.post(f"/api/mtga/opponent/{log2}", json={"name": "Weenie White", "build": "x"})
    assert bad.status_code == 400
    r = me.post(f"/api/mtga/opponent/{log2}",
                json={"name": "Weenie White", "build": "new", "label": "the Thune one"})
    assert r.status_code == 200 and set(r.json()) == declared("MtgaNamed") and r.json()["new_build"]
    deck = me.get("/api/mtga/opponents").json()["formats"][0]["decks"][0]
    assert [(b["label"], b["faced"], b["won"]) for b in deck["builds"]] == [
        (None, 1, 1), ("the Thune one", 1, 0)]
    assert other.get("/api/mtga/opponents").json() == {"formats": []}     # a member's own
    b = deck["builds"][1]["id"]
    assert me.post(f"/api/field/{b}/label", json={"label": 5}).status_code == 400
    assert me.post(f"/api/field/{b}/label", json={"label": "Thune"}).json()["build"] == "Thune"
    assert other.post(f"/api/field/{b}/label", json={"label": "x"}).status_code == 404
    assert me.post(f"/api/field/{b}/build-of", json={}).status_code == 400
    assert me.post(f"/api/field/{b}/own-deck", json={"name": "Mono White Aggro"}).json()["name"] \
        == "Mono White Aggro"
    assert me.post(f"/api/field/{b}/build-of", json={"name": "Weenie White"}).json()["builds"] == 2

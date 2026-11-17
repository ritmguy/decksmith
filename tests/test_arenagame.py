"""The game record (plans/game-memory.md B1): one Arena game, turn by turn.

The game here is SYNTHETIC, written in the message shapes of Chris's first
Detailed Logs session (2026-11-15/16), with each trap that session showed built
in: you sit in seat 2 behind a broadcast, a cast is followed by an auto-pass
with no fresh offer, a Thoughtseize shows their hand. One test reads that
session from `data/raw/arena/` (gitignored) and skips when it is absent.
"""
import copy
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_arenalog import ACCT, SECRETS, Log, member  # noqa: E402,F401

from decksmith import arenagame as G  # noqa: E402
from decksmith import arenalog as A  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SESSION = ROOT / "data" / "raw" / "arena" / "2026-11-15"

ME, THEM = 2, 1          # seat 2: the seat "first listed" gets wrong
MID = "MATCH-0001"
Z = {"hand1": (31, "ZoneType_Hand", THEM), "lib1": (32, "ZoneType_Library", THEM),
     "gy1": (33, "ZoneType_Graveyard", THEM), "hand2": (35, "ZoneType_Hand", ME),
     "lib2": (36, "ZoneType_Library", ME), "gy2": (37, "ZoneType_Graveyard", ME),
     "bf": (28, "ZoneType_Battlefield", None), "stack": (27, "ZoneType_Stack", None),
     "exile": (29, "ZoneType_Exile", None), "limbo": (30, "ZoneType_Limbo", None)}
LAND, BEAR, SHOCK, SEIZE, SORCERY = 101, 102, 103, 106, 107     # yours
THEIR_LAND, THEIR_BEAR, THEIR_A, THEIR_B = 901, 902, 903, 904
TYPES = {LAND: ["CardType_Land"], BEAR: ["CardType_Creature"], SHOCK: ["CardType_Instant"],
         SEIZE: ["CardType_Sorcery"], SORCERY: ["CardType_Sorcery"],
         THEIR_LAND: ["CardType_Land"], THEIR_BEAR: ["CardType_Creature"],
         THEIR_A: ["CardType_Creature"], THEIR_B: ["CardType_Creature"]}
DECK = {LAND: 24, BEAR: 12, SHOCK: 8, SEIZE: 8, SORCERY: 8}       # 60
ONE = [{"color": ["ManaColor_Generic"], "count": 1}]


def _d(key, v):
    kind = "valueString" if isinstance(v, str) else "valueInt32"
    return {"key": key, "type": "KeyValuePairValueType_x", kind: [v]}


class Table:
    """The game's zones, written out the way Arena sends them."""

    def __init__(self, log: Log):
        self.log, self.n = log, 5000
        self.ids = {k: [] for k in Z}
        self.objs: dict[int, dict] = {}
        self.turn, self.active, self.phase = 1, THEM, "Phase_Beginning"
        self.life = {ME: 20, THEM: 20}
        hand = [LAND, LAND, BEAR, SHOCK, SEIZE, SORCERY, LAND]
        for k, g in enumerate(hand):
            self._put("hand2", 1000 + k, g, ME)
        self.ids["lib2"] = list(range(1100, 1153))          # 53 hidden: 60 in all
        self.ids["hand1"] = list(range(2000, 2007))         # theirs, hidden
        self.ids["lib1"] = list(range(2100, 2153))

    def _put(self, zone, iid, grp, owner, **kw):
        self.ids[zone].append(iid)
        if grp is not None:
            self.objs[iid] = {"instanceId": iid, "grpId": grp, "type": "GameObjectType_Card",
                              "zoneId": Z[zone][0], "visibility": "Visibility_Public",
                              "ownerSeatId": owner, "controllerSeatId": owner,
                              "cardTypes": TYPES.get(grp, []), **kw}

    def zones(self):
        return [{"zoneId": zid, "type": t, "visibility": "Visibility_Public",
                 **({"ownerSeatId": o} if o else {}), "objectInstanceIds": list(self.ids[k])}
                for k, (zid, t, o) in Z.items()]

    def send(self, ann=(), *, full=False, over=None):
        gi = {"matchID": MID, "gameNumber": 1, "stage": "GameStage_Play",
              "matchWinCondition": "MatchWinCondition_SingleElimination"}
        if over:
            gi["stage"] = "GameStage_GameOver"
            gi["results"] = [{"scope": "MatchScope_Game", "result": "ResultType_WinLoss",
                              "winningTeamId": over, "reason": "ResultReason_Concede"}]
        self.log.gre({"type": "GREMessageType_GameStateMessage", "systemSeatIds": [ME],
                      "gameStateMessage": {
                          "type": "GameStateType_Full" if full else "GameStateType_Diff",
                          "gameInfo": gi, "zones": self.zones(),
                          "gameObjects": list(self.objs.values()),
                          "turnInfo": {"turnNumber": self.turn, "activePlayer": self.active,
                                       "phase": self.phase},
                          "players": [{"systemSeatNumber": s, "lifeTotal": v,
                                       "teamId": 1 if s == ME else 2}
                                      for s, v in self.life.items()],
                          "annotations": list(ann)}})

    def at(self, turn, active, phase):
        self.turn, self.active, self.phase = turn, active, phase
        self.send()

    def move(self, iid, src, dst, category, grp=None, owner=ME, **kw):
        """A card changing zones: a new instance id, ObjectIdChanged and the
        ZoneTransfer, as Arena does it. Returns the new id."""
        self.n += 1
        new = self.n
        self.ids[src].remove(iid)
        self.objs.pop(iid, None)
        self._put(dst, new, grp, owner, **kw)
        self.ids["limbo"].append(iid)
        self.send([{"id": self.n, "type": ["AnnotationType_ObjectIdChanged"],
                    "affectedIds": [iid], "details": [_d("orig_id", iid), _d("new_id", new)]},
                   {"id": self.n + 1, "type": ["AnnotationType_ZoneTransfer"],
                    "affectedIds": [new], "details": [_d("zone_src", Z[src][0]),
                                                      _d("zone_dest", Z[dst][0]),
                                                      _d("category", category)]}])
        return new

    def pay(self, land, spell):
        self.objs[land]["isTapped"] = True
        self.send([{"id": 1, "type": ["AnnotationType_ManaPaid"], "affectorId": land,
                    "affectedIds": [spell], "details": [_d("id", 1), _d("color", 1)]}])

    def offer(self, *casts):
        """casts: (instance id, payable)."""
        self.log.gre({"type": "GREMessageType_ActionsAvailableReq", "systemSeatIds": [ME],
                      "actionsAvailableReq": {"actions": [
                          {"actionType": "ActionType_Cast", "instanceId": i,
                           "grpId": self.objs[i]["grpId"], "manaCost": ONE,
                           **({"autoTapSolution": {"autoTapActions": [{"instanceId": 1}]}}
                              if payable else {})} for i, payable in casts]
                      + [{"actionType": "ActionType_Pass"}]}})

    def answer(self, payload):
        self.log._match_entry("ClientToGremessage", {
            "requestId": 9, "timestamp": "639277609626015070", "transactionId": "x",
            "clientToMatchServiceMessageType":
                "ClientToMatchServiceMessageType_ClientToGREMessage",
            "payload": json.dumps(payload)}, inbound=False)

    def chose(self, kind, grp, iid):
        self.answer({"type": "ClientMessageType_PerformActionResp", "performActionResp": {
            "actions": [{"actionType": kind, "grpId": grp, "instanceId": iid}]}})


def played_game() -> Log:
    """Five turns, them on the play; you concede on turn 5."""
    log = Log(detailed="ENABLED")
    log.secrets()
    log.set_deck("DECK-A", "Deck A", DECK)
    log.connect(DECK, seat=ME)
    log.room(MID, "MatchGameRoomStateType_Playing", me=ME)
    # Addressed to both seats, "first listed" is 1. You are 2.
    log.gre({"type": "GREMessageType_DieRollResultsResp", "systemSeatIds": [1, 2]})
    log.gre({"type": "GREMessageType_TimerStateMessage", "systemSeatIds": [1, 2],
             "timerStateMessage": {"seatId": 1, "timers": []}})
    t = Table(log)
    t.send(full=True)
    log.gre({"type": "GREMessageType_MulliganReq", "systemSeatIds": [ME],
             "mulliganReq": {"mulliganType": "MulliganType_London"}})
    t.answer({"type": "ClientMessageType_MulliganResp",
              "mulliganResp": {"decision": "MulliganOption_AcceptHand"}})
    hand = list(t.ids["hand2"])           # LAND LAND BEAR SHOCK SEIZE SORCERY LAND

    # T1, theirs: a land.
    t.at(1, THEM, "Phase_Main1")
    t.move(2000, "hand1", "bf", "PlayLand", THEIR_LAND, owner=THEM)

    # T2, yours: draw, land, the bear. The last offer comes BEFORE the cast
    # (Arena auto-passes after it), so the shock "payable" there is not unused:
    # the only land is tapped by the end.
    t.at(2, ME, "Phase_Beginning")
    t.move(1100, "lib2", "hand2", "Draw", LAND)
    t.at(2, ME, "Phase_Main1")
    land1 = t.move(hand[0], "hand2", "bf", "PlayLand", LAND)
    t.chose("ActionType_Play", LAND, hand[0])
    t.offer((hand[2], True), (hand[3], True))
    t.chose("ActionType_Cast", BEAR, hand[2])
    bear = t.move(hand[2], "hand2", "stack", "CastSpell", BEAR)
    t.pay(land1, bear)
    t.move(bear, "stack", "bf", "Resolve", BEAR)

    # T3, theirs: a hidden draw and a creature.
    t.objs[land1]["isTapped"] = False
    t.at(3, THEM, "Phase_Beginning")
    t.move(2100, "lib1", "hand1", "Draw", None, owner=THEM)
    t.at(3, THEM, "Phase_Main1")
    t.move(2001, "hand1", "stack", "CastSpell", THEIR_BEAR, owner=THEM)

    # T4, yours: Thoughtseize shows their hand, you take one; the sorcery is
    # still castable with a land up as you pass: unused. So is the shock (an
    # instant: the READER calls that held, not stuck).
    t.at(4, ME, "Phase_Beginning")
    t.move(1101, "lib2", "hand2", "Draw", SORCERY)
    t.at(4, ME, "Phase_Main1")
    land2 = t.move(hand[1], "hand2", "bf", "PlayLand", LAND)
    t.chose("ActionType_Play", LAND, hand[1])
    t.offer((hand[3], True), (hand[4], True), (hand[5], True))
    t.chose("ActionType_Cast", SEIZE, hand[4])
    seize = t.move(hand[4], "hand2", "stack", "CastSpell", SEIZE)
    t.pay(land2, seize)
    # Thoughtseize resolving: their hand's cards gain identities.
    t.objs[2002] = {"instanceId": 2002, "grpId": THEIR_A, "type": "GameObjectType_Card",
                    "zoneId": 31, "visibility": "Visibility_Public", "ownerSeatId": THEM,
                    "controllerSeatId": THEM, "cardTypes": ["CardType_Creature"]}
    t.objs[2003] = dict(t.objs[2002], instanceId=2003, grpId=THEIR_B)
    t.send()
    log.gre({"type": "GREMessageType_SelectNReq", "systemSeatIds": [ME],
             "selectNReq": {"context": "SelectionContext_Resolution", "ids": [2002, 2003]}})
    t.answer({"type": "ClientMessageType_SelectNResp", "selectNResp": {"ids": [2002]}})
    t.move(2002, "hand1", "gy1", "Discard", THEIR_A, owner=THEM)
    t.move(seize, "stack", "gy2", "Resolve", SEIZE)
    t.offer((hand[3], True), (hand[5], True))

    # T5, theirs: they hit you; you concede.
    t.at(5, THEM, "Phase_Combat")
    t.life[ME] = 17
    t.send()
    t.answer({"type": "ClientMessageType_ConcedeReq",
              "concedeReq": {"scope": "MatchScope_Game"}})
    t.send(over=2)
    log.room(MID, "MatchGameRoomStateType_MatchCompleted", me=ME, winner=2, games=[2])
    return log


def record(log: Log) -> dict:
    p = A.parse([("Player.log", log.text())])
    assert len(p["matches"]) == 1
    [g] = p["matches"][0]["records"]
    return g


def ev(r, **match):
    return [e for e in r["events"] if all(e.get(k) == v for k, v in match.items())]


# ===================================================================== parse

def test_a_game_is_recorded_turn_by_turn_and_every_check_holds():
    g = record(played_game())
    r = g["record"]
    assert r["complete"], {k: v for k, v in r["checks"].items() if not v[0]}
    assert g["won"] is False and r["on_play"] is False
    assert r["turns"] == 5 and [t["whose"] for t in r["turn_rows"]] == [
        "them", "you", "them", "you", "them"]
    assert (r["ended"], r["conceded"]) == ("concede", "you")
    assert (r["life_you"], r["life_them"]) == (17, 20)
    assert sorted(r["opening"]) == sorted([LAND, LAND, BEAR, SHOCK, SEIZE, SORCERY, LAND])
    assert r["keeps"] == ["accepthand"]
    t2 = r["turn_rows"][1]
    assert (t2["lands"], t2["lands_left"], t2["spent_you"]) == (0, 0, 1)
    assert sorted(t2["hand"]) == sorted([LAND, LAND, LAND, BEAR, SHOCK, SEIZE, SORCERY, LAND])
    assert r["turn_rows"][0]["hand"] is None            # their turn: no hand of yours
    assert [e["seq"] for e in r["events"]] == list(range(1, len(r["events"]) + 1))


def test_the_seat_is_the_one_a_message_is_addressed_to_alone():
    """Broadcasts to both seats came first; seat 2 still reads as you."""
    r = record(played_game())["record"]
    assert [(e["turn"], e["who"]) for e in ev(r, kind="land")] == [
        (1, "them"), (2, "you"), (4, "you")]
    assert [(e["turn"], e["who"], e["grp_id"]) for e in ev(r, kind="cast")] == [
        (2, "you", BEAR), (3, "them", THEIR_BEAR), (4, "you", SEIZE)]
    draws = ev(r, kind="draw")
    assert [(e["who"], e["grp_id"]) for e in draws] == [
        ("you", LAND), ("them", None), ("you", SORCERY)]


def test_unused_is_what_you_could_still_cast_as_you_passed():
    """Turn 2: the shock was payable at the last offer, but that offer came
    before the bear tapped the only land. Turn 4: a land is still up, so the
    sorcery and the shock are both unused; Thoughtseize was cast."""
    r = record(played_game())["record"]
    unused = [(e["turn"], e["grp_id"], e["mana"]) for e in ev(r, kind="unused")]
    assert unused == [(4, SHOCK, 1), (4, SORCERY, 1)]
    assert r["turn_rows"][3]["lands_left"] == 1


def test_their_hand_shown_and_the_card_you_took():
    r = record(played_game())["record"]
    assert sorted(e["grp_id"] for e in ev(r, kind="seen")) == [THEIR_A, THEIR_B]
    assert [(e["who"], e["grp_id"]) for e in ev(r, kind="took")] == [("you", THEIR_A)]
    assert [(e["who"], e["grp_id"], e["zone"]) for e in ev(r, kind="discard")] == [
        ("them", THEIR_A, "graveyard")]
    assert not ev(r, kind="resolve")                     # Resolve doubles every cast


def test_a_gap_marks_the_record_incomplete_rather_than_half_told():
    log = played_game()
    text = log.text().replace('"turnNumber": 3,', '"turnNumber": 33,', 1)
    p = A.parse([("Player.log", text)])
    r = p["matches"][0]["records"][0]["record"]
    assert not r["complete"] and not r["checks"]["turns run 1..N"][0]


def test_a_match_with_no_turns_has_no_record():
    """Detailed Logs off: the match is there, its play is not."""
    log = Log()
    log.connect(DECK, seat=ME)
    log.room(MID, "MatchGameRoomStateType_Playing", me=ME)
    log.room(MID, "MatchGameRoomStateType_MatchCompleted", me=ME, winner=1, games=[1])
    p = A.parse([("Player.log", log.text())])
    assert p["matches"][0]["records"] == []


def test_nothing_identifying_is_in_a_record():
    g = record(played_game())
    assert not [x for x in SECRETS if x in json.dumps(g)]


# ===================================================================== store

def test_ingest_stores_a_record_once_and_attaches_one_to_a_match_already_here(member):
    p = A.parse([("Player.log", played_game().text())])
    bare = copy.deepcopy(p)
    for m in bare["matches"]:
        m["records"] = []          # as a log uploaded before records existed
    first = A.ingest(member, bare, resolve=lambda ids: {})
    assert (first["new"], first["recorded"]) == (1, 0)
    again = A.ingest(member, p, resolve=lambda ids: {})
    assert (again["new"], again["already"], again["recorded"]) == (0, 1, 1)
    third = A.ingest(member, p, resolve=lambda ids: {})
    assert third["recorded"] == 0                        # never replaced
    row = member.execute("SELECT * FROM arena_game").fetchone()
    assert (row["match_id"], row["game"], row["won"], row["on_play"]) == (MID, 1, 0, 0)
    assert (row["ended"], row["conceded"], row["complete"], row["record"]) == (
        "concede", "you", 1, G.RECORD)
    assert member.execute("SELECT COUNT(*) FROM arena_turn").fetchone()[0] == 5
    kinds = dict(member.execute("SELECT kind, COUNT(*) FROM arena_event GROUP BY kind"))
    assert kinds["unused"] == 2 and kinds["took"] == 1 and kinds["seen"] == 2
    assert set(kinds) <= set(G.EVENT_KINDS)


def test_upload_reports_the_games_recorded(member):
    out = A.upload(member, [("Player.log", played_game().text())], resolve=lambda ids: {})
    assert out["added"] == 1 and out["recorded"] == 1
    assert not [w for w in out["warnings"] if "every turn" in w]


# ======================================================= Chris's real session

@pytest.mark.skipif(not (SESSION / "Player.log").exists(), reason="no 11/15 session here")
def test_chris_first_detailed_session_records_complete():
    """P1, 2026-11-16: 5 Historic Bo1 games, every check holding on all 27 of
    his turns; Thoughtseize and Inquisition took 5 cards from a shown hand."""
    files = [(p.name, p.read_text(encoding="utf-8", errors="replace"))
             for p in (SESSION / "Player.log", SESSION / "Player-prev.log") if p.exists()]
    p = A.parse(files)
    if len(p["matches"]) != 5:
        pytest.skip("data/raw/arena/2026-11-15 is no longer that session")
    recs = [g["record"] for m in p["matches"] for g in m["records"]]
    assert len(recs) == 5 and all(r["complete"] for r in recs)
    assert sum(1 for r in recs for t in r["turn_rows"] if t["whose"] == "you") == 27
    assert sum(len(ev(r, kind="took")) for r in recs) == 5
    assert [r["conceded"] for r in recs].count("you") == 4


# ======================================================== the Match log (B2)

@pytest.fixture
def players(monkeypatch, tmp_path):
    """Two members; the synthetic game's ids resolve to real cards, so the
    record's names and its held/stuck split come from the corpus."""
    from types import SimpleNamespace

    from fastapi.testclient import TestClient

    from decksmith import arenacards, auth, db
    from web.app import app
    c = db.connect_shared()
    try:
        named = {n: c.execute("SELECT oracle_id FROM corpus.card WHERE name=? AND retired_at IS NULL",
                              (n,)).fetchone()[0]
                 for n in ("Swamp", "Grizzly Bears", "Lightning Bolt", "Thoughtseize", "Duress",
                           "Forest", "Runeclaw Bear", "Llanowar Elves", "Elvish Mystic")}
    finally:
        c.close()
    grp = {LAND: named["Swamp"], BEAR: named["Grizzly Bears"], SHOCK: named["Lightning Bolt"],
           SEIZE: named["Thoughtseize"], SORCERY: named["Duress"], THEIR_LAND: named["Forest"],
           THEIR_BEAR: named["Runeclaw Bear"], THEIR_A: named["Llanowar Elves"],
           THEIR_B: named["Elvish Mystic"]}
    monkeypatch.setattr(db, "USERS_DIR", tmp_path)
    db.create_user("player")
    db.create_user("other")
    monkeypatch.setattr(arenacards, "lookup",
                        lambda conn, ids: {int(g): grp[int(g)] for g in ids if int(g) in grp})

    def client(name):
        cl = TestClient(app)
        cl.cookies.set("ws_session", auth.issue(name, auth.epoch(db.connect(name))))
        return cl
    return SimpleNamespace(me=client("player"), other=client("other"))


def test_the_match_log_answers_its_contract(players):
    from test_mtga import declared
    me = players.me
    assert me.get("/api/meta").json()["arena"] is False      # no log: no Match log in the nav
    up = me.post("/api/mtga/log", json={"files": [{"name": "Player.log",
                                                   "text": played_game().text()}]}).json()
    assert up["added"] == 1 and up["recorded"] == 1
    assert me.get("/api/meta").json()["arena"] is True
    assert players.other.get("/api/meta").json()["arena"] is False

    gs = me.get("/api/arena/games").json()
    assert set(gs) == declared("ArenaGames") and gs["recorded"] == 1
    [g] = gs["games"]
    assert set(g) == declared("ArenaGameHead")
    assert (g["won"], g["on_play"], g["ended"], g["conceded"], g["complete"]) == (
        False, False, "concede", "you", True)

    r = me.get(f"/api/arena/game/{MID}/1").json()
    assert set(r) == declared("ArenaGameHead") | declared("ArenaGame")
    t4 = r["turn_rows"][3]
    assert set(t4) == declared("ArenaTurn") and set(t4["events"][0]) == declared("ArenaEvent")
    kinds = {(e["kind"], e["card"]["name"]) for e in t4["events"] if e["card"]}
    # The split the page shows: an instant held with the mana up is a
    # choice; a sorcery left in hand with a land up is not.
    assert ("held", "Lightning Bolt") in kinds and ("stuck", "Duress") in kinds
    assert ("took", "Llanowar Elves") in kinds and ("seen", "Elvish Mystic") in kinds
    assert [c["name"] for c in r["opening"]].count("Swamp") == 3


def test_a_game_is_the_members_own(players):
    me, other = players.me, players.other
    me.post("/api/mtga/log", json={"files": [{"name": "Player.log", "text": played_game().text()}]})
    assert other.get(f"/api/arena/game/{MID}/1").status_code == 404
    assert other.get("/api/arena/games").json()["games"] == []
    assert me.get("/api/arena/game/NO-SUCH-MATCH/1").status_code == 404
    assert me.get("/api/arena/games?deck=999999").json()["games"] == []

"""The game record (plans/game-memory.md B1): one Arena game, turn by turn.

The game here is SYNTHETIC, written in the message shapes of Chris's first
Detailed Logs session (2026-11-15/16), with each trap that session showed built
in: you sit in seat 2 behind a broadcast, a cast is followed by an auto-pass
with no fresh offer, a Thoughtseize shows their hand. One test reads that
session from `data/raw/arena/` (gitignored) and skips when it is absent.
"""
import copy
import json
from collections import Counter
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

    def send(self, ann=(), *, full=False, over=None, persist=()):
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
                          "annotations": list(ann),
                          **({"persistentAnnotations": list(persist)} if persist else {})}})

    def at(self, turn, active, phase):
        self.turn, self.active, self.phase = turn, active, phase
        self.send()

    def move(self, iid, src, dst, category, grp=None, owner=ME, affector=None, **kw):
        """A card changing zones: a new instance id, ObjectIdChanged and the
        ZoneTransfer, as Arena does it. Returns the new id. `affector` is what
        moved it (a removal spell); `grp=None` sends no new object, as for a
        token that ceases, or a card going somewhere hidden."""
        self.n += 1
        new = self.n
        self.ids[src].remove(iid)
        self.objs.pop(iid, None)
        self._put(dst, new, grp, owner, **kw)
        self.ids["limbo"].append(iid)
        self.send([{"id": self.n, "type": ["AnnotationType_ObjectIdChanged"],
                    "affectedIds": [iid], "details": [_d("orig_id", iid), _d("new_id", new)]},
                   {"id": self.n + 1, "type": ["AnnotationType_ZoneTransfer"],
                    **({"affectorId": affector} if affector else {}),
                    "affectedIds": [new], "details": [_d("zone_src", Z[src][0]),
                                                      _d("zone_dest", Z[dst][0]),
                                                      _d("category", category)]}])
        return new

    def note(self, kind, affector, affected, **details):
        """One annotation: `note("DamageDealt", src, [ME], damage=3, type=1)`."""
        self.n += 1
        return {"id": self.n, "type": [f"AnnotationType_{kind}"],
                **({"affectorId": affector} if affector is not None else {}),
                "affectedIds": list(affected), "details": [_d(k, v) for k, v in details.items()]}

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
    their_bear = t.move(2001, "hand1", "stack", "CastSpell", THEIR_BEAR, owner=THEM)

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

    # T5, theirs: their bear attacks you and hits for 3; you concede. The hit
    # is a DamageDealt and a ModifiedLife, as Arena sends both (format 2's
    # "life adds up": every life change has its ModifiedLife).
    t.at(5, THEM, "Phase_Combat")
    t.objs[their_bear].update(attackState="AttackState_Attacking", attackInfo={"targetId": ME})
    t.life[ME] = 17
    t.send([t.note("DamageDealt", their_bear, [ME], damage=3, type=1, markDamage=1),
            t.note("ModifiedLife", their_bear, [ME], life=-3)])
    t.answer({"type": "ClientMessageType_ConcedeReq",
              "concedeReq": {"scope": "MatchScope_Game"}})
    t.send(over=2)
    log.room(MID, "MatchGameRoomStateType_MatchCompleted", me=ME, winner=2, games=[2])
    return log


# ---- Format 2 (B1b): combat, causes, a planeswalker, a token, life beyond damage.
WALKER, KILL, DRAIN, TOKEN = 108, 109, 110, 905
LOYALTY_UP = 5555                       # the walker's +1, an ability id no card list knows
TYPES.update({WALKER: ["CardType_Planeswalker"], KILL: ["CardType_Instant"],
              DRAIN: ["CardType_Enchantment"], TOKEN: ["CardType_Creature"]})
COMBAT_DECK = {LAND: 24, BEAR: 12, KILL: 8, DRAIN: 8, WALKER: 8}      # 60
COMBAT_HAND = [LAND, LAND, BEAR, KILL, DRAIN, WALKER, LAND]


def combat_game() -> Log:
    """Seven turns, them on the play, in the shapes P2 measured on 11/15:
    T3 they make two Elf Warrior tokens; T4 you kill their bear (TargetSpec in
    persistentAnnotations, sent twice as Arena repeats it) and your enchantment
    makes them lose 2; T5 both tokens attack, your bear blocks one and kills it
    (it ceases: no new object) while the other hits you; T6 your walker enters
    at 3 and uses +1; T7 a token attacks the walker, and you concede."""
    log = Log(detailed="ENABLED")
    log.secrets()
    log.set_deck("DECK-B", "Deck B", COMBAT_DECK)
    log.connect(COMBAT_DECK, seat=ME)
    log.room(MID, "MatchGameRoomStateType_Playing", me=ME)
    t = Table(log)
    for k, iid in enumerate(list(t.ids["hand2"])):
        t.objs[iid].update(grpId=COMBAT_HAND[k], cardTypes=TYPES[COMBAT_HAND[k]])
    t.send(full=True)
    hand = list(t.ids["hand2"])           # LAND LAND BEAR KILL DRAIN WALKER LAND

    t.at(1, THEM, "Phase_Main1")
    t.move(2000, "hand1", "bf", "PlayLand", THEIR_LAND, owner=THEM)

    t.at(2, ME, "Phase_Beginning")
    t.move(1100, "lib2", "hand2", "Draw", LAND)
    t.at(2, ME, "Phase_Main1")
    t.move(hand[0], "hand2", "bf", "PlayLand", LAND)
    bear = t.move(t.move(hand[2], "hand2", "stack", "CastSpell", BEAR), "stack", "bf", "Resolve", BEAR)

    t.at(3, THEM, "Phase_Main1")
    their_bear = t.move(t.move(2001, "hand1", "stack", "CastSpell", THEIR_BEAR, owner=THEM),
                        "stack", "bf", "Resolve", THEIR_BEAR, owner=THEM)
    toks = []
    for iid in (3001, 3002):
        t._put("bf", iid, TOKEN, THEM, type="GameObjectType_Token",
               subtypes=["SubType_Elf", "SubType_Warrior"])
        toks.append(iid)
    t.send([t.note("TokenCreated", their_bear, toks)])

    t.at(4, ME, "Phase_Beginning")
    t.move(1101, "lib2", "hand2", "Draw", LAND)
    t.at(4, ME, "Phase_Main1")
    t.move(hand[1], "hand2", "bf", "PlayLand", LAND)
    kill = t.move(hand[3], "hand2", "stack", "CastSpell", KILL)
    spec = t.note("TargetSpec", kill, [their_bear], abilityGrpId=0, index=1)
    t.send(persist=[spec])
    t.send(persist=[spec])                 # repeated while on the stack: read once
    t.move(their_bear, "bf", "gy1", "Destroy", THEIR_BEAR, owner=THEM, affector=kill)
    t.move(kill, "stack", "gy2", "Resolve", KILL)
    drain = t.move(t.move(hand[4], "hand2", "stack", "CastSpell", DRAIN), "stack", "bf", "Resolve", DRAIN)
    t.life[THEM] = 18
    t.send([t.note("ModifiedLife", drain, [THEM], life=-2)])

    t.at(5, THEM, "Phase_Combat")
    for iid in toks:
        t.objs[iid].update(attackState="AttackState_Attacking", attackInfo={"targetId": ME})
    t.objs[bear].update(blockState="BlockState_Blocking", blockInfo={"attackerIds": [toks[0]]})
    t.send()
    t.life[ME] = 19
    t.send([t.note("DamageDealt", toks[1], [ME], damage=1, type=1),
            t.note("DamageDealt", bear, [toks[0]], damage=2, type=1),
            t.note("DamageDealt", toks[0], [bear], damage=1, type=1),
            t.note("ModifiedLife", toks[1], [ME], life=-1)])
    t.move(toks[0], "bf", "gy1", "SBA_Damage", None, owner=THEM)       # the token ceases
    for iid in (toks[1], bear):
        for k in ("attackState", "attackInfo", "blockState", "blockInfo"):
            t.objs[iid].pop(k, None)
    t.send()

    t.at(6, ME, "Phase_Beginning")
    t.move(1102, "lib2", "hand2", "Draw", LAND)
    t.at(6, ME, "Phase_Main1")
    walker = t.move(t.move(hand[5], "hand2", "stack", "CastSpell", WALKER), "stack", "bf", "Resolve", WALKER)
    t.send([t.note("CounterAdded", walker, [walker], counter_type=7, transaction_amount=3)])
    t.objs[7001] = {"instanceId": 7001, "grpId": LOYALTY_UP, "type": "GameObjectType_Ability",
                    "zoneId": 27, "ownerSeatId": ME, "controllerSeatId": ME,
                    "objectSourceGrpId": WALKER, "parentId": walker}
    t.ids["stack"].append(7001)
    t.send([t.note("CounterAdded", 7001, [walker], counter_type=7, transaction_amount=1)])
    t.ids["stack"].remove(7001)
    t.objs.pop(7001)
    t.send()

    t.at(7, THEM, "Phase_Combat")
    t.objs[toks[1]].update(attackState="AttackState_Attacking", attackInfo={"targetId": walker})
    t.send()
    t.send([t.note("DamageDealt", toks[1], [walker], damage=1, type=1),
            t.note("CounterRemoved", toks[1], [walker], counter_type=7, transaction_amount=1)])
    t.answer({"type": "ClientMessageType_ConcedeReq", "concedeReq": {"scope": "MatchScope_Game"}})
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


def test_combat_is_in_the_record_with_its_targets_and_causes():
    """Format 2 (B1b, D27): who attacked what, who blocked whom, the damage and
    its source, a target read once, an activation, life lost beyond damage, and
    what removed each card. Every check holds, "life adds up" with them."""
    r = record(combat_game())["record"]
    assert r["record"] == G.RECORD >= 2
    assert r["complete"], {k: v for k, v in r["checks"].items() if not v[0]}
    assert r["checks"]["life adds up"][0]
    pick = lambda kind: [(e["turn"], e["who"], e["grp_id"], e.get("target_grp"),
                          e.get("target_who"), e.get("amount")) for e in ev(r, kind=kind)]
    assert pick("attack") == [(5, "them", TOKEN, None, "you", None),
                              (5, "them", TOKEN, None, "you", None),
                              (7, "them", TOKEN, WALKER, "you", None)]
    assert pick("block") == [(5, "you", BEAR, TOKEN, "them", None)]
    assert Counter(pick("combat_damage")) == Counter([
        (5, "them", TOKEN, None, "you", 1), (5, "you", BEAR, TOKEN, "them", 2),
        (5, "them", TOKEN, BEAR, "you", 1), (7, "them", TOKEN, WALKER, "you", 1)])
    assert pick("target") == [(4, "you", KILL, THEIR_BEAR, "them", None)]     # read once
    assert pick("activate") == [(6, "you", WALKER, None, None, 1)]   # not the entering +3
    # Their 2 from the enchantment is life beyond damage; your 1 from the token is not.
    assert pick("life") == [(4, "them", DRAIN, None, None, -2)]
    [destroy] = ev(r, kind="destroy")
    assert (destroy["grp_id"], destroy["cause_grp"]) == (THEIR_BEAR, KILL)
    [died] = ev(r, kind="died")
    # The token ceased with no new object: named through its old id, killed by the bear.
    assert (died["who"], died["grp_id"], died["cause_grp"]) == ("them", TOKEN, BEAR)
    assert r["tokens"] == {TOKEN: "Elf Warrior"}
    assert not [e for e in r["events"] if e["kind"] in ("land", "cast") and e.get("cause_grp")]


def test_the_board_is_read_as_each_turns_first_main_phase_begins():
    """Format 3 (D30, 2026-11-18): every permanent, both sides', once a turn.
    The first "What to try" on live ("when their board is light ... spend the
    mana") needed it, and a query rebuilding the battlefield from events is
    where a written query goes wrong. Turns 5 and 7 here never reach a main
    phase (combat, then a concession), so they have no board; turn 1 begins
    with nothing out, before their land drop."""
    r = record(combat_game())["record"]
    assert r["record"] == G.RECORD == 3
    assert r["complete"] and r["checks"]["board lands match"] == (True, "3 of 3 of your turns")
    by = {}
    for b in r["board"]:
        by.setdefault(b["turn"], []).append((b["who"], b["grp_id"], b["types"], b["token"]))
    assert sorted(by) == [2, 3, 4, 6]                       # 1 empty; 5 and 7 no main phase
    assert by[2] == [("them", THEIR_LAND, "Land", False)]
    assert by[4] == [("them", THEIR_LAND, "Land", False), ("you", LAND, "Land", False),
                     ("you", BEAR, "Creature", False), ("them", THEIR_BEAR, "Creature", False),
                     ("them", TOKEN, "Creature", True), ("them", TOKEN, "Creature", True)]
    # Turn 6: their bear destroyed, one token died in combat; your enchantment is out.
    assert Counter(by[6]) == Counter([
        ("them", THEIR_LAND, "Land", False), ("you", LAND, "Land", False),
        ("you", LAND, "Land", False), ("you", BEAR, "Creature", False),
        ("them", TOKEN, "Creature", True), ("you", DRAIN, "Enchantment", False)])
    assert [b["n"] for b in r["board"] if b["turn"] == 4] == [1, 2, 3, 4, 5, 6]


def test_a_permanents_stats_read_as_arena_sends_them():
    """Field names checked on the 11/15 log: `power`, `toughness` and `loyalty`
    are `{"value": n}` (Liliana entered as `{"value": 3}`), and Arena's JSON
    drops a zero, so `"power": {}` is a 0/x, while no key at all is a card with
    no such stat. Types read in type-line order whatever order Arena lists
    them; anything in the zone that is not a card or a token is not counted."""
    rec = G.Recorder(ME)
    objs = [
        {"instanceId": 1, "grpId": 11, "type": "GameObjectType_Card", "controllerSeatId": ME,
         "cardTypes": ["CardType_Creature", "CardType_Artifact"],
         "power": {}, "toughness": {"value": 4}},
        {"instanceId": 2, "grpId": 12, "type": "GameObjectType_Card", "controllerSeatId": THEM,
         "cardTypes": ["CardType_Planeswalker"], "loyalty": {"value": 3}},
        {"instanceId": 3, "grpId": 13, "type": "GameObjectType_Card", "controllerSeatId": ME,
         "cardTypes": ["CardType_Land"], "isTapped": True},
        {"instanceId": 4, "grpId": 14, "type": "GameObjectType_Token", "controllerSeatId": THEM,
         "cardTypes": ["CardType_Creature"], "subtypes": ["SubType_Elf", "SubType_Warrior"],
         "power": {"value": 1}, "toughness": {"value": 1}},
        {"instanceId": 5, "grpId": 18643, "type": "GameObjectType_Ability",
         "controllerSeatId": THEM, "objectSourceGrpId": 12},
    ]
    rec.state({"type": "GameStateType_Full",
               "zones": [{"zoneId": 28, "type": "ZoneType_Battlefield",
                          "objectInstanceIds": [1, 2, 3, 4, 5]}],
               "gameObjects": objs,
               "turnInfo": {"turnNumber": 1, "activePlayer": ME, "phase": "Phase_Main1"}})
    board = rec.T[1]["board"]
    assert [(b["who"], b["grp_id"], b["types"], b["power"], b["toughness"], b["loyalty"],
             b["tapped"], b["token"]) for b in board] == [
        ("you", 11, "Artifact Creature", 0, 4, None, False, False),
        ("them", 12, "Planeswalker", None, None, 3, False, False),
        ("you", 13, "Land", None, None, None, True, False),
        ("them", 14, "Creature", 1, 1, None, False, True)]
    # Read once a turn: a later message in the same main phase changes nothing.
    rec.state({"type": "GameStateType_Diff", "gameObjects": [{**objs[2], "isTapped": False}],
               "turnInfo": {"turnNumber": 1, "activePlayer": ME, "phase": "Phase_Main1"}})
    assert rec.T[1]["board"][2]["tapped"] is True


def test_life_that_does_not_add_up_marks_the_record_incomplete():
    text = combat_game().text().replace('"valueInt32": [-2]', '"valueInt32": [-5]', 1)
    p = A.parse([("Player.log", text)])
    r = p["matches"][0]["records"][0]["record"]
    assert not r["complete"] and not r["checks"]["life adds up"][0]


def test_the_board_is_stored_and_named_on_the_page(member):
    """`arena_board` holds one row a permanent a turn; the reader names each
    one like the rest of the record, tokens included. An older record never
    read the board, so its turns say None (unknown), never [] (empty)."""
    p = A.parse([("Player.log", combat_game().text())])
    A.ingest(member, p, resolve=lambda ids: {})
    assert member.execute("SELECT COUNT(*) FROM arena_board").fetchone()[0] == 16
    g = G.game(member, MID, 1, resolve=lambda ids: {})
    boards = {t["turn"]: t["board"] for t in g["turn_rows"]}
    assert boards[1] == [] and boards[5] == []
    toks = [b for b in boards[4] if b["token"]]
    assert [b["card"]["name"] for b in toks] == ["Elf Warrior token"] * 2
    assert toks[0]["who"] == "them" and toks[0]["types"] == "Creature"
    assert set(boards[4][0]) == {"who", "card", "types", "power", "toughness", "loyalty",
                                 "tapped", "token"}
    member.execute("UPDATE arena_game SET record = 2")
    g = G.game(member, MID, 1, resolve=lambda ids: {})
    assert all(t["board"] is None for t in g["turn_rows"])


def test_a_token_reads_by_its_name_on_the_page(member):
    p = A.parse([("Player.log", combat_game().text())])
    A.ingest(member, p, resolve=lambda ids: {})
    g = G.game(member, MID, 1, resolve=lambda ids: {})
    evs = [e for t in g["turn_rows"] for e in t["events"]]
    [died] = [e for e in evs if e["kind"] == "died"]
    assert died["card"] == {"name": "Elf Warrior token", "oracle_id": None}
    [block] = [e for e in evs if e["kind"] == "block"]
    assert block["target"]["name"] == "Elf Warrior token" and block["target_who"] == "them"
    assert {"target", "target_who", "amount", "cause"} <= set(block)


# ===================================================================== store

def test_a_newer_reading_replaces_an_older_record_but_never_the_current(member):
    """D28: the games whose logs are on disk get combat (and since D30, the
    board). A format-1 record of a match is replaced by a reading of the
    current format; a current record never is; a kept review stays (it was
    paid for)."""
    p = A.parse([("Player.log", combat_game().text())])
    old = copy.deepcopy(p)
    for m in old["matches"]:
        for g in m["records"]:
            g["record"]["record"] = 1
            for e in g["record"]["events"]:
                for k in ("target_grp", "target_who", "amount", "cause_grp"):
                    e.pop(k, None)
    A.ingest(member, old, resolve=lambda ids: {})
    assert member.execute("SELECT record FROM arena_game").fetchone()[0] == 1
    member.execute("INSERT INTO arena_review VALUES (?, 1, 'at', 'm', 'kept')", (MID,))
    assert MID not in G.stored(member)                     # an upload re-reads it
    again = A.ingest(member, p, resolve=lambda ids: {})
    assert again["recorded"] == 1
    assert member.execute("SELECT record FROM arena_game").fetchone()[0] == G.RECORD
    assert member.execute("SELECT COUNT(*) FROM arena_event WHERE cause_grp IS NOT NULL"
                          ).fetchone()[0] >= 2
    assert member.execute("SELECT text FROM arena_review").fetchone()[0] == "kept"
    assert MID in G.stored(member)
    assert A.ingest(member, p, resolve=lambda ids: {})["recorded"] == 0     # never replaced
    # A reading missing a game the record has does not replace it.
    assert G.store(member, MID, []) == 0


def test_an_older_member_file_gains_the_combat_columns(tmp_path):
    import re
    import sqlite3
    from decksmith import db
    old = db.USER_SCHEMA_PATH.read_text()
    old = re.sub(r"\n    (target_grp|target_who|amount|cause_grp|tokens) +[A-Z]+,", "", old)
    assert "cause_grp" not in old and "\n    tokens " not in old
    conn = sqlite3.connect(tmp_path / "old.sqlite")
    conn.executescript(old)
    db._migrate_user(conn)
    ev_cols = {r[1] for r in conn.execute("PRAGMA table_info(arena_event)")}
    assert {"target_grp", "target_who", "amount", "cause_grp"} <= ev_cols
    assert "tokens" in {r[1] for r in conn.execute("PRAGMA table_info(arena_game)")}
    db._migrate_user(conn)                                  # and again: idempotent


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


# ===================================================================== stats
# "How you're playing" (plans/game-memory.md B2b, D16-D21). Matches are
# written straight into a member file: what's under test is the counting.

def _stats_member(member):
    names = ("Swamp", "Fatal Push", "Path to Exile", "Pit of Offerings", "Hallowed Fountain")
    oid = {n: member.execute("SELECT oracle_id FROM corpus.card WHERE name=? AND retired_at IS NULL",
                             (n,)).fetchone()[0] for n in names}
    grp = {101: oid["Swamp"], 102: oid["Fatal Push"], 103: oid["Path to Exile"],
           104: oid["Pit of Offerings"], 105: oid["Hallowed Fountain"]}
    member.execute("INSERT INTO deck (id, name, format) VALUES (7, 'Affinity Here', 'historic')")
    return (lambda ids: {int(g): grp[int(g)] for g in ids if int(g) in grp})


def _match(conn, mid, at, won, *, deck_id=None, name="Affinity", main=None, on_play=False,
           turns=10, mulligans=0):
    games = [{"n": 1, "won": won, "on_play": on_play, "mulligans": mulligans, "turns": turns,
              "opp_cards": []}]
    conn.execute(
        """INSERT INTO arena_match (match_id, played_at, event, format, bo, won, games, deck_name,
               deck_cards, deck_id, opp_cards) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
        (mid, at, "Historic_Play", "historic", 1, None if won is None else int(won),
         json.dumps(games), name, json.dumps({"main": main or {"101": 20, "102": 4}, "side": {}}),
         deck_id, "[]"))


def test_stats_group_a_deck_by_what_it_is_not_its_name(member):
    """11/04: a match MTGA called "Historic Azorius Affinity", like deck 217's,
    was a different 60 with no deck link. By name it would have joined
    Affinity's record; it is its own deck."""
    resolve = _stats_member(member)
    for i, won in enumerate((True, True, False)):
        _match(member, f"A{i}", f"2026-11-0{i + 1}T10:00:00Z", won, deck_id=7)
    _match(member, "X", "2026-11-04T10:00:00Z", False, main={"103": 4, "101": 20})
    s = G.stats(member, resolve=resolve)
    by = {d["key"]: d for d in s["decks"]}
    assert set(by) == {"deck:7", "name:Affinity"}
    assert by["deck:7"]["label"] == "Affinity Here" and by["deck:7"]["matches"] == 3
    assert by["deck:7"]["record"] == {"won": 2, "lost": 1, "pct": 67}
    # The one-match list gets no button; the deck played last WITH one is picked.
    assert by["name:Affinity"]["matches"] < s["min_deck_matches"]
    assert s["pick"] == "deck:7" and s["all"]["matches"] == 4
    heads = G.games(member)["games"]
    assert {h["match_id"]: h["group"] for h in heads}["X"] == "name:Affinity"


def test_the_trend_runs_since_the_first_match_and_marks_a_new_list(member):
    """D21: win % after each match, and the cards that changed where the 60 did.
    A change on a match with no result marks the next point, not nothing."""
    resolve = _stats_member(member)
    base = {"101": 20, "102": 4, "104": 2}
    _match(member, "M1", "2026-11-01T10:00:00Z", True, deck_id=7, main=base)
    _match(member, "M2", "2026-11-02T10:00:00Z", False, deck_id=7, main=base)
    _match(member, "M3", "2026-11-03T10:00:00Z", None, deck_id=7,
           main={"101": 20, "102": 4, "104": 1, "105": 1})
    _match(member, "M4", "2026-11-04T10:00:00Z", True, deck_id=7,
           main={"101": 20, "102": 4, "104": 1, "105": 1})
    d = next(x for x in G.stats(member, resolve=resolve)["decks"] if x["key"] == "deck:7")
    assert [(t["won_so_far"], t["lost_so_far"], t["pct"]) for t in d["trend"]] == [
        (1, 0, 100), (1, 1, 50), (2, 1, 67)]
    assert [t["change"] for t in d["trend"]] == [
        None, None, ["+1 Hallowed Fountain", "−1 Pit of Offerings"]]
    assert d["record"] == {"won": 2, "lost": 1, "pct": 67} and d["matches"] == 4
    assert [g["won"] for g in d["last10"]] == [True, False, None, True]


def test_stats_answer_their_contract_and_count_the_record(players):
    from test_mtga import declared
    me = players.me
    assert me.get("/api/arena/stats").json()["all"] is None
    me.post("/api/mtga/log", json={"files": [{"name": "Player.log", "text": played_game().text()}]})
    s = me.get("/api/arena/stats").json()
    assert set(s) == declared("ArenaStats")
    [d] = s["decks"]
    assert set(d) == declared("ArenaDeckStats") and s["pick"] == "*"   # one match: no button
    assert set(d["record"]) == declared("ArenaWL")
    assert set(d["trend"][0]) == declared("ArenaTrendPoint")
    assert (d["record"]["won"], d["record"]["lost"], d["draw"]["games"], d["play"]["games"]) == (0, 1, 1, 0)
    # The synthetic game's split (see the contract test above): Duress stuck,
    # Lightning Bolt held, Llanowar Elves taken from their hand.
    c = d["counts"]
    game = f"{MID}:1"
    assert (c["stuck"]["count"], c["stuck"]["games"]) == (1, [game])
    assert (c["held"]["count"], c["held"]["games"]) == (1, [game])
    assert [p["card"]["name"] for p in c["took"]["picks"]] == ["Llanowar Elves"]
    assert d["ends"][0]["game"] == game and d["ends"][0]["conceded"] == "you"
    assert players.other.get("/api/arena/stats").json()["all"] is None

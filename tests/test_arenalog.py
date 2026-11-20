"""The Arena log parser and ingest (plans/brew-import.md B; D50, D55-D57).

Every log here is SYNTHETIC, built line by line in the shapes Chris's first
real `Player.log` used (2026-10-16): no real account, name or match is in this
file. The one test on his real log reads it from `data/raw/arena/` (gitignored)
and skips when it is absent; it asserts what the probe measured, and pulls the
secrets it must not leak out of the file at run time rather than writing them
down here.
"""
import json
import re
import sqlite3
from collections import Counter, defaultdict
from pathlib import Path

import pytest

from decksmith import arenalog as A
from decksmith import db

ROOT = Path(__file__).resolve().parent.parent
REAL = ROOT / "data" / "raw" / "arena"

# Sentinels: none of these may survive parse or ingest (D50).
ACCT = "SENTINELACCOUNTID0000000001"
OPP_ACCT = "SENTINELOPPONENTID00000002"
NAME, OPP_NAME = "SentinelMe#4321", "SentinelThem#9876"
TOKEN, SESSION, OPP_SESSION = "SENTINELTOKENVALUE", "SENTINELSESSION1", "SENTINELSESSION2"
OS_USER = "sentineluser"
SECRETS = (ACCT, OPP_ACCT, NAME, OPP_NAME, "SentinelMe", "SentinelThem", TOKEN, SESSION,
           OPP_SESSION, OS_USER, "/Users/")

T0 = 1792164161000      # 2026-10-16T15:22:41Z, epoch ms as Arena writes it


def card(grp, owner, kind="GameObjectType_Card", **kw):
    return {"instanceId": grp * 10 + owner, "grpId": grp, "type": kind, "ownerSeatId": owner,
            "controllerSeatId": owner, "visibility": "Visibility_Public", **kw}


class Log:
    """A Player.log written the way Arena writes one."""

    def __init__(self, detailed="DISABLED"):
        self.lines = [f"Mono path[0] = '/Users/{OS_USER}/Library/Application Support/x'",
                      f"DETAILED LOGS: {detailed}"]
        self.t = T0

    def raw(self, *lines):
        self.lines += lines

    def _hdr(self, tail=""):
        return f"[UnityCrossThreadLogger]10/16/2026 11:22:41 AM{tail}"

    def _match_entry(self, kind, obj, pretty=False, inbound=True):
        route = f"Match to {ACCT}: {kind}" if inbound else f"{ACCT} to Match: {kind}"
        self.raw(self._hdr(f": {route}"), json.dumps(obj, indent=2 if pretty else None))

    def secrets(self):
        self.raw(f"[UnityCrossThreadLogger]Updated account. DisplayName:{NAME}, "
                 f"AccountID:{ACCT}, Token:{TOKEN}")
        self._match_entry("AuthenticateResponse", {
            "transactionId": "a", "requestId": 1, "timestamp": "639277609603712128",
            "authenticateResponse": {"clientId": ACCT, "sessionId": SESSION,
                                     "screenName": NAME}})

    def gre(self, *msgs):
        self.t += 1000
        self._match_entry("GreToClientEvent", {
            "transactionId": "t", "requestId": 2, "timestamp": str(self.t),
            "greToClientEvent": {"greToClientMessages": list(msgs)}})

    def connect(self, main, side=None, seat=1):
        flat = [g for g, q in main.items() for _ in range(q)]
        dm = {"deckCards": flat}
        if side:
            dm["sideboardCards"] = [g for g, q in side.items() for _ in range(q)]
        self.gre({"type": "GREMessageType_ConnectResp", "systemSeatIds": [seat], "msgId": 1,
                  "connectResp": {"status": "ConnectionStatus_Success", "deckMessage": dm}})

    def room(self, mid, state, *, me=1, winner=None, event="Historic_Play", games=()):
        players = [{"userId": ACCT, "playerName": NAME, "systemSeatId": me, "teamId": 1,
                    "eventId": event, "courseId": "COURSE-1", "sessionId": SESSION},
                   {"userId": OPP_ACCT, "playerName": OPP_NAME, "systemSeatId": 3 - me,
                    "teamId": 2, "eventId": event, "sessionId": OPP_SESSION}]
        gri = {"gameRoomConfig": {"reservedPlayers": players, "matchId": mid},
               "stateType": state}
        if winner is not None:
            gri["finalMatchResult"] = {"matchId": mid, "resultList": [
                *({"scope": "MatchScope_Game", "winningTeamId": w} for w in games),
                {"scope": "MatchScope_Match", "result": "ResultType_WinLoss",
                 "winningTeamId": winner}]}
        else:
            gri["players"] = [{"playerName": NAME, "userId": ACCT, "systemSeatId": me,
                               "teamId": 1}]
        self.t += 1000
        self._match_entry("MatchGameRoomStateChangedEvent", {
            "transactionId": "t", "requestId": 2, "timestamp": str(self.t),
            "matchGameRoomStateChangedEvent": {"gameRoomInfo": gri}})

    def state(self, mid, *, game=1, turn=1, active=1, seat=1, objects=(), mulligans=0,
              winner_team=None, bo3=False):
        gi = {"matchID": mid, "gameNumber": game,
              "stage": "GameStage_GameOver" if winner_team else "GameStage_Play",
              "matchWinCondition": ("MatchWinCondition_Best2of3" if bo3
                                    else "MatchWinCondition_SingleElimination")}
        if winner_team:
            gi["results"] = [{"scope": "MatchScope_Game", "result": "ResultType_WinLoss",
                              "winningTeamId": winner_team}]
        self.gre({"type": "GREMessageType_GameStateMessage", "systemSeatIds": [seat],
                  "msgId": 5, "gameStateId": 5, "gameStateMessage": {
                      "type": "GameStateType_Full", "gameInfo": gi,
                      "turnInfo": {"turnNumber": turn, "activePlayer": active},
                      "players": [{"systemSeatNumber": seat, "mulliganCount": mulligans}],
                      "gameObjects": list(objects)}})

    def request(self, name, body):
        self.raw(f"[UnityCrossThreadLogger]==> {name} "
                 + json.dumps({"id": "req-1", "request": json.dumps(body)}))

    def response(self, name, body):
        self.raw(self._hdr(), f"<== {name}(req-1)", json.dumps(body),
                 "UnityEngine.DebugLogHandler:Internal_Log(LogType, LogOption, String, Object)")

    def set_deck(self, deck_id, name, main, *, fmt="Historic", event="Historic_Play",
                 label="EventSetDeckV3"):
        summary = {"DeckId": deck_id, "Name": name,
                   "Attributes": [{"name": "Format", "value": fmt}]}
        deck = {"MainDeck": [{"cardId": g, "quantity": q} for g, q in main.items()],
                "Sideboard": []}
        self.request(label, {"EventName": event, "Summary": summary, "Deck": deck})
        self.response(label, {"CourseId": "COURSE-1", "InternalEventName": event,
                              "CourseDeckSummary": summary, "CourseDeck": deck})

    def start_hook(self, rares=33, mythics=30, decks=3):
        self.response("StartHook", {
            "InventoryInfo": {"Gems": 450, "Gold": 19880, "WildCardCommons": 1068,
                              "WildCardUnCommons": 1342, "WildCardRares": rares,
                              "WildCardMythics": mythics},
            "DeckSummaries": [{"DeckIdInternal": f"S{i}", "Name": f"Deck {i}",
                               "Attributes": [{"name": "Format", "value": "Historic"}]}
                              for i in range(decks)]})

    def submit(self, main, side, as_string=False):
        payload = {"type": "ClientMessageType_SubmitDeckResp", "submitDeckResp": {"deck": {
            "deckCards": [g for g, q in main.items() for _ in range(q)],
            "sideboardCards": [g for g, q in side.items() for _ in range(q)]}}}
        self._match_entry("ClientToGremessage", {
            "requestId": 9,
            "clientToMatchServiceMessageType": "ClientToMatchServiceMessageType_ClientToGREMessage",
            "timestamp": "639277609626015070", "transactionId": "x",
            "payload": json.dumps(payload) if as_string else payload},
            pretty=True, inbound=False)

    def text(self):
        return "\n".join(self.lines) + "\n"


MAIN_A = {101: 4, 102: 4, 103: 4, 104: 4, 105: 4, 106: 4, 107: 4, 108: 4, 109: 4, 110: 4,
          111: 4, 112: 4, 113: 4, 114: 4, 115: 4}                  # 60
MAIN_B = {201: 4, 202: 4, 203: 4, 204: 4, 205: 4, 206: 4, 207: 4, 208: 4, 209: 4, 210: 4,
          211: 4, 212: 4, 213: 4, 214: 4, 215: 4}


def bo1(log, mid, main, *, won=True, opp=(), me=1, deck=("DECK-A", "Deck A"), connect=True,
        play=True):
    """One Bo1 match, with the ConnectResp BEFORE the room event (as measured)."""
    log.set_deck(deck[0], deck[1], main)
    if connect:
        log.connect(main, seat=me)
    log.room(mid, "MatchGameRoomStateType_Playing", me=me)
    log.state(mid, turn=1, active=me if play else 3 - me, seat=me, mulligans=1)
    log.state(mid, turn=4, active=me, seat=me, objects=[card(g, 3 - me) for g in opp])
    team = 1 if won else 2
    log.state(mid, turn=5, seat=me, winner_team=team)
    log.room(mid, "MatchGameRoomStateType_MatchCompleted", me=me, winner=team, games=[team])


def parse(*logs):
    names = ["Player.log", "Player-prev.log"]
    return A.parse([(names[i] if i < 2 else f"UTC_Log - {i}.log", l.text())
                    for i, l in enumerate(logs)])


# ===================================================================== parse

def test_a_bo1_win_reads_fully():
    log = Log()
    log.start_hook()
    bo1(log, "M1", MAIN_A, opp=[901, 902])
    p = parse(log)
    [m] = p["matches"]
    assert m["match_id"] == "M1" and m["bo"] == 1 and m["won"] is True
    assert m["event"] == "Historic_Play" and m["format"] == "historic"
    assert m["deck_name"] == "Deck A" and sum(m["deck"]["main"].values()) == 60
    assert m["played_at"] == "2026-10-16T15:22:43Z"         # from the JSON, not the header
    [g] = m["games"]
    assert g == {"n": 1, "won": True, "on_play": True, "mulligans": 1, "turns": 5,
                 "opp_cards": [901, 902]}
    assert m["opp_cards"] == [901, 902]
    assert p["inventory"]["wildcards"] == {"common": 1068, "uncommon": 1342, "rare": 33,
                                           "mythic": 30}
    assert p["library"] == {"Historic": 3}
    assert p["incomplete"] == [] and p["unparsed"] == {}


def test_the_deck_arriving_before_its_match_goes_to_that_match():
    """MEASURED 2026-10-16: ConnectResp lands ~1 s before the room event, and
    the first probe pinned every deck onto the previous match."""
    log = Log()
    bo1(log, "M1", MAIN_A, deck=("DECK-A", "Deck A"))
    bo1(log, "M2", MAIN_B, deck=("DECK-B", "Deck B"), won=False)
    m1, m2 = parse(log)["matches"]
    assert set(m1["deck"]["main"]) == set(MAIN_A) and m1["deck_name"] == "Deck A"
    assert set(m2["deck"]["main"]) == set(MAIN_B) and m2["deck_name"] == "Deck B"
    assert (m1["won"], m2["won"]) == (True, False)


def test_a_reconnect_does_not_invent_a_game():
    log = Log()
    log.set_deck("DECK-A", "Deck A", MAIN_A)
    log.connect(MAIN_A)
    log.room("M1", "MatchGameRoomStateType_Playing")
    log.state("M1", turn=3)
    log.connect(MAIN_A)                                  # reconnect mid-game
    log.state("M1", turn=5, winner_team=1)
    log.room("M1", "MatchGameRoomStateType_MatchCompleted", winner=1, games=[1])
    [m] = parse(log)["matches"]
    assert [g["n"] for g in m["games"]] == [1] and m["bo"] == 1


def test_bo3_reads_three_games_sideboarding_and_a_seat_change():
    side = {301: 3, 302: 2}
    boarded = {**MAIN_A, 101: 1, 301: 3}
    log = Log()
    log.set_deck("DECK-A", "Deck A", MAIN_A, fmt="TraditionalHistoric",
                 event="Traditional_Historic_Ladder")
    log.connect(MAIN_A, side, seat=1)
    log.room("M3", "MatchGameRoomStateType_Playing", event="Traditional_Historic_Ladder")
    log.state("M3", game=1, turn=1, active=2, seat=1, bo3=True)
    log.state("M3", game=1, turn=6, seat=1, objects=[card(901, 2), card(102, 1)], bo3=True)
    log.state("M3", game=1, turn=7, seat=1, winner_team=2, bo3=True)
    log.submit(boarded, side)
    # Game 2: the local seat is now 2. Cards owned by seat 1 are THEIRS.
    log.state("M3", game=2, turn=1, active=2, seat=2, objects=[card(902, 1), card(103, 2)],
              bo3=True)
    log.state("M3", game=2, turn=9, seat=2, winner_team=1, bo3=True)
    log.submit(MAIN_A, side, as_string=True)
    log.state("M3", game=3, turn=1, active=1, seat=1, bo3=True)
    log.state("M3", game=3, turn=8, seat=1, winner_team=1, bo3=True)
    log.room("M3", "MatchGameRoomStateType_MatchCompleted", winner=1, games=[2, 1, 1],
             event="Traditional_Historic_Ladder")
    [m] = parse(log)["matches"]
    assert m["bo"] == 3 and m["won"] is True and m["format"] == "historic"
    assert [(g["n"], g["won"], g["on_play"]) for g in m["games"]] == [
        (1, False, False), (2, True, True), (3, True, True)]
    assert m["games"][1]["deck"]["main"][301] == 3 and m["games"][1]["deck"]["main"][101] == 1
    assert sum(m["deck"]["side"].values()) == 5
    assert m["opp_cards"] == [901, 902]


def test_a_match_in_two_files_is_skipped_not_merged():
    log = Log()
    bo1(log, "M1", MAIN_A)
    p = parse(log, log)                     # Player.log and Player-prev.log hold it
    assert len(p["matches"]) == 1 and p["skipped"] == 1
    assert [g["n"] for g in p["matches"][0]["games"]] == [1]


def test_only_what_the_opponent_showed_counts():
    log = Log()
    objs = [card(901, 2),                                         # theirs
            card(902, 2, "GameObjectType_RevealedCard"),          # shown from hand
            card(903, 2, "GameObjectType_Token"),
            card(904, 2, isFacedown=True),
            card(3, 2),                                           # face-down placeholder
            card(905, 2, visibility="Visibility_Private"),
            card(906, 2, "GameObjectType_MDFCBack"),
            card(907, 2, "GameObjectType_Ability"),
            card(101, 1),                                         # mine
            card(908, 2, overlayGrpId=909)]                       # overlay wins
    log.set_deck("DECK-A", "Deck A", MAIN_A)
    log.connect(MAIN_A)
    log.room("M1", "MatchGameRoomStateType_Playing")
    log.state("M1", turn=2, objects=objs)
    log.state("M1", turn=3, winner_team=1)
    log.room("M1", "MatchGameRoomStateType_MatchCompleted", winner=1, games=[1])
    [m] = parse(log)["matches"]
    assert m["opp_cards"] == [901, 902, 909]


def test_the_marker_says_disabled_but_the_game_data_is_trusted():
    log = Log(detailed="DISABLED")
    bo1(log, "M1", MAIN_A)
    p = parse(log)
    assert p["files"][0]["detailed"] is False and p["files"][0]["game_states"] == 3
    assert len(p["matches"]) == 1


def test_summarized_messages_old_labels_and_unfinished_matches_are_tolerated():
    log = Log()
    log.set_deck("DECK-A", "Deck A", MAIN_A, label="Event_SetDeck")    # pre-2025 label
    log.connect(MAIN_A)
    log.room("M1", "MatchGameRoomStateType_Playing")
    log.raw(log._hdr(f": Match to {ACCT}: GreToClientEvent"),
            "[Message summarized because one or more GameStateMessages exceeded the "
            "50 GameObject or 50 Annotation limit.]")
    log.gre({"type": "GREMessageType_GameStateMessage", "systemSeatIds": [1],
             "gameStateMessage": "[Message summarized]"})
    log.state("M1", turn=4, winner_team=1)
    log.room("M1", "MatchGameRoomStateType_MatchCompleted", winner=1, games=[1])
    bo1(log, "M2", MAIN_A)
    log.connect(MAIN_B)
    log.room("M3", "MatchGameRoomStateType_Playing")                 # the log ends here
    log.state("M3", turn=2)
    p = parse(log)
    assert [m["match_id"] for m in p["matches"]] == ["M1", "M2"]
    assert p["matches"][0]["deck_name"] == "Deck A"
    assert [i["match_id"] for i in p["incomplete"]] == ["M3"]
    assert p["files"][0]["summarized"] == 2 and p["unparsed"] == {}


def test_nothing_identifying_leaves_parse():
    log = Log()
    log.secrets()
    log.start_hook()
    bo1(log, "M1", MAIN_A, opp=[901])
    p = parse(log)
    s = json.dumps(p)
    assert not [x for x in SECRETS if x in s]
    assert p["account"] and len(p["account"]) == 12 and p["accounts"] == 1
    assert p["matches"][0]["won"] is True             # the account still told us who "you" are


@pytest.mark.parametrize("deck_format, event, want", [
    ("Historic", None, "historic"), ("TraditionalHistoric", None, "historic"),
    ("Standard", None, "standard"), ("TraditionalStandard", None, "standard"),
    ("Alchemy", "Alchemy_Play", None), ("TraditionalExplorer", None, None),
    ("HistoricBrawl", None, None), (None, "Historic_Play", "historic"),
    (None, "HistoricBrawl_Play", None), (None, "Ladder", None)])
def test_arena_formats_map_only_onto_formats_this_engine_has(deck_format, event, want):
    assert A.arena_format(deck_format, event) == want


def test_timestamps_epoch_ms_and_dotnet_ticks():
    assert A._when("1792164161145") == "2026-10-16T15:22:41Z"
    assert A._when("639277609603712128").startswith("2026-10-16T15:")
    assert A._when(None) is None and A._when("12") is None


# ==================================================================== ingest

@pytest.fixture
def member(tmp_path):
    """A fresh member file with the (test copy of the) corpus attached."""
    conn = db._tune(sqlite3.connect(tmp_path / "member.sqlite"))
    conn.executescript(db.USER_SCHEMA_PATH.read_text())
    db._migrate_user(conn)
    conn.execute("ATTACH DATABASE ? AS corpus", (f"file:{db.CORPUS_PATH}?mode=ro",))
    yield conn
    conn.close()


@pytest.fixture(scope="module")
def oids():
    """Real non-basic oracle ids from the corpus, absent from every Historic
    tournament list (so a placement test controls what matches)."""
    c = db.connect_shared()
    try:
        held = {r[0] for r in c.execute(
            """SELECT c.oracle_id FROM corpus.meta_deck_card c
               JOIN corpus.meta_deck d ON d.id = c.deck_id
               JOIN corpus.meta_event e ON e.id = d.event_id
               WHERE e.format = 'historic' AND c.oracle_id IS NOT NULL""")}
        rows = [r[0] for r in c.execute(
            """SELECT oracle_id FROM corpus.card
               WHERE type_line NOT LIKE '%Basic%' AND type_line LIKE '%Creature%'
               ORDER BY oracle_id LIMIT 400""")]
        island = c.execute("SELECT oracle_id FROM corpus.card WHERE name='Island'").fetchone()[0]
    finally:
        c.close()
    return [o for o in rows if o not in held][:120], island


def resolver(mapping):
    return lambda ids: {int(g): mapping[int(g)] for g in ids if int(g) in mapping}


def add_deck(conn, name, main: dict[str, int], *, brew=False, versions=()):
    did = conn.execute("INSERT INTO deck (name, format, created_at) VALUES (?, 'historic', ?)",
                       (name, "2026-10-01")).lastrowid
    conn.executemany("INSERT INTO deck_card (deck_id, oracle_id, zone, quantity) VALUES (?,?,?,?)",
                     [(did, o, "main", q) for o, q in main.items()])
    if brew:
        conn.execute("INSERT INTO brew (deck_id, created_at, updated_at) VALUES (?,?,?)",
                     (did, "2026-10-01", "2026-10-01"))
    vids = []
    for i, (reason, label, cards) in enumerate(versions):
        vids.append(conn.execute(
            "INSERT INTO deck_version (deck_id, at, reason, label, cards) VALUES (?,?,?,?,?)",
            (did, f"2026-10-0{i + 2}", reason, label,
             json.dumps([{"oracle_id": o, "zone": "main", "quantity": q}
                         for o, q in sorted(cards.items())]))).lastrowid)
    conn.commit()
    return did, vids


def match(mid, main, *, won=True, opp=(), fmt="historic", games=None, played="2026-10-16T15:00:00Z",
          name="Arena deck"):
    return {"match_id": mid, "played_at": played, "event": "Historic_Play", "format": fmt,
            "bo": 1, "won": won,
            "games": games if games is not None else [
                {"n": 1, "won": won, "on_play": True, "mulligans": 0, "turns": 7,
                 "opp_cards": list(opp)}],
            "deck": {"main": dict(main), "side": {}}, "deck_name": name,
            "arena_deck_id": None, "opp_cards": sorted(opp)}


def parsed(*matches, account="aaaaaaaaaaaa", decks=()):
    return {"matches": list(matches), "incomplete": [], "skipped": 0, "decks": list(decks),
            "library": {}, "inventory": {"wildcards": {"rare": 33, "mythic": 30}},
            "account": account, "accounts": 1, "files": [], "unparsed": {}}


def test_ingest_is_idempotent_on_the_match_id(member, oids):
    o, _ = oids
    grp = {1000 + i: o[i] for i in range(15)}
    main = {g: 4 for g in grp}
    p = parsed(match("M1", main), match("M2", main, won=False))
    first = A.ingest(member, p, resolve=resolver(grp))
    again = A.ingest(member, p, resolve=resolver(grp))
    assert (first["new"], first["already"]) == (2, 0)
    assert first["record"] == {"won": 1, "lost": 1, "unknown": 0}
    assert (again["new"], again["already"]) == (0, 2)
    assert member.execute("SELECT COUNT(*) FROM arena_match").fetchone()[0] == 2
    assert member.execute("SELECT COUNT(*) FROM arena_upload").fetchone()[0] == 2
    up = member.execute("SELECT * FROM arena_upload ORDER BY id DESC").fetchone()
    assert json.loads(up["inventory"])["wildcards"]["rare"] == 33


def test_a_played_list_finds_its_deck_and_the_version_it_equals(member, oids):
    """D48 + D57. Shaped on 217/218: the original's current list moved on (an
    Apply), its old list is a `replace` version, and the brew's `start`
    version holds that same old list. Arena played the OLD list."""
    o, _ = oids
    old = {o[i]: 4 for i in range(15)}
    now = {**{o[i]: 4 for i in range(10)}, **{o[20 + i]: 4 for i in range(5)}}   # 40/60 shared
    orig, (v_old,) = add_deck(member, "Affinity", now,
                              versions=[("replace", "before applying Affinity (brew)", old)])
    brew, _ = add_deck(member, "Affinity (brew)", now, brew=True,
                       versions=[("start", "start: Affinity", old)])
    grp = {1000 + i: o[i] for i in range(15)} | {1020 + i: o[20 + i] for i in range(5)}
    lib = A._library(member)
    played_old = {1000 + i: 4 for i in range(15)}
    w = A.which_deck(member, played_old, grp, lib)
    assert (w["deck_id"], w["version_id"], w["current"], w["exact"]) == (orig, v_old, False, True)
    assert w["same"] and w["common"] == 60 and brew != orig
    played_now = {**{1000 + i: 4 for i in range(10)}, **{1020 + i: 4 for i in range(5)}}
    w = A.which_deck(member, played_now, grp, lib)
    assert (w["deck_id"], w["current"], w["exact"]) == (orig, True, True)   # tie -> original
    near = {**played_now, 1020: 2, 1000 + 12: 2}               # 58/60 like now, equal to nothing
    w = A.which_deck(member, near, grp, lib)
    assert (w["deck_id"], w["version_id"], w["current"], w["exact"], w["same"]) == (
        orig, None, True, False, True)
    # Near the OLD list, which is 40/60 against the deck as it stands: still
    # this deck (D48 against its version), and the version is named.
    near_old = {**played_old, 1000: 2, 1020: 2}
    w = A.which_deck(member, near_old, grp, lib)
    assert (w["deck_id"], w["version_id"], w["current"], w["exact"], w["same"]) == (
        orig, v_old, False, False, True)
    unread = {**{1000 + i: 4 for i in range(12)}, 5555: 4, 5556: 4, 5557: 4}  # 12 copies unread
    w = A.which_deck(member, unread, grp, lib)
    assert (w["same"], w["exact"], w["common"]) == (False, False, 48)   # 48 is not 50 of 60
    assert A.which_deck(member, {9999: 60}, grp, lib) is None


def test_ingest_records_deck_and_version_and_results_follow_the_deck(member, oids):
    o, _ = oids
    old = {o[i]: 4 for i in range(15)}
    did, (vid,) = add_deck(member, "Affinity", old, versions=[("manual", "saved", old)])
    grp = {1000 + i: o[i] for i in range(15)} | {1020 + i: o[20 + i] for i in range(5)}
    played = {1000 + i: 4 for i in range(15)}
    A.ingest(member, parsed(match("M1", played)), resolve=resolver(grp))
    row = member.execute("SELECT deck_id, version_id FROM arena_match").fetchone()
    assert tuple(row) == (did, vid)
    r = A.results(member, "historic", resolve=resolver(grp))
    [d] = r["decks"]
    assert d["deck_id"] == did and [v["current"] for v in d["versions"]] == [True]
    # The deck changes after the upload: the match now belongs to the version.
    member.execute("DELETE FROM deck_card WHERE deck_id=? AND oracle_id=?", (did, o[0]))
    member.execute("INSERT INTO deck_card (deck_id, oracle_id, zone, quantity) VALUES (?,?,?,4)",
                   (did, o[30], "main"))
    member.commit()
    [d] = A.results(member, "historic", resolve=resolver(grp))["decks"]
    [v] = d["versions"]
    assert (v["version_id"], v["current"], v["exact"], v["label"]) == (vid, False, True, "saved")


def test_an_opponent_who_showed_nothing_is_counted_not_filed(member, oids):
    o, _ = oids
    grp = {1000 + i: o[i] for i in range(15)}
    out = A.ingest(member, parsed(match("M1", {g: 4 for g in grp}, opp=())), resolve=resolver(grp))
    assert out["matches"][0]["opponent"] is None
    assert member.execute("SELECT COUNT(*) FROM field_deck").fetchone()[0] == 0
    [o_] = A.results(member, resolve=resolver(grp))["opponents"]
    assert (o_["name"], o_["matches"]) == ("Nothing seen", 1)


def test_an_opponent_is_filed_in_the_field_with_basics_left_out(member, oids):
    o, island = oids
    grp = {1000 + i: o[i] for i in range(15)} | {2000: o[40], 2001: o[41], 2002: island}
    out = A.ingest(member, parsed(match("M1", {1000 + i: 4 for i in range(15)},
                                        opp=[2000, 2001, 2002, 7777])), resolve=resolver(grp))
    f = member.execute("SELECT * FROM field_deck").fetchone()
    assert (f["source"], f["complete"], f["format"], f["name"]) == ("log", 0, "historic", "Unplaced")
    assert {c["oracle_id"] for c in json.loads(f["cards"])} == {o[40], o[41]}
    assert all(c["quantity"] == 0 and c["zone"] == "main" for c in json.loads(f["cards"]))
    assert out["matches"][0]["opponent"]["field_id"] == f["id"]
    assert out["unread"] == 1                                   # 7777
    # A format this engine does not have files no field row.
    A.ingest(member, parsed(match("M2", {1000: 60}, opp=[2000], fmt=None)), resolve=resolver(grp))
    assert member.execute("SELECT COUNT(*) FROM field_deck").fetchone()[0] == 1
    assert member.execute("SELECT format FROM arena_match WHERE match_id='M2'").fetchone()[0] is None


def test_placement_against_the_tournament_field(member):
    """The real Historic field: cards only one archetype plays place an
    opponent as it."""
    by_arch: dict[str, Counter] = defaultdict(Counter)
    decks: dict[str, set] = defaultdict(set)
    for did, arch, o in member.execute(
            """SELECT d.id, d.archetype, c.oracle_id FROM meta_deck d
               JOIN meta_event e ON e.id=d.event_id JOIN meta_deck_card c ON c.deck_id=d.id
               WHERE e.format='historic' AND c.zone='main' AND c.oracle_id IS NOT NULL
                 AND d.archetype IS NOT NULL"""):
        by_arch[arch][o] += 1
        decks[arch].add(did)
    if not by_arch:
        pytest.skip("no Historic field in this corpus")
    where = defaultdict(set)
    for a, c in by_arch.items():
        for o in c:
            where[o].add(a)
    basics = {r[0] for r in member.execute("SELECT oracle_id FROM card WHERE type_line LIKE 'Basic%'")}
    arch = max(decks, key=lambda a: len(decks[a]))
    own = [o for o, n in by_arch[arch].most_common()
           if where[o] == {arch} and o not in basics and n >= len(decks[arch]) / 2][:5]
    if len(own) < A.PLACE_MIN_SEEN:
        pytest.skip(f"{arch} has too few cards of its own in this corpus")
    grp = {3000 + i: o for i, o in enumerate(own)}
    out = A.ingest(member, parsed(match("M1", {1: 60}, opp=list(grp))), resolve=resolver(grp))
    opp = out["matches"][0]["opponent"]
    assert (opp["name"], opp["by"], opp["hits"]) == (arch, "field", len(own))


def test_place_refuses_noise():
    a, b = frozenset("abcdef"), frozenset("abcxyz")
    field = [("Alpha", "field", a), ("Beta", "field", b)]
    assert A.place(set("ab"), field)["name"] == A.UNPLACED                 # too few seen
    assert A.place(set("abc"), field)["name"] == A.UNPLACED                # a tie
    assert A.place(set("abcd"), field)["name"] == A.UNPLACED               # 4 vs 3: not clear
    assert A.place(set("abcdef"), field)["name"] == "Alpha"                # 6 vs 3: double
    assert A.place(set("adeqrs"), field)["name"] == A.UNPLACED             # 3 of 6 < 60%
    named = [("Goblins", "named", frozenset("gh")), ("Alpha", "field", a)]
    assert A.place(set("ghq"), named)["name"] == "Goblins"
    assert A.place(set("gqr"), named)["name"] == A.UNPLACED                # one key card
    big = [("Elves", "named", frozenset("klmnopq"))]                       # 7: needs 3
    assert A.place(set("klz"), big)["name"] == A.UNPLACED
    assert A.place(set("klmz"), big)["by"] == "named"



def test_two_builds_of_one_name_never_split_its_vote():
    """plans/opponents.md O3, D5: Chris met a Heliod Weenie White and a Thune
    one that showed no card in common. Two builds of one name share its vote;
    an opponent is put on a build only when one clearly beats the other, and
    otherwise counts under the name with no build -- nobody is asked."""
    heliod, thune = frozenset("hijk"), frozenset("tuvw")
    cands = [("Weenie White", "named", heliod, 1), ("Weenie White", "named", thune, 2),
             ("Boros Aggro", "named", frozenset("bc"), 3)]
    p = A.place(set("hijq"), cands)
    assert (p["name"], p["build"]) == ("Weenie White", 1)
    p = A.place(set("hitu"), cands)                       # 2 and 2: the name, no build
    assert (p["name"], p["build"]) == ("Weenie White", None)
    assert A.place(set("ghq"), [("Goblins", "named", frozenset("gh"), 7)])["build"] == 7
    assert A.place(set("ghq"), [("Goblins", "named", frozenset("gh"))])["build"] is None
    assert A.place(set("ab"), cands)["build"] is None     # nothing placed, nothing built

def test_naming_an_unplaced_deck_places_the_next_one(member, oids):
    o, _ = oids
    grp = {1000 + i: o[i] for i in range(15)} | {2000 + i: o[40 + i] for i in range(7)}
    mine = {1000 + i: 4 for i in range(15)}
    A.ingest(member, parsed(match("M1", mine, opp=[2000 + i for i in range(7)]),
                            match("M2", mine, opp=[2000, 2001, 2002, 2003])),
             resolve=resolver(grp))
    rows = member.execute("SELECT id, name FROM field_deck ORDER BY id").fetchall()
    assert [r["name"] for r in rows] == [A.UNPLACED, A.UNPLACED]
    out = A.name_opponent(member, rows[0]["id"], " Goblins ", resolve=resolver(grp))
    assert out["name"] == "Goblins" and out["placed"] == 1
    names = [r[0] for r in member.execute(
        "SELECT name FROM field_deck WHERE source='log' ORDER BY id")]
    assert names == ["Goblins", "Goblins"]
    said = member.execute("SELECT * FROM field_deck WHERE source='said'").fetchone()
    assert said["name"] == "Goblins" and len(json.loads(said["cards"])) == 7
    # A later upload places straight to it.
    out = A.ingest(member, parsed(match("M3", mine, opp=[2004, 2005, 2006])),
                   resolve=resolver(grp))
    assert out["matches"][0]["opponent"]["name"] == "Goblins"
    assert out["matches"][0]["opponent"]["by"] == "named"
    # Naming again is the same deck seen again, not a second one.
    A.name_opponent(member, rows[1]["id"], "goblins", resolve=resolver(grp))
    assert member.execute("SELECT COUNT(*), MAX(mentions) FROM field_deck "
                          "WHERE source='said'").fetchone()[:] == (1, 2)
    with pytest.raises(KeyError):
        A.name_opponent(member, said["id"], "x", resolve=resolver(grp))   # not a log row


def test_a_pasted_list_places_an_opponent(member, oids):
    o, _ = oids
    theirs = [{"oracle_id": o[60 + i], "name": f"c{i}", "zone": "main", "quantity": 4}
              for i in range(15)]
    member.execute("""INSERT INTO field_deck (format, name, seen_at, source, complete, cards)
                      VALUES ('historic', 'Their Spirits', '2026-10-10', 'paste', 1, ?)""",
                   (json.dumps(theirs),))
    member.commit()
    grp = {4000 + i: o[60 + i] for i in range(15)}
    out = A.ingest(member, parsed(match("M1", {1: 60}, opp=[4000, 4001, 4002, 4003])),
                   resolve=resolver(grp))
    assert out["matches"][0]["opponent"]["name"] == "Their Spirits"
    assert out["matches"][0]["opponent"]["by"] == "pasted"


def test_a_late_card_refresh_heals_an_unplaced_opponent(member, oids):
    """D55: ids are stored raw. A match whose cards could not be named at
    upload is re-read when they can."""
    o, _ = oids
    theirs = [{"oracle_id": o[60 + i], "name": f"c{i}", "zone": "main", "quantity": 4}
              for i in range(15)]
    member.execute("""INSERT INTO field_deck (format, name, seen_at, source, complete, cards)
                      VALUES ('historic', 'Their Spirits', '2026-10-10', 'paste', 1, ?)""",
                   (json.dumps(theirs),))
    member.commit()
    full = {4000 + i: o[60 + i] for i in range(15)}
    partial = {k: v for k, v in full.items() if k == 4000}
    A.ingest(member, parsed(match("M1", {1: 60}, opp=[4000, 4001, 4002, 4003])),
             resolve=resolver(partial))
    assert member.execute("SELECT name FROM field_deck WHERE source='log'").fetchone()[0] == A.UNPLACED
    assert A.rematch(member, resolve=resolver(full)) == {"decks": 0, "placed": 1}
    f = member.execute("SELECT name, cards FROM field_deck WHERE source='log'").fetchone()
    assert f["name"] == "Their Spirits" and len(json.loads(f["cards"])) == 4


def test_a_win_rate_only_from_min_games(member, oids):
    o, _ = oids
    grp = {1000 + i: o[i] for i in range(15)}
    add_deck(member, "Mine", {o[i]: 4 for i in range(15)})
    mine = {1000 + i: 4 for i in range(15)}
    n = A.MIN_GAMES - 1
    ms = [match(f"M{i}", mine, won=i % 3 != 0, played=f"2026-10-16T15:{i:02d}:00Z")
          for i in range(n)]
    A.ingest(member, parsed(*ms), resolve=resolver(grp))
    [d] = A.results(member, "historic", resolve=resolver(grp))["decks"]
    assert (d["games"], d["win_rate"], d["reliable"]) == (n, None, False)
    assert d["wins"] + d["losses"] == n                           # counts always
    A.ingest(member, parsed(match("LAST", mine, won=True)), resolve=resolver(grp))
    r = A.results(member, "historic", resolve=resolver(grp))
    [d] = r["decks"]
    assert d["reliable"] is True and d["win_rate"] == round(d["wins"] / d["games"], 3)
    assert d["on_play"]["games"] == A.MIN_GAMES and r["min_games"] == A.MIN_GAMES


def test_a_different_account_is_noticed(member, oids):
    o, _ = oids
    grp = {1000: o[0]}
    A.ingest(member, parsed(match("M1", {1000: 60}), account="aaaaaaaaaaaa"), resolve=resolver(grp))
    out = A.ingest(member, parsed(match("M2", {1000: 60}), account="bbbbbbbbbbbb"),
                   resolve=resolver(grp))
    assert out["account"] == {"hash": "bbbbbbbbbbbb", "changed": True}


def test_decks_arena_holds_that_are_not_here_are_offered(member, oids):
    """D51: offered, never imported."""
    o, _ = oids
    add_deck(member, "Mine", {o[i]: 4 for i in range(15)})
    grp = {1000 + i: o[i] for i in range(15)} | {1100 + i: o[30 + i] for i in range(15)}
    mine = {"arena_id": "A1", "name": "Mine on Arena", "format": "historic",
            "arena_format": "Historic", "main": {1000 + i: 4 for i in range(15)}, "side": {},
            "how": "queued"}
    other = {**mine, "arena_id": "A2", "name": "Something new",
             "main": {1100 + i: 4 for i in range(15)}}
    out = A.ingest(member, parsed(decks=[mine, other]), resolve=resolver(grp))
    assert [d["name"] for d in out["decks_not_here"]] == ["Something new"]
    assert member.execute("SELECT COUNT(*) FROM deck").fetchone()[0] == 1


def test_nothing_identifying_is_stored(member, oids):
    o, _ = oids
    log = Log()
    log.secrets()
    log.start_hook()
    bo1(log, "M1", {1000 + i: 4 for i in range(15)}, opp=[2000])
    p = parse(log)
    grp = {1000 + i: o[i] for i in range(15)} | {2000: o[40]}
    out = A.ingest(member, p, resolve=resolver(grp))
    stored = json.dumps([[tuple(r) for r in member.execute(f"SELECT * FROM {t}")]
                         for t in ("arena_match", "arena_upload", "field_deck")])
    blob = stored + json.dumps(out)
    assert not [x for x in SECRETS if x in blob]


# ======================================================== Chris's real log

def _real_files():
    return [(p.name, p.read_text(encoding="utf-8", errors="replace"))
            for p in (REAL / "Player.log", REAL / "Player-prev.log") if p.exists()]


@pytest.mark.skipif(not (REAL / "Player.log").exists(), reason="no real Arena log on this machine")
def test_chris_first_real_log_reads_as_measured():
    """P0, 2026-10-16: 3 Historic Play matches (Bo1, unranked), 2 won and 1
    lost, wildcards R 33 / M 30; match 1 was "Historic Azorius Affinity", 60
    main, and its opponent showed Goblins."""
    files = _real_files()
    p = A.parse(files)
    if len(p["matches"]) != 3:
        pytest.skip("data/raw/arena/Player.log is no longer the 2026-10-16 file")
    assert [m["won"] for m in p["matches"]] == [True, False, True]
    assert {m["bo"] for m in p["matches"]} == {1}
    assert {m["format"] for m in p["matches"]} == {"historic"}
    assert p["matches"][0]["deck_name"] == "Historic Azorius Affinity"
    assert sum(p["matches"][0]["deck"]["main"].values()) == 60
    assert p["matches"][1]["opp_cards"] == []
    assert p["inventory"]["wildcards"]["rare"] == 33 and p["inventory"]["wildcards"]["mythic"] == 30
    assert sum(p["library"].values()) == 161 and p["unparsed"] == {}
    # Whatever names and ids the file holds, none of them come out.
    text = "".join(t for _, t in files)
    secrets = set(re.findall(r"Match to ([A-Za-z0-9]{10,}):", text))
    secrets |= set(re.findall(r'"playerName":\s*"([^"]+)"', text))
    secrets |= set(re.findall(r'"sessionId":\s*"([^"]+)"', text))
    secrets |= set(re.findall(r"/Users/([^/\s]+)/", text)) - {"Shared"}
    assert secrets
    s = json.dumps(p)
    assert not [x for x in secrets if x in s]


@pytest.mark.skipif(not (REAL / "fixtures").is_dir(), reason="no third-party log fixtures here")
def test_third_party_logs_parse_without_errors():
    """Other people's real logs (manasight-parser, MTGA-Tapps), kept under the
    gitignored data/raw/arena/fixtures/ when present: no crash, nothing
    unparsed."""
    logs = sorted((REAL / "fixtures").rglob("*.log"))
    if not logs:
        pytest.skip("fixtures folder is empty")
    for f in logs:
        p = A.parse([(f.name, f.read_text(encoding="utf-8", errors="replace"))])
        assert not {k: v for k, v in p["unparsed"].items() if k != "json"}, f.name

"""MTG Arena's `Player.log`, read into matches, decks and a field (plans/brew-import.md B).

There is no Bo1 data anywhere but a player's own log (CLAUDE.md, *Known
state*), and Chris plays 30+ Historic matches a week. This turns an uploaded
log into derived facts in the member's own file (D47, D50, D56): one
`arena_match` row per match, one `field_deck` row per opponent, one
`arena_upload` row per upload. The log itself is never kept.

Two halves, split on purpose:
- `parse(files)` is pure: text in, plain data out, no database. It is what the
  route runs on an upload and what the tests feed synthetic logs to.
- `ingest(conn, parsed)` writes, `results(conn)` reads. Card ids stay RAW
  (Arena's `grpId`) in the rows, and are named through `resolve` -- by default
  the corpus's `arena_card` (`decksmith.arenacards.lookup`, D55) -- at the
  moment they are used, so an id the corpus cannot name today is named after a
  refresh. 17 of the 153 ids in Chris's first log had no Scryfall `arena_id`
  (2026-10-16), among them his own Ancient Den and Drix Interlacer.

**Privacy (D50).** A log carries the account id (on every match line, as
`Match to <id>:`), the display name, session ids, both players' names and the
OS username in paths. None of it leaves `parse`: the account is a 12-hex
sha256, players are "you" and "them", and no raw line is ever returned.
`tests/test_arenalog.py` seeds a log with every one of these and greps the
JSON.

**Traps, each paid for on a real log** (`scripts/arena_probe.py`, P0):
- The GRE's `ConnectResp`, which carries the deck, lands ~1 s BEFORE the room
  event naming its match. Attached to "the current match" it went to the
  previous one: every deck in Chris's first log read one match late. So a
  deck is held until the next match id appears, and goes to that match.
- `DETAILED LOGS: DISABLED` is written at LAUNCH. Chris's first log said
  DISABLED and still held 521 game-state messages and all 3 matches, because
  he turned the setting on after Arena started. The marker is reported; the
  game data is what is trusted.
- StartHook's `DeckSummaries` are names and formats only (161 decks, no cards).
  Full lists come only from `DeckUpsertDeckV3` (the deck builder) and
  `EventSetDeckV3` / courses (queueing): 7 in that log.
- Requests (`==> Name {...}`) carry their body double-encoded in `request`;
  responses arrive as a bare `[UnityCrossThreadLogger]<time>` header, then
  `<== Name(id)`, then JSON. Labels lost their underscores around April 2025
  (`Event_SetDeck` -> `EventSetDeckV3`); both are read.
- Times: the header's clock is the user's locale ("10/16/2026 11:22:41 AM");
  the JSON's `timestamp` is epoch milliseconds on every GRE and room event
  (526 of 529 in that log) and .NET ticks on `authenticateResponse`. Only
  the JSON is read.
- `Player-prev.log` and the dated archives repeat sessions. A match completed
  in a file read earlier is SKIPPED, not merged, or Bo3 sideboarding would
  read as extra games.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import PurePath

from . import arenagame

# The `MIN_DECKS = 25` posture for results: below this many games a win rate
# is noise (+-18 points at 30 games, +-10 at 100), so it is not given at all.
MIN_GAMES = 25

_HEADER = re.compile(r"^\[(UnityCrossThreadLogger|Client GRE)\]")
_JSON_START = re.compile(r"[\[{]")
_DECODER = json.JSONDecoder()
_ACCOUNT_LINE = re.compile(r"Updated account\. DisplayName:.*?,\s*AccountID:\s*([^,\s]+)")
# Every match line names the LOCAL account: "Match to <id>: GreToClientEvent"
# inbound, "<id> to Match: ClientToGremessage" outbound.
_ACCOUNT_PREFIX = re.compile(r"(?:Match to ([A-Za-z0-9_-]{6,}):|: ([A-Za-z0-9_-]{6,}) to Match:)")
_LABEL = re.compile(r"(?:==>|<==)\s*([A-Za-z_.]+)")

# Face-down placeholders and hidden cards carry no identity (manasight, Tapps).
_NO_CARD = {0, 3}
# What an opponent SHOWED. Tokens, abilities and an MDFC's back-face object
# are not cards in their deck; a `RevealedCard` is (a card shown from hand), and
# since cards are kept as a set of ids it cannot overcount the way counting
# instances would (an instanceId changes on every zone move).
_SHOWN = {"GameObjectType_Card", "GameObjectType_SplitCard", "GameObjectType_RevealedCard"}

# Arena's deck format names -> this engine's formats. Only the ones that ARE
# one of ours: Explorer is Pioneer minus the cards Arena lacks and Alchemy
# rebalances cards, so reading either as a paper format would measure a deck
# against the wrong field. The raw event id is kept, so a later mapping can
# still place them.
_FORMATS = {"historic": "historic", "traditionalhistoric": "historic",
            "standard": "standard", "traditionalstandard": "standard"}


def _when(raw) -> str | None:
    """Arena's JSON `timestamp` -> ISO UTC. Epoch ms on GRE and room events;
    .NET ticks (100 ns since year 1) on a few others."""
    try:
        n = int(raw)
    except (TypeError, ValueError):
        return None
    if n > 10 ** 17:
        dt = datetime(1, 1, 1, tzinfo=timezone.utc) + timedelta(microseconds=n // 10)
    elif n > 10 ** 11:
        dt = datetime.fromtimestamp(n / 1000, tz=timezone.utc)
    else:
        return None
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _hash(account: str) -> str:
    return hashlib.sha256(account.encode()).hexdigest()[:12]


def _unwrap(obj):
    """Arena double-encodes: `request` / `payload` hold JSON inside a string."""
    for _ in range(4):
        if not isinstance(obj, dict) or "clientToMatchServiceMessageType" in obj:
            return obj
        key = next((k for k in ("request", "payload", "Payload") if k in obj), None)
        if key is None:
            return obj
        inner = obj[key]
        if isinstance(inner, str):
            try:
                inner = json.loads(inner)
            except ValueError:
                return obj
        obj = inner
    return obj


def _counts(entries) -> dict[int, int]:
    """{cardId, quantity} rows (API messages) or a flat id list (GRE) -> {grpId: copies}."""
    c: Counter = Counter()
    for e in entries or []:
        try:
            if isinstance(e, dict):
                c[int(e.get("cardId") or e.get("grpId") or 0)] += int(e.get("quantity") or 1)
            else:
                c[int(e)] += 1
        except (TypeError, ValueError):
            continue
    c.pop(0, None)
    return dict(c)


def _attr(summary: dict, name: str):
    return next((a.get("value") for a in summary.get("Attributes") or []
                 if isinstance(a, dict) and a.get("name") == name), None)


def arena_format(deck_format: str | None, event: str | None) -> str | None:
    """This engine's format for a match, or None. The deck's own `Format`
    attribute first ("Historic", "TraditionalHistoric" in Chris's log); the
    queue name only when the deck said nothing ("Historic_Play")."""
    if deck_format:
        return _FORMATS.get(deck_format.lower())
    ev = (event or "").lower()
    if "historic" in ev and "brawl" not in ev:
        return "historic"
    return None


class _Reader:
    def __init__(self):
        self.files: list[dict] = []
        self.matches: dict[str, dict] = {}
        self.accounts: set[str] = set()
        self.decks: dict[str, dict] = {}       # Arena DeckId -> library deck
        self.by_course: dict[str, str] = {}    # courseId -> DeckId
        self.by_event: dict[str, str] = {}     # eventId -> DeckId, last set
        self.library: dict | None = None       # StartHook: Arena format -> decks
        self.unparsed: Counter = Counter()
        self.skipped: set[str] = set()
        self.inventory: dict | None = None

    # ---------------------------------------------------------------- lines
    def read(self, name: str, text: str):
        info = {"name": PurePath(str(name or "log")).name[:80], "bytes": len(text.encode()),
                "detailed": None, "entries": 0, "game_states": 0, "summarized": 0,
                "matches": 0, "first": None, "last": None}
        self.files.append(info)
        self._file, self._seat, self._match, self._pending = info, None, None, None
        # The game being recorded (arenagame, plans/game-memory.md B1): what the
        # client answers and the plays it is offered belong to it.
        self._rec: arenagame.Recorder | None = None
        self._ts: str | None = None
        self._account: str | None = None   # raw, in memory only, for "which team is me"
        self._inv: dict | None = None
        self._library: Counter | None = None
        buf: list[str] = []
        for line in text.splitlines():
            if line.startswith("DETAILED LOGS:"):
                info["detailed"] = "ENABLED" in line
            if "Message summarized" in line:
                info["summarized"] += 1
            m = _ACCOUNT_LINE.search(line)
            if m:
                self._saw_account(m.group(1))
            if _HEADER.match(line):
                a = _ACCOUNT_PREFIX.search(line, 0, 200)
                if a:
                    self._saw_account(a.group(1) or a.group(2))
                self._entry(buf)
                buf = [line]
            else:
                buf.append(line)
        self._entry(buf)
        # Files are read newest first (Player.log), so the first file that
        # carries an inventory or a library has the newest; within a file, the
        # last. Chris's first log had THREE StartHooks of the same 161 decks:
        # summed, they read as 483.
        if self._inv and self.inventory is None:
            self.inventory = {**self._inv, "at": info["last"]}
        if self._library is not None and self.library is None:
            self.library = dict(self._library)

    def _saw_account(self, raw: str):
        self._account = raw
        self.accounts.add(_hash(raw))

    def _entry(self, buf: list[str]):
        if not buf:
            return
        tag = _HEADER.match(buf[0])
        if not tag:
            return          # engine start-up noise before the first entry
        text = "\n".join(buf)
        start = tag.end()
        m = _JSON_START.search(text, start)
        if not m:
            return
        label = text[start:m.start()]
        try:
            obj, _ = _DECODER.raw_decode(text, m.start())
        except ValueError:
            if "{" in text[m.start():]:
                self.unparsed["json"] += 1
            return
        self._file["entries"] += 1
        if isinstance(obj, dict):
            t = _when(obj.get("timestamp"))
            if t:
                self._file["first"] = self._file["first"] or t
                self._file["last"] = t
                self._ts = t
            else:
                self._ts = self._file["last"]
        try:
            self._dispatch(label, _unwrap(obj))
        except (KeyError, TypeError, ValueError, AttributeError) as e:
            name = _LABEL.search(label)
            self.unparsed[f"{type(e).__name__} in {name.group(1) if name else 'entry'}"] += 1

    # ------------------------------------------------------------- dispatch
    def _dispatch(self, label: str, obj):
        if not isinstance(obj, dict):
            return
        lab = _LABEL.search(label)
        api = lab.group(1).replace("_", "").replace(".", "") if lab else ""
        response = "<==" in label
        if "matchGameRoomStateChangedEvent" in obj:
            self._room((obj["matchGameRoomStateChangedEvent"] or {}).get("gameRoomInfo") or {})
        elif "greToClientEvent" in obj:
            for msg in (obj["greToClientEvent"] or {}).get("greToClientMessages") or []:
                if isinstance(msg, dict):
                    self._gre(msg)
        elif obj.get("clientToMatchServiceMessageType"):
            p = obj.get("payload")
            if isinstance(p, str):
                try:
                    p = json.loads(p)
                except ValueError:
                    p = None
            if isinstance(p, dict) and p.get("type") == "ClientMessageType_SubmitDeckResp":
                deck = (p.get("submitDeckResp") or {}).get("deck") or {}
                self._sideboarded(deck)
            if isinstance(p, dict) and self._rec is not None:
                self._rec.sent(p)
        elif api.startswith("EventSetDeck"):
            if response:
                self._course(obj)
            else:
                d = self._deck(obj.get("Summary") or {}, obj.get("Deck") or {}, "queued")
                if d and obj.get("EventName"):
                    self.by_event[obj["EventName"]] = d
        elif api.startswith("DeckUpsertDeck") and not response:
            self._deck(obj.get("Summary") or {}, obj.get("Deck") or {}, "saved")
        elif api.startswith("EventGetCourses") and response:
            for c in obj.get("Courses") or []:
                if isinstance(c, dict):
                    self._course(c)
        if api.startswith("StartHook") and response:
            if isinstance(obj.get("DeckSummaries"), list):
                self._library = Counter(_attr(s, "Format") or "?"
                                        for s in obj["DeckSummaries"] if isinstance(s, dict))
            decks = obj.get("Decks")
            if isinstance(decks, dict):
                for did, d in decks.items():
                    if isinstance(d, dict):
                        self._deck({"DeckId": did}, d, "library")
        inv = obj.get("InventoryInfo") or obj.get("DTO_InventoryInfo")
        if isinstance(inv, dict) and any(k.startswith("WildCard") for k in inv):
            self._inv = {"wildcards": {"common": inv.get("WildCardCommons"),
                                       "uncommon": inv.get("WildCardUnCommons"),
                                       "rare": inv.get("WildCardRares"),
                                       "mythic": inv.get("WildCardMythics")},
                         "gems": inv.get("Gems"), "gold": inv.get("Gold")}

    def _deck(self, summary: dict, deck: dict, how: str) -> str | None:
        did = summary.get("DeckId") or summary.get("DeckIdInternal")
        main = _counts(deck.get("MainDeck"))
        if not did or not main:
            return did
        old = self.decks.get(did) or {}
        self.decks[did] = {
            "arena_id": did, "name": summary.get("Name") or old.get("name"),
            "arena_format": _attr(summary, "Format") or old.get("arena_format"),
            "main": main, "side": _counts(deck.get("Sideboard")), "how": how}
        return did

    def _course(self, c: dict):
        did = self._deck(c.get("CourseDeckSummary") or {}, c.get("CourseDeck") or {}, "queued")
        if did and c.get("CourseId"):
            self.by_course[c["CourseId"]] = did
        if did and c.get("InternalEventName"):
            self.by_event.setdefault(c["InternalEventName"], did)

    # -------------------------------------------------------------- matches
    def _get(self, mid: str) -> dict | None:
        if mid in self.skipped:
            return None
        m = self.matches.get(mid)
        if m and m["completed"] and m["file"] != self._file["name"]:
            # Completed in a file read earlier: this is -prev or an archive
            # repeating it. Skip, never merge.
            self.skipped.add(mid)
            return None
        if m is None:
            m = self.matches[mid] = {
                "match_id": mid, "file": self._file["name"], "played_at": self._ts,
                "event": None, "course": None, "arena_deck": None, "team": None,
                "seat": None, "teams": {},
                "bo3": False, "result": None, "completed": False, "games": {},
                "deck": None, "opp": set()}
            self._file["matches"] += 1
        if self._pending is not None and not m["games"]:
            # The deck that arrived before its match (the ConnectResp trap):
            # a NEW match's first game. A ConnectResp inside a running match
            # is a reconnect, bound by `_bind` to the game it names.
            self._bind(m, self._game(m, 1))
        return m

    def _bind(self, m: dict, g: dict):
        """The held ConnectResp deck goes to `g` unless `g` already has one
        (a reconnect resends the deck; it is not a new game)."""
        p, self._pending = self._pending, None
        if g["deck"] is None:
            g["deck"] = {"main": p["main"], "side": p["side"]}
            g["seat"] = g["seat"] or p["seat"]
            m["deck"] = m["deck"] or g["deck"]
            m["seat"] = m["seat"] or p["seat"]

    def _game(self, m: dict, n: int) -> dict:
        return m["games"].setdefault(n, {"won": None, "winner": None, "turns": 0, "first": None,
                                         "mulligans": 0, "deck": None, "seat": None,
                                         "opp": set(), "rec": None})

    def _room(self, info: dict):
        cfg = info.get("gameRoomConfig") or {}
        mid = cfg.get("matchId")
        if not mid:
            return
        m = self._get(mid)
        self._match = m
        if m is None:
            return
        for p in cfg.get("reservedPlayers") or []:
            if not isinstance(p, dict):
                continue
            seat, team = p.get("systemSeatId"), p.get("teamId")
            if seat is not None:
                m["teams"][seat] = team
            if self._account and p.get("userId") == self._account:
                m["team"], m["seat"] = team, m["seat"] or seat
                m["event"] = p.get("eventId") or m["event"]
                m["course"] = p.get("courseId") or m["course"]
            elif not m["event"] and p.get("eventId"):
                m["event"] = p["eventId"]
        if m["arena_deck"] is None:
            # Which saved deck this is, read NOW: the event's deck is set again
            # before every match, and read at the end of the log all three of
            # Chris's matches took the last one's name.
            m["arena_deck"] = (self.by_course.get(m["course"] or "")
                               or self.by_event.get(m["event"] or ""))
        final = info.get("finalMatchResult")
        if isinstance(final, dict):
            m["completed"] = True
            for r in final.get("resultList") or []:
                if r.get("scope") == "MatchScope_Match":
                    m["result"] = r.get("winningTeamId")

    def _sideboarded(self, deck: dict):
        """Bo3 games 2-3: the deck the player submitted after sideboarding."""
        m = self._match
        if m is None or m["completed"]:
            return
        g = self._game(m, max(m["games"]) + 1 if m["games"] else 1)
        g["deck"] = {"main": _counts(deck.get("deckCards")),
                     "side": _counts(deck.get("sideboardCards"))}
        m["bo3"] = True

    def _gre(self, msg: dict):
        t = msg.get("type")
        seats = msg.get("systemSeatIds") or []
        # The local seat is the one a message is addressed to ALONE. 178 of
        # 2,311 game messages on 11/15 went to both seats (timers, prompts,
        # the die roll), and the first seat listed is 1 whoever you are. The
        # match's seat survived only because ConnectResp, addressed to you
        # alone, binds it first; a game record follows every message.
        if len(seats) == 1:
            self._seat = seats[0]
        if t == "GREMessageType_ConnectResp":
            dm = (msg.get("connectResp") or {}).get("deckMessage") or {}
            self._pending = {"main": _counts(dm.get("deckCards")),
                             "side": _counts(dm.get("sideboardCards")), "seat": self._seat}
            return
        if t == "GREMessageType_ActionsAvailableReq":
            if self._rec is not None:
                self._rec.offer(msg.get("actionsAvailableReq") or {})
            return
        if t == "GREMessageType_MulliganReq":
            if self._rec is not None:
                self._rec.mulligan()
            return
        if t not in ("GREMessageType_GameStateMessage", "GREMessageType_QueuedGameStateMessage"):
            return
        self._file["game_states"] += 1
        gsm = msg.get("gameStateMessage")
        if not isinstance(gsm, dict):
            if self._rec is not None:
                self._rec.summarized += 1   # the record says it has a gap
            return          # a "[Message summarized ...]" stand-in
        gi = gsm.get("gameInfo") or {}
        if gi.get("matchID"):
            self._match = self._get(gi["matchID"])
        m = self._match
        if m is None or m["completed"]:
            self._rec = None
            return
        if "Best2of3" in (gi.get("matchWinCondition") or ""):
            m["bo3"] = True
        n = gi.get("gameNumber") or (max(m["games"]) if m["games"] else 1)
        if n > 1:
            m["bo3"] = True
        g = self._game(m, n)
        if self._pending is not None:
            self._bind(m, g)
        # The local seat can change between Bo3 games: each game keeps its own.
        g["seat"] = g["seat"] or self._seat
        seat = g["seat"]
        if g["rec"] is None:
            g["rec"] = arenagame.Recorder(seat)
        elif g["rec"].me is None:
            g["rec"].me = seat
        self._rec = g["rec"]
        self._rec.state(gsm)
        ti = gsm.get("turnInfo") or {}
        if ti.get("turnNumber"):
            g["turns"] = max(g["turns"], ti["turnNumber"])
            if ti["turnNumber"] == 1 and g["first"] is None and ti.get("activePlayer"):
                g["first"] = ti["activePlayer"]
        for p in gsm.get("players") or []:
            if isinstance(p, dict) and p.get("systemSeatNumber") == seat:
                g["mulligans"] = max(g["mulligans"], p.get("mulliganCount") or 0)
        if gi.get("stage") == "GameStage_GameOver":
            for r in gi.get("results") or []:
                if r.get("scope") == "MatchScope_Game":
                    g["winner"] = r.get("winningTeamId")
        for o in gsm.get("gameObjects") or []:
            if not isinstance(o, dict) or o.get("type") not in _SHOWN or o.get("isFacedown"):
                continue
            if o.get("visibility") == "Visibility_Private":
                continue
            gid = o.get("overlayGrpId") or o.get("grpId")
            owner = o.get("ownerSeatId")
            if gid in _NO_CARD or owner is None or seat is None or owner == seat:
                continue
            m["opp"].add(int(gid))
            g["opp"].add(int(gid))

    # --------------------------------------------------------------- output
    def _out(self, m: dict) -> dict:
        team = m["team"]
        if team is None and m["seat"] is not None:
            team = m["teams"].get(m["seat"])

        def won(winner):
            return None if winner is None or team is None else winner == team

        did = m["arena_deck"]
        lib = self.decks.get(did) if did else None
        deck = m["deck"] or {"main": {}, "side": {}}
        games, records = [], []
        for n, g in sorted(m["games"].items()):
            if not (g["turns"] or g["winner"] is not None or g["deck"]):
                continue
            seat = g["seat"] or m["seat"]
            e = {"n": n, "won": won(g["winner"]),
                 "on_play": None if g["first"] is None or seat is None else g["first"] == seat,
                 "mulligans": g["mulligans"], "turns": g["turns"],
                 "opp_cards": sorted(g["opp"])}
            if n > 1 and g["deck"]:
                e["deck"] = g["deck"]
            games.append(e)
            if g["rec"] is not None:
                size = sum((g["deck"] or deck)["main"].values()) or None
                r = g["rec"].finish(size)
                if r:
                    records.append({"n": n, "won": e["won"], "mulligans": e["mulligans"],
                                    "record": r})
        return {"match_id": m["match_id"], "played_at": m["played_at"], "event": m["event"],
                "format": arena_format(lib and lib["arena_format"], m["event"]),
                "bo": 3 if m["bo3"] else 1, "won": won(m["result"]), "games": games,
                "deck": {"main": dict(deck["main"]), "side": dict(deck["side"])},
                "deck_name": lib and lib["name"], "arena_deck_id": did,
                "opp_cards": sorted(m["opp"]), "records": records}


def parse(files: list[tuple[str, str]]) -> dict:
    """(filename, text) pairs -> what the logs hold. Pure; nothing is stored.

    Read newest first -- `Player.log`, then `Player-prev.log`, then dated
    archives by name -- so a match in two files keeps its first reading.

    Returns {"matches": [completed match], "incomplete": [{match_id, event,
    played_at}], "skipped": n, "decks": [library deck with a full list],
    "library": {Arena format: decks} (StartHook's names-only summaries),
    "inventory": {wildcards: {common, uncommon, rare, mythic}, gems, gold, at}
    | None, "account": 12-hex | None, "accounts": n, "files": [...],
    "unparsed": {...}}. A match the log ends inside is `incomplete`, not
    returned for storage: the next upload holds its end.
    """
    def order(f):
        name = PurePath(str(f[0] or "")).name
        return (0 if name == "Player.log" else 1 if name == "Player-prev.log" else 2, name)

    r = _Reader()
    for name, text in sorted(files, key=order):
        r.read(name, text or "")
    done = [r._out(m) for m in r.matches.values() if m["completed"]]
    done.sort(key=lambda m: (m["played_at"] or "", m["match_id"]))
    return {
        "matches": done,
        "incomplete": [{"match_id": m["match_id"], "event": m["event"],
                        "played_at": m["played_at"]}
                       for m in r.matches.values() if not m["completed"]],
        "skipped": len(r.skipped),
        "decks": [{"arena_id": d["arena_id"], "name": d["name"],
                   "format": arena_format(d["arena_format"], None),
                   "arena_format": d["arena_format"], "main": d["main"], "side": d["side"],
                   "how": d["how"]} for d in r.decks.values()],
        "library": r.library or {},
        "inventory": r.inventory,
        "account": sorted(r.accounts)[0] if len(r.accounts) == 1 else None,
        "accounts": len(r.accounts),
        "files": r.files,
        "unparsed": dict(r.unparsed),
    }


# =================================================================== ingest
#
# Everything below reads or writes a MEMBER's file, with the corpus attached
# (`db.connect(user)`). Card ids are named through `resolve`, a callable
# taking grp ids and returning {grp_id: oracle_id} for the ones it can name.

UNPLACED = "Unplaced"

# Placing an opponent: the nearest known list must hold most of what they
# showed and clearly beat every list of another name. MEASURED on Chris's
# first log (2026-10-16), where both answers must be "Unplaced":
# - match 1, Goblins, 7 non-basic cards seen. AC12 has no Goblins deck; the
#   best lists held 1 of the 7 (Shatterskull Smashing), Ruby Storm tied with
#   Belcher.
# - match 3, black-red, 5 seen (Thoughtseize, Blood Crypt, Prismatic Vista,
#   Dauthi Voidwalker, Moonshadow). Orzhov Blink, Jund Goyfs and Jund
#   Reanimator each held 3 of 5: staples (Thoughtseize, Prismatic Vista) do
#   not tell decks apart, and a three-way tie is not a placement.
# - match 2 showed nothing in about 20 seconds.
PLACE_MIN_SEEN = 3      # resolved non-basic cards before any placement
PLACE_MIN_SHARE = 0.6   # of those, the share the best list must hold
PLACE_MARGIN = 2        # distinct cards ahead of the best OTHER name (or double it)
# A named deck (D54) is anchored by a few key cards, not a list, so it is
# judged by how many of ITS cards showed: at least 2, and at least half of
# them up to 3. One key card shown is never a placement.
ANCHOR_MIN_HITS = 2


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _resolver(conn, resolve):
    if resolve is not None:
        return resolve
    from .arenacards import lookup   # D55's corpus table (lane 2)
    return lambda ids: lookup(conn, ids)


def _ids(deck: dict) -> set[int]:
    return {int(g) for z in ("main", "side") for g in (deck or {}).get(z) or {}}


class _Cards:
    """Names and basic lands for the oracle ids at hand, read once."""

    def __init__(self, conn, oids):
        from .wildcards import _is_basic
        oids = list(dict.fromkeys(o for o in oids if o))
        self.name: dict[str, str] = {}
        self.basic: set[str] = set()
        for i in range(0, len(oids), 500):
            part = oids[i:i + 500]
            for o, n, t in conn.execute(
                    f"SELECT oracle_id, name, type_line FROM card WHERE oracle_id IN "
                    f"({','.join('?' * len(part))})", part):
                self.name[o] = n
                if _is_basic(t):
                    self.basic.add(o)


# ---------------------------------------------------------------- your deck

def _main(cards_json) -> Counter:
    out: Counter = Counter()
    for c in json.loads(cards_json) if isinstance(cards_json, str) else cards_json or []:
        if c.get("zone") == "main":
            out[c["oracle_id"]] += int(c.get("quantity") or 0)
    return out


def _library(conn) -> tuple[set[int], dict[int, tuple[str, Counter]], list]:
    brews = {r[0] for r in conn.execute("SELECT deck_id FROM brew")}
    decks: dict[int, tuple[str, Counter]] = {}
    for did, name, oid, q in conn.execute(
            """SELECT d.id, d.name, c.oracle_id, c.quantity FROM deck d
               JOIN deck_card c ON c.deck_id = d.id WHERE c.zone = 'main'"""):
        decks.setdefault(did, (name, Counter()))[1][oid] += q
    versions = [(r[0], r[1], r[2], _main(r[3])) for r in conn.execute(
        "SELECT id, deck_id, at, cards FROM deck_version ORDER BY at DESC, id DESC")]
    return brews, decks, versions


def which_deck(conn, main: dict, oid: dict[int, str], lib=None) -> dict | None:
    """The member's deck a played list is (D48), and its version (D57).

    {deck_id, name, version_id, current, exact, common, size, same} or None.

    **History holds the past; the deck is always the present** (versions.py),
    so a deck is its list as it stands PLUS every saved version, and a played
    list is set against all of them. MEASURED 2026-10-16 on Chris's first log:
    Arena's "Historic Azorius Affinity" was 45/60 against deck 217 as it stood,
    below D48's 50, and 60/60 against 217's v5 "before applying" (v4, 218's
    `start`, is the same list). Current lists alone would have said "not your
    deck"; it was his deck, from before his Apply.

    So every deck's current list and every version is scored by main-deck
    copies in common; the nearest one decides. `same` is D48 (50 of 60) against
    it; `exact` is equality; `current` says the nearest list is the deck as it
    stands, `version_id` names the version otherwise (and, when it IS the
    current list, the newest version holding the same list, if any). Order:
    exact, then copies in common, then the ORIGINAL over its brew (after an
    Apply the two hold one list), then the current list, then the newest.

    `size` counts every copy, named or not, so a list with unread ids cannot
    pass D48 on its readable part alone, and is never `exact`.
    """
    brews, decks, versions = lib or _library(conn)
    want: Counter = Counter()
    for g, q in main.items():
        o = oid.get(int(g))
        if o:
            want[o] += int(q)
    size = sum(int(q) for q in main.values())
    if not size or not want:
        return None
    unread = size - sum(want.values())

    def score(did, c, current, rank):
        exact = not unread and c == want
        return (exact, sum((want & c).values()), did not in brews, current, -rank, did)

    lists = [(score(did, c, True, 0), did, None) for did, (_, c) in decks.items()]
    lists += [(score(did, c, False, rank), did, vid)
              for rank, (vid, did, _, c) in enumerate(versions) if did in decks]
    if not lists:
        return None
    (exact, common, _, current, _, _), did, vid = max(lists, key=lambda x: x[0])
    if not common:
        return None
    if current and exact:
        vid = next((v for v, d, _, c in versions if d == did and c == want), None)
    return {"deck_id": did, "name": decks[did][0], "version_id": vid, "current": current,
            "exact": exact, "common": common, "size": size,
            "same": common >= size * 50 / 60}


# ---------------------------------------------------------------- their deck

def _candidates(conn, fmt: str) -> list[tuple[str, str, frozenset, int | None]]:
    """(name, kind, cards, build) for everything an opponent could be placed
    as: the tournament field's lists for `fmt` (for Historic, magic.gg's 109
    AC12 decks), the member's pasted lists and the decks they named (D54).
    `build` is the member's row (plans/opponents.md O3: each named or pasted
    row is one build of its name); None for the tournament field."""
    out = []
    lists: dict[int, tuple[str, set]] = {}
    for did, arch, o in conn.execute(
            """SELECT d.id, d.archetype, c.oracle_id FROM meta_deck d
               JOIN meta_event e ON e.id = d.event_id
               JOIN meta_deck_card c ON c.deck_id = d.id
               WHERE e.format = ? AND c.zone = 'main' AND c.oracle_id IS NOT NULL
                 AND d.archetype IS NOT NULL AND d.archetype_kind IN ('archetype', 'fallback')""",
            (fmt,)):
        lists.setdefault(did, (arch, set()))[1].add(o)
    out += [(a, "field", frozenset(c), None) for a, c in lists.values()]
    for r in conn.execute(
            """SELECT id, name, source, cards FROM field_deck WHERE format=?
                AND source IN ('paste','said')""", (fmt,)):
        cards = json.loads(r["cards"] or "[]")
        if r["source"] == "paste":
            out.append((r["name"], "pasted", frozenset(c["oracle_id"] for c in cards
                                                       if c.get("zone") == "main"), r["id"]))
        elif cards:
            out.append((r["name"], "named", frozenset(c["oracle_id"] for c in cards), r["id"]))
    return out


def place(seen: set[str], candidates) -> dict:
    """{name, by, hits, of, build} for the opponent who showed `seen`
    (non-basic oracle ids), or name UNPLACED. Refuses noise: see PLACE_* above.

    The margin is held per NAME, so two builds of one name never split each
    other's vote (O3). `build` is the member's row the opponent was, when the
    name has one build, or when one of its builds clearly beats the others by
    the same rule as a placement and holds at least ANCHOR_MIN_HITS of what
    showed; otherwise None, and the match counts under the name with no build
    (D5: nobody is asked)."""
    none = {"name": UNPLACED, "by": None, "hits": 0, "of": len(seen), "build": None}
    if len(seen) < PLACE_MIN_SEEN:
        return none
    best: dict[str, tuple[int, str]] = {}
    ok: dict[str, tuple[int, str]] = {}
    builds: dict[str, dict[int, int]] = {}
    for cand in candidates:
        name, kind, cards = cand[:3]
        build = cand[3] if len(cand) > 3 else None
        key = name.strip().lower()
        h = len(seen & cards)
        if build is not None:
            builds.setdefault(key, {})[build] = max(h, builds.get(key, {}).get(build, 0))
        if h > best.get(key, (-1,))[0]:
            best[key] = (h, name)
        if kind == "named":
            good = h >= max(ANCHOR_MIN_HITS, min(3, -(-len(cards) // 2)))
        else:
            good = h >= PLACE_MIN_SEEN and h >= PLACE_MIN_SHARE * len(seen)
        if good and h > ok.get(key, (0,))[0]:
            ok[key] = (h, name, kind)
    if not ok:
        return none
    key, (h, name, kind) = max(ok.items(), key=lambda kv: (kv[1][0], kv[1][2] != "field"))
    runner = max((b[0] for k, b in best.items() if k != key), default=0)
    if not (h - runner >= PLACE_MARGIN or h >= 2 * runner):
        return none
    return {"name": name, "by": kind, "hits": h, "of": len(seen),
            "build": _which_build(builds.get(key) or {})}


def _which_build(hits: dict[int, int]) -> int | None:
    """The build a placed opponent was, from each build's hits (see `place`)."""
    if len(hits) == 1:
        return next(iter(hits))
    ranked = sorted(hits.items(), key=lambda kv: (-kv[1], kv[0]))
    if not ranked:
        return None
    (top, h), second = ranked[0], ranked[1][1]
    if h >= ANCHOR_MIN_HITS and (h - second >= PLACE_MARGIN or h >= 2 * second):
        return top
    return None


def _their_cards(opp: list[int], oid: dict[int, str], cards: _Cards) -> list[dict]:
    """The field_deck shape (brew.py's writers): a log's cards-seen is not a
    list, so `quantity` is 0, as for a named deck's key cards (D54). Basic
    lands are left out: they say nothing about which deck it was."""
    seen = {oid[g] for g in opp if g in oid}
    return sorted(({"oracle_id": o, "name": cards.name.get(o, o), "zone": "main", "quantity": 0}
                   for o in seen if o not in cards.basic), key=lambda c: c["name"])


def _note(n: int) -> str:
    return (f"Seen in one Arena match: {n} card{'s' if n != 1 else ''} shown, "
            "a floor, not their list.")


def ingest(conn, parsed: dict, *, resolve=None, at: str | None = None) -> dict:
    """Store what `parse` read, in the member's file. Idempotent on Arena's
    match id: the same log uploaded twice adds nothing (D50).

    Writes one `arena_upload` row, one `arena_match` row per NEW completed
    match, and a `field_deck` row (`source='log'`, `complete=0`) for each
    opponent who showed at least one card -- an opponent who showed nothing
    (match 2 of Chris's first log, about 20 seconds) is a match counted, not
    a deck in the field. Then `rematch`, so earlier unplaced opponents meet
    anything new.

    Each game's turn-by-turn record (`arenagame`, plans/game-memory.md B1)
    goes into `arena_game` / `arena_turn` / `arena_event` for EVERY match the
    log holds that has none yet, new or already here: a match uploaded before
    records existed gets its record when its log comes in again (the B1
    backfill), and a record is never replaced, since its log is gone.

    Returns {upload_id, new, already, incomplete, skipped, record: {won,
    lost, unknown}, recorded, partial, matches: [{match_id, played_at, format, bo, won,
    deck_name, deck: which_deck() | None, opponent: {field_id, name, by,
    hits, of} | None}], decks_not_here: [{arena_id, name, format, cards,
    closest}], unread, inventory, account: {hash, changed}, files}.
    """
    at = at or _now()
    resolve = _resolver(conn, resolve)
    have = {r[0] for r in conn.execute("SELECT match_id FROM arena_match")}
    new = [m for m in parsed.get("matches") or [] if m["match_id"] not in have]
    ids: set[int] = set()
    for m in new:
        ids |= _ids(m["deck"]) | set(m["opp_cards"])
        for g in m["games"]:
            ids |= _ids(g.get("deck"))
    for d in parsed.get("decks") or []:
        ids |= _ids(d)
    oid = {int(k): v for k, v in (resolve(sorted(ids)) or {}).items() if v}
    cards = _Cards(conn, oid.values())
    lib = _library(conn)
    prev = conn.execute("SELECT account FROM arena_upload WHERE account IS NOT NULL "
                        "ORDER BY id DESC LIMIT 1").fetchone()
    files = [{k: f[k] for k in ("name", "bytes", "detailed", "game_states", "matches")}
             for f in parsed.get("files") or []]
    cur = conn.execute(
        """INSERT INTO arena_upload (at, files, matches_new, matches_dup, account, inventory)
           VALUES (?,?,?,?,?,?)""",
        (at, json.dumps(files), len(new), len(parsed.get("matches") or []) - len(new),
         parsed.get("account"),
         json.dumps(parsed["inventory"]) if parsed.get("inventory") else None))
    upload_id = cur.lastrowid
    pools: dict[str, list] = {}
    rows = []
    for m in new:
        mine = which_deck(conn, m["deck"]["main"], oid, lib)
        deck = mine if mine and mine["same"] else None
        opp, placed = None, None
        theirs = _their_cards(m["opp_cards"], oid, cards)
        if m["format"] and theirs:
            if m["format"] not in pools:
                pools[m["format"]] = _candidates(conn, m["format"])
            placed = place({c["oracle_id"] for c in theirs}, pools[m["format"]])
            opp = conn.execute(
                """INSERT INTO field_deck (format, name, seen_at, source, complete, cards, note,
                                          build_of) VALUES (?,?,?,?,?,?,?,?)""",
                (m["format"], placed["name"], m["played_at"] or at, "log", 0,
                 json.dumps(theirs), _note(len(theirs)), placed["build"])).lastrowid
        conn.execute(
            """INSERT INTO arena_match (match_id, played_at, event, format, bo, won, games,
                   deck_name, deck_cards, deck_id, version_id, opp_cards, field_ref, upload_id)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (m["match_id"], m["played_at"], m["event"], m["format"], m["bo"],
             None if m["won"] is None else int(m["won"]), json.dumps(m["games"]),
             m["deck_name"], json.dumps(m["deck"]),
             deck and deck["deck_id"], deck and deck["version_id"],
             json.dumps(m["opp_cards"]), opp, upload_id))
        rows.append({"match_id": m["match_id"], "played_at": m["played_at"],
                     "format": m["format"], "bo": m["bo"], "won": m["won"],
                     "deck_name": m["deck_name"], "deck": deck,
                     "opponent": placed and {"field_id": opp, **placed}})
    have_record = arenagame.stored(conn)
    recorded = partial = 0
    for m in parsed.get("matches") or []:
        if m["match_id"] in have_record or not m.get("records"):
            continue
        recorded += arenagame.store(conn, m["match_id"], m["records"])
        partial += sum(1 for g in m["records"] if not g["record"]["complete"])
    conn.commit()
    healed = rematch(conn, resolve=resolve)

    # D51: decks Arena holds in full that are not here. Offered, never imported.
    not_here = []
    for d in parsed.get("decks") or []:
        near = which_deck(conn, d["main"], oid, lib)
        if near and near["same"]:
            continue
        not_here.append({"arena_id": d["arena_id"], "name": d["name"], "format": d["format"],
                         "cards": sum(d["main"].values()),
                         "closest": near and {k: near[k] for k in ("deck_id", "name", "common",
                                                                   "size")}})
    won = sum(1 for m in new if m["won"] is True)
    lost = sum(1 for m in new if m["won"] is False)
    return {"upload_id": upload_id, "new": len(new),
            "already": len(parsed.get("matches") or []) - len(new),
            "incomplete": len(parsed.get("incomplete") or []),
            "skipped": parsed.get("skipped", 0),
            "record": {"won": won, "lost": lost, "unknown": len(new) - won - lost},
            "recorded": recorded, "partial": partial,
            "matches": rows, "decks_not_here": not_here,
            "unread": len(ids - set(oid)), "replaced": healed["placed"],
            "inventory": parsed.get("inventory"),
            "account": {"hash": parsed.get("account"),
                        "changed": bool(prev and parsed.get("account")
                                        and prev[0] != parsed["account"])},
            "files": files}


def rematch(conn, *, resolve=None) -> dict:
    """Bring every stored match up to date with what can be named NOW: a
    card-id refresh (D55) names ids that were unread, and a deck named since
    (`name_opponent`, a paste, D54) is a new place to put an opponent.

    Re-reads each match's deck (D48 + version) and each UNPLACED opponent's
    cards and placement. An opponent already placed keeps its name: that was
    decided on the evidence at the time, or by the member. Returns
    {decks, placed}: how many matches changed deck, how many opponents found
    a place."""
    resolve = _resolver(conn, resolve)
    rows = conn.execute(
        """SELECT m.match_id, m.played_at, m.format, m.deck_cards, m.deck_id, m.version_id,
                  m.opp_cards, m.field_ref, f.name AS opp_name, f.cards AS opp_stored,
                  f.dropped_at
             FROM arena_match m LEFT JOIN field_deck f ON f.id = m.field_ref""").fetchall()
    if not rows:
        return {"decks": 0, "placed": 0}
    ids: set[int] = set()
    for r in rows:
        ids |= _ids(json.loads(r["deck_cards"])) | set(json.loads(r["opp_cards"]))
    oid = {int(k): v for k, v in (resolve(sorted(ids)) or {}).items() if v}
    cards = _Cards(conn, oid.values())
    lib = _library(conn)
    pools: dict[str, list] = {}
    decks = placed = 0
    for r in rows:
        mine = which_deck(conn, json.loads(r["deck_cards"])["main"], oid, lib)
        d = mine if mine and mine["same"] else None
        new = (d and d["deck_id"], d and d["version_id"])
        if new != (r["deck_id"], r["version_id"]):
            conn.execute("UPDATE arena_match SET deck_id=?, version_id=? WHERE match_id=?",
                         (*new, r["match_id"]))
            decks += 1
        if r["field_ref"] is None and r["format"] and json.loads(r["opp_cards"]):
            # Shown cards that could not be named when the log came in (no
            # `arena_card` yet): no row was filed then, so file it now.
            theirs = _their_cards(json.loads(r["opp_cards"]), oid, cards)
            if not theirs:
                continue
            if r["format"] not in pools:
                pools[r["format"]] = _candidates(conn, r["format"])
            p = place({c["oracle_id"] for c in theirs}, pools[r["format"]])
            fid = conn.execute(
                """INSERT INTO field_deck (format, name, seen_at, source, complete, cards, note,
                                          build_of) VALUES (?,?,?,?,?,?,?,?)""",
                (r["format"], p["name"], r["played_at"] or _now(), "log", 0,
                 json.dumps(theirs), _note(len(theirs)), p["build"])).lastrowid
            conn.execute("UPDATE arena_match SET field_ref=? WHERE match_id=?",
                         (fid, r["match_id"]))
            placed += p["name"] != UNPLACED
            continue
        # "Don't know" (U6) stays as the member left it: not re-placed, not asked.
        if (r["field_ref"] is None or r["opp_name"] != UNPLACED or not r["format"]
                or r["dropped_at"]):
            continue
        theirs = _their_cards(json.loads(r["opp_cards"]), oid, cards)
        # Never trade evidence for less. Until the corpus has `arena_card`
        # (migration 016 runs at the first ingest after a deploy) `resolve`
        # names nothing, and a rematch then -- a turn filing a named deck runs
        # one -- would have rewritten every unplaced opponent's cards as [].
        stored = json.loads(r["opp_stored"] or "[]")
        if len(theirs) < len(stored):
            theirs = stored
        if r["format"] not in pools:
            pools[r["format"]] = _candidates(conn, r["format"])
        p = place({c["oracle_id"] for c in theirs}, pools[r["format"]])
        conn.execute("UPDATE field_deck SET name=?, cards=?, note=?, build_of=? WHERE id=?",
                     (p["name"], json.dumps(theirs), _note(len(theirs)), p["build"],
                      r["field_ref"]))
        placed += p["name"] != UNPLACED
    conn.commit()
    return {"decks": decks, "placed": placed}


def name_opponent(conn, field_id: int, name: str, *, build=None, label: str | None = None,
                  resolve=None, at: str | None = None) -> dict:
    """The member names a deck from their log, once (D56): "that was Goblins".

    The log's row takes the name, and the name goes into their field as a deck
    they NAMED (D54, `source='said'`), anchored by the cards that opponent
    showed. That anchor is what places later matches, and every other
    unplaced opponent is tried against it at once (`rematch`).

    A name can hold several BUILDS (plans/opponents.md O3): on 2026-11-19
    Chris had met a Heliod Weenie White and a Thune one that showed no card
    in common, and the only way to keep them apart was a second name. `build`
    says which this opponent was:
    - "new": a new build of the name (`label`, if given, names it, D4);
    - a row id: that build of the name, its key cards added to;
    - None: the build that shares the most of what they showed (the first on
      a tie), so a caller that doesn't ask never splits a name. The naming
      step always asks, pre-picking the same build if it shares a card and
      "a new build" if none does (D11).
    A name nobody used before is its first build, whatever `build` says.

    Returns {field_id, name, said_id, build, new_build, placed}."""
    name = " ".join(str(name or "").split())[:80]
    if not name:
        raise ValueError("a deck needs a name")
    label = " ".join(str(label or "").split())[:60] or None
    row = conn.execute("SELECT * FROM field_deck WHERE id=? AND source='log'",
                       (int(field_id),)).fetchone()
    if row is None:
        raise KeyError(f"no deck from your Arena log with id {field_id}")
    at = at or _now()
    keys = [c for c in json.loads(row["cards"] or "[]")]
    shown = {c.get("oracle_id") for c in keys}
    builds = conn.execute(
        """SELECT id, name, source, cards FROM field_deck WHERE format=?
            AND source IN ('said','paste') AND lower(name)=lower(?) ORDER BY id""",
        (row["format"], name)).fetchall()

    def shared(b) -> int:
        return len(shown & {c.get("oracle_id") for c in json.loads(b["cards"] or "[]")})

    chosen = None
    if builds and build != "new":
        if build is None:
            chosen = max(builds, key=lambda b: (shared(b), -b["id"]))
        else:
            chosen = next((b for b in builds if b["id"] == int(build)), None)
            if chosen is None:
                raise ValueError(f"that build isn't one of {name}'s")
    if chosen is None:
        said_id = conn.execute(
            """INSERT INTO field_deck (format, name, seen_at, source, complete, cards, note, build)
               VALUES (?,?,?,?,?,?,?,?)""",
            # A new build takes the name as the field already spells it, so
            # "weenie white" typed for a second build files beside "Weenie
            # White"; the log row keeps what was typed (U6).
            (row["format"], builds[0]["name"] if builds else name, at, "said", 0,
             json.dumps(keys), "Named from a deck in your Arena log.", label)).lastrowid
    else:
        said_id = chosen["id"]
        if chosen["source"] == "said":
            have = {c["oracle_id"]: c for c in json.loads(chosen["cards"] or "[]")}
            for c in keys:
                have.setdefault(c["oracle_id"], c)
            conn.execute("UPDATE field_deck SET seen_at=?, mentions=mentions+1, cards=? WHERE id=?",
                         (at, json.dumps(list(have.values())), said_id))
        else:                       # a pasted list is the whole list: seen again, not added to
            conn.execute("UPDATE field_deck SET seen_at=?, mentions=mentions+1 WHERE id=?",
                         (at, said_id))
    conn.execute("UPDATE field_deck SET name=?, build_of=? WHERE id=?", (name, said_id, row["id"]))
    conn.commit()
    healed = rematch(conn, resolve=resolve)
    return {"field_id": row["id"], "name": name, "said_id": said_id, "build": said_id,
            "new_build": chosen is None and bool(builds), "placed": healed["placed"]}


# ================================================================== results

def _tally() -> dict:
    return {"matches": 0, "games": 0, "wins": 0, "losses": 0,
            "on_play": {"games": 0, "wins": 0}, "on_draw": {"games": 0, "wins": 0}}


def _add(t: dict, r, games: list[dict]) -> None:
    """One match into a tally: `wins`/`losses` count MATCHES, `games` and the
    play/draw split count games with a known result."""
    t["matches"] += 1
    t["wins"] += r["won"] == 1
    t["losses"] += r["won"] == 0
    for g in games:
        if g.get("won") is None:
            continue
        t["games"] += 1
        side = {True: "on_play", False: "on_draw"}.get(g.get("on_play"))
        if side:
            t[side]["games"] += 1
            t[side]["wins"] += bool(g["won"])


def _rate(t: dict, game_wins: int) -> dict:
    """A GAME win rate, and only from MIN_GAMES games (D57)."""
    ok = t["games"] >= MIN_GAMES
    return {**t, "win_rate": round(game_wins / t["games"], 3) if ok else None,
            "reliable": ok}


def results(conn, fmt: str | None = None, *, resolve=None) -> dict:
    """What the log says, for the page and for Brew (D57). A read: it writes
    nothing, so the deck and version are worked out here, from the cards, as
    things stand -- a match played with "the current list" stops being that the
    moment the deck changes, and its replace saves the old list as a version.

    Counts always; a win rate only from MIN_GAMES games (`reliable`), the
    MIN_DECKS posture: +-18 points at 30 games is not a number. Cards seen
    are "in N of M matches", a floor: a card never drawn is never seen.

    {format, min_games, matches, games, wins, losses, decks: [{deck_id, name,
    matches, games, wins, losses, win_rate, reliable, versions: [{version_id,
    current, exact, label, at, matches, games, wins, losses, win_rate, reliable,
    on_play: {games, wins}, on_draw: {games, wins}}]}], elsewhere:
    [{deck_name, matches, wins, losses}], opponents: [{name, matches, wins,
    losses, field_ids}], cards_seen: [{oracle_id, name, matches}], of}
    """
    resolve = _resolver(conn, resolve)
    q = "SELECT * FROM arena_match" + (" WHERE format=?" if fmt else "") + " ORDER BY played_at"
    rows = conn.execute(q, (fmt,) if fmt else ()).fetchall()
    ids: set[int] = set()
    for r in rows:
        ids |= _ids(json.loads(r["deck_cards"])) | set(json.loads(r["opp_cards"]))
    oid = {int(k): v for k, v in (resolve(sorted(ids)) or {}).items() if v} if ids else {}
    cards = _Cards(conn, oid.values())
    lib = _library(conn)
    vinfo = {r[0]: (r[1], r[2], r[3]) for r in conn.execute(
        "SELECT id, reason, label, at FROM deck_version")}
    opp_names = {r[0]: r[1] for r in conn.execute(
        "SELECT id, name FROM field_deck WHERE source='log'")}
    tally, add, rate = _tally, _add, _rate

    total = tally()
    gw_total = 0
    decks: dict[int, dict] = {}
    elsewhere: dict[str, dict] = {}
    opps: dict[str, dict] = {}
    seen: Counter = Counter()
    which_cache: dict[str, dict | None] = {}
    for r in rows:
        games = json.loads(r["games"])
        gw = sum(1 for g in games if g.get("won") is True)
        add(total, r, games)
        gw_total += gw
        key = r["deck_cards"]
        if key not in which_cache:
            which_cache[key] = which_deck(conn, json.loads(key)["main"], oid, lib)
        w = which_cache[key]
        if w and w["same"]:
            d = decks.setdefault(w["deck_id"], {"deck_id": w["deck_id"], "name": w["name"],
                                                "t": tally(), "gw": 0, "versions": {}})
            add(d["t"], r, games)
            d["gw"] += gw
            vk = ("current" if w["current"] else w["version_id"], w["exact"])
            v = d["versions"].setdefault(vk, {"t": tally(), "gw": 0, "w": w})
            add(v["t"], r, games)
            v["gw"] += gw
        else:
            e = elsewhere.setdefault(r["deck_name"] or "(unnamed)",
                                     {"deck_name": r["deck_name"], "matches": 0,
                                      "wins": 0, "losses": 0})
            e["matches"] += 1
            e["wins"] += r["won"] == 1
            e["losses"] += r["won"] == 0
        name = opp_names.get(r["field_ref"]) if r["field_ref"] else "Nothing seen"
        o = opps.setdefault(name or UNPLACED, {"name": name or UNPLACED, "matches": 0,
                                               "wins": 0, "losses": 0, "field_ids": []})
        o["matches"] += 1
        o["wins"] += r["won"] == 1
        o["losses"] += r["won"] == 0
        if r["field_ref"]:
            o["field_ids"].append(r["field_ref"])
        for o_id in {oid[g] for g in json.loads(r["opp_cards"]) if g in oid}:
            if o_id not in cards.basic:
                seen[o_id] += 1

    def version_out(vk, v):
        (which, exact), w = vk, v["w"]
        if which == "current":
            label, at, vid = "your list as it stands", None, w["version_id"]
        else:
            reason, lab, at = vinfo.get(which, (None, None, None))
            label, vid = lab or reason or "a saved version", which
        # Near, not equal: D48 says it is this deck, and this is the closest
        # list it has -- said so, rather than claimed as the list played.
        return {"version_id": vid, "current": which == "current", "exact": exact,
                "label": label if exact else f"close to {label}", "at": at,
                **rate(v["t"], v["gw"])}

    return {
        "format": fmt, "min_games": MIN_GAMES,
        **{k: total[k] for k in ("matches", "games", "wins", "losses")},
        "decks": sorted(({"deck_id": d["deck_id"], "name": d["name"], **rate(d["t"], d["gw"]),
                          "versions": [version_out(k, v) for k, v in d["versions"].items()]}
                         for d in decks.values()), key=lambda d: -d["matches"]),
        "elsewhere": sorted(elsewhere.values(), key=lambda e: -e["matches"]),
        "opponents": sorted(opps.values(), key=lambda o: (-o["matches"], o["name"])),
        "cards_seen": [{"oracle_id": o, "name": cards.name.get(o, o), "matches": n}
                       for o, n in seen.most_common(40)],
        "of": len(rows),
    }


def field_record(conn, fmt: str) -> dict:
    """FieldRecord: the decks a member faced on MTGA in `fmt`, and how they did
    against each -- the "Your field" section on Sideboard's Historic tab
    (brew-merge M7). A read; it writes nothing.

    Counted from the MATCHES, never from the field's rows. On chris, 2026-11-05,
    the field held 12 Historic rows for 7 matches: the 5 log opponents he had
    named (rows 1, 2, 4, 5, 7) each have a `said` twin (rows 8-12), which naming
    writes as the anchor for later placements (D54, `name_opponent`), and the
    other 2 are still "Unplaced". A count over rows read every named deck twice.
    A match counts once, under the name of the row it points at.

    A name is matched case-insensitively, as `name_opponent` and the field's
    rename and merge match it, so "goblins" typed in the dialog and the
    "Goblins" already in the field are one deck. It is SHOWN in the member's
    own spelling: their named or pasted entry's, else the first log row's.

    - `unnamed`: matches whose opponent is still "Unplaced", or showed nothing
      (no row, D56's "Nothing seen"). Named once, they move to `decks`.
    - A "Don't know" opponent (`dropped_at`, U6) is listed nowhere: not a deck,
      not unnamed. Its match still counts in `matches` and `won`, so the table
      can add up to fewer than the record.
    - `won`/`lost` count matches with a known result; `faced` counts them all.
    - Decks sort by most faced, then first faced: on chris that is the order
      he played them, Mono Black Aggro first.

    Counts only, never a rate: 7 matches, one per deck, is not a matchup
    number (MIN_GAMES is 25 games), and nothing here pretends otherwise.

    {format, matches, won, first_at, last_at, decks: [{name, faced, won,
    lost}], unnamed: {faced, won, lost}}
    """
    rows = conn.execute(
        """SELECT m.played_at, m.won, m.field_ref, f.name, f.dropped_at
             FROM arena_match m LEFT JOIN field_deck f ON f.id = m.field_ref
            WHERE m.format = ? ORDER BY m.played_at, m.match_id""", (fmt,)).fetchall()
    spelled = {r[0].lower(): r[0] for r in conn.execute(
        """SELECT name FROM field_deck WHERE format=? AND source IN ('said','paste')
           ORDER BY id""", (fmt,))}
    decks: dict[str, dict] = {}
    unnamed = {"faced": 0, "won": 0, "lost": 0}
    order: dict[str, int] = {}
    for i, r in enumerate(rows):
        name = (r["name"] or "").strip()
        if r["field_ref"] is not None and r["dropped_at"]:
            continue                          # "Don't know": listed nowhere
        if not name or name == UNPLACED:
            t = unnamed
        else:
            key = name.lower()
            order.setdefault(key, i)
            t = decks.setdefault(key, {"name": spelled.get(key, name),
                                       "faced": 0, "won": 0, "lost": 0})
        t["faced"] += 1
        t["won"] += r["won"] == 1
        t["lost"] += r["won"] == 0
    when = [r["played_at"] for r in rows if r["played_at"]]
    return {"format": fmt, "matches": len(rows),
            "won": sum(1 for r in rows if r["won"] == 1),
            "first_at": min(when) if when else None,
            "last_at": max(when) if when else None,
            "decks": [d for _, d in sorted(decks.items(),
                                           key=lambda kv: (-kv[1]["faced"], order[kv[0]]))],
            "unnamed": unnamed}


def opponents(conn, fmt: str | None = None) -> dict:
    """MtgaOpponents: the decks a member faced on MTGA, per format, each name
    with its BUILDS -- the Match log's Opponents section and the naming step's
    list of names (plans/opponents.md D1, D2, O3). A read; it writes nothing.

    Counted from the MATCHES, as `field_record` is: a match counts once, under
    the name its log row carries, and a build counts the matches whose row says
    it was that build (`build_of`). A name with several builds also says how
    many of its matches no build was settled for (D5: placement that couldn't
    tell, nobody asked). Named and pasted decks never met on MTGA are listed
    too, last, so they can be tidied from the same place.

    Counts only, never a rate: Chris's 38 matches spread over 20 names, one
    or two each, and that is not a matchup number (MIN_GAMES is 25 games).

    {formats: [{format, matches, won, first_at, last_at, unnamed: {faced, won,
    lost}, dropped, decks: [{name, faced, won, lost, by, ids, unsettled,
    seen: [ShownCard], builds: [{id, label, own, source, faced, won, lost,
    cards: [ShownCard]}]}]}]}"""
    args = (fmt,) if fmt else ()
    rows = conn.execute(
        """SELECT m.format, m.played_at, m.won, m.field_ref, f.name, f.dropped_at, f.build_of,
                  f.cards FROM arena_match m LEFT JOIN field_deck f ON f.id = m.field_ref
            WHERE m.format IS NOT NULL""" + (" AND m.format=?" if fmt else "")
        + " ORDER BY m.played_at, m.match_id", args).fetchall()
    entries = conn.execute(
        "SELECT * FROM field_deck WHERE source IN ('said','paste')"
        + (" AND format=?" if fmt else "") + " ORDER BY id", args).fetchall()

    def tally():
        return {"faced": 0, "won": 0, "lost": 0}

    def add(t, won):
        t["faced"] += 1
        t["won"] += won == 1
        t["lost"] += won == 0

    def cards_of(r) -> list[dict]:
        cs = json.loads(r["cards"] or "[]")
        if r["source"] == "paste":
            cs = [c for c in cs if c.get("zone", "main") == "main"]
        return list({c["oracle_id"]: c for c in cs if c.get("oracle_id")}.values())

    out: dict[str, dict] = {}
    for r in rows:
        f = out.setdefault(r["format"], {
            "format": r["format"], "matches": 0, "won": 0, "first_at": None, "last_at": None,
            "unnamed": tally(), "dropped": 0, "_decks": {}, "_order": {}})
        f["matches"] += 1
        f["won"] += r["won"] == 1
        if r["played_at"]:
            f["first_at"] = min(f["first_at"] or r["played_at"], r["played_at"])
            f["last_at"] = max(f["last_at"] or "", r["played_at"])
        name = (r["name"] or "").strip()
        if r["field_ref"] is not None and r["dropped_at"]:
            f["dropped"] += 1                        # "Don't know": listed nowhere
            continue
        if not name or name == UNPLACED:
            add(f["unnamed"], r["won"])
            continue
        key = name.lower()
        f["_order"].setdefault(key, len(f["_order"]))
        d = f["_decks"].setdefault(key, {"name": name, "t": tally(), "builds": {},
                                         "loose": tally(), "seen": Counter()})
        add(d["t"], r["won"])
        if r["build_of"] is not None:
            add(d["builds"].setdefault(r["build_of"], tally()), r["won"])
        else:
            add(d["loose"], r["won"])
        for c in json.loads(r["cards"] or "[]"):
            if c.get("oracle_id"):
                d["seen"][(c["oracle_id"], c.get("name") or c["oracle_id"])] += 1

    by_name: dict[tuple[str, str], list] = {}
    for e in entries:
        by_name.setdefault((e["format"], e["name"].lower()), []).append(e)
        out.setdefault(e["format"], {
            "format": e["format"], "matches": 0, "won": 0, "first_at": None, "last_at": None,
            "unnamed": tally(), "dropped": 0, "_decks": {}, "_order": {}})
    oids = [c["oracle_id"] for e in entries for c in cards_of(e)]
    oids += [o for f in out.values() for d in f["_decks"].values() for o, _ in d["seen"]]
    pics = _images(conn, oids)

    formats = []
    for f in out.values():
        decks = f.pop("_decks")
        order = f.pop("_order")
        for (efmt, key), es in by_name.items():
            if efmt == f["format"] and key not in decks:
                decks[key] = {"name": es[0]["name"], "t": tally(), "builds": {}, "loose": tally(),
                              "seen": Counter()}
        listed = []
        for key, d in decks.items():
            es = by_name.get((f["format"], key), [])
            builds = []
            for e in es:
                mine = cards_of(e)
                others = {c["oracle_id"] for x in es if x["id"] != e["id"] for c in cards_of(x)}
                builds.append({
                    "id": e["id"], "label": e["build"], "source": e["source"],
                    "own": [c.get("name") or c["oracle_id"] for c in mine
                            if c["oracle_id"] not in others][:3],
                    "cards": _shown(mine, pics),
                    **d["builds"].get(e["id"], tally())})
            listed.append({
                "name": es[0]["name"] if es else d["name"], **d["t"],
                "by": "you" if es else "whetstone",
                "ids": [e["id"] for e in es],
                "builds": builds,
                "unsettled": d["loose"] if len(es) > 1 and d["loose"]["faced"] else None,
                "seen": [] if es else _shown(
                    [{"oracle_id": o, "name": n} for (o, n), _ in d["seen"].most_common(15)], pics),
                "_k": (-d["t"]["faced"], order.get(key, len(order)), d["name"].lower())})
        listed.sort(key=lambda x: x.pop("_k"))
        formats.append({**f, "decks": listed})
    formats.sort(key=lambda f: (-f["matches"], f["format"]))
    return {"formats": formats}


# ========================================================= the page's shapes
#
# What the three routes and the deck page answer (plans/brew-import.md D59):
# the MTGA section of webapp/src/lib/types.ts is the contract. `web/app.py`
# checks the request and calls these; the shapes are made here, so the adapter
# stays thin and the rules (what is offered, what is warned) are tested here.

# An upload's ceiling, in characters of log text. Chris's first Player.log was
# 4.7 MB for 12 minutes and 3 matches; most of it is start-up and lobby
# chatter, so a long evening of 15 matches lands well under 30 MB, and the two
# files together under 60. Past it, the page is told to send fewer files.
MAX_UPLOAD_CHARS = 60_000_000
MAX_UPLOAD_FILES = 40


def inventory_out(inv: dict | None, at: str | None = None) -> dict | None:
    """`parse`'s {wildcards: {...}, gems, gold, at} -> MtgaInventory, dated."""
    if not inv:
        return None
    wc = inv.get("wildcards") or {}
    return {**{r: int(wc.get(r) or 0) for r in ("mythic", "rare", "uncommon", "common")},
            "gems": inv.get("gems"), "gold": inv.get("gold"), "at": inv.get("at") or at}


def latest_inventory(conn) -> dict | None:
    """Wildcards on hand from the newest upload that carried them (O5). An
    upload whose log had none falls back to an older one, still dated by it:
    wildcards move every session, so the date is the honest part."""
    row = conn.execute("""SELECT at, inventory FROM arena_upload WHERE inventory IS NOT NULL
                           ORDER BY id DESC LIMIT 1""").fetchone()
    return inventory_out(json.loads(row[1]), row[0]) if row else None


def _unplaced(conn, ids=None, limit: int = 10, fmt: str | None = None) -> list[dict]:
    """MtgaUnplaced: log opponents no list placed, newest first, to be named once.

    With the match each one came from -- your deck, the result, the format --
    because one is named by remembering the game, not the card list (U6:
    "the date, your deck and result, and what they showed"). An opponent the
    member said they don't know (`dropped_at`) is never put to them again."""
    q = """SELECT f.id, f.seen_at, f.cards, f.format, m.won, m.bo, m.deck_id, m.deck_name,
                  d.name AS deck
             FROM field_deck f LEFT JOIN arena_match m ON m.field_ref = f.id
             LEFT JOIN deck d ON d.id = m.deck_id
            WHERE f.source='log' AND f.name=? AND f.dropped_at IS NULL"""
    args: list = [UNPLACED]
    if fmt:
        q += " AND f.format=?"
        args.append(fmt)
    if ids is not None:
        ids = [int(i) for i in ids]
        if not ids:
            return []
        q += f" AND f.id IN ({','.join('?' * len(ids))})"
        args += ids
    q += " ORDER BY f.seen_at DESC, f.id DESC LIMIT ?"
    rows = conn.execute(q, (*args, limit)).fetchall()
    pics = _images(conn, [c["oracle_id"] for r in rows for c in json.loads(r[2] or "[]")])
    return [{"field_id": r[0], "played_at": r[1],
             "cards": [c["name"] for c in json.loads(r[2] or "[]")],
             "shown": _shown(json.loads(r[2] or "[]"), pics),
             "format": r[3], "won": None if r[4] is None else bool(r[4]), "bo": r[5],
             "deck": {"deck_id": r[6], "name": r[8]} if r[6] and r[8] else None,
             "deck_name": r[7]}
            for r in rows]


def _images(conn, oids) -> dict[str, str]:
    """{oracle_id: card scan url}, the printing the card viewer shows
    (`edit.printings`): the naming step shows what they played as cards,
    because Chris recognises a card "by art or text before just a card name"
    (plans/opponents.md D2). ~80 KB a scan; one opponent at a time."""
    oids = list(dict.fromkeys(o for o in oids if o))
    if not oids:
        return {}
    from .edit import printings
    try:
        return {o: p["image_normal"] for o, p in printings(conn, oids).items()
                if p.get("image_normal")}
    except sqlite3.OperationalError:           # no printings in a bare test corpus
        return {}


def _shown(cards: list[dict], pics: dict[str, str]) -> list[dict]:
    return [{"oracle_id": c["oracle_id"], "name": c.get("name") or c["oracle_id"],
             "image": pics.get(c["oracle_id"])} for c in cards if c.get("oracle_id")]


def status(conn) -> dict:
    """MtgaStatus: the line under "Add your MTGA log" on the Brew page."""
    last = conn.execute("SELECT at, matches_new FROM arena_upload ORDER BY id DESC LIMIT 1").fetchone()
    n, won, lost = conn.execute(
        "SELECT COUNT(*), SUM(won = 1), SUM(won = 0) FROM arena_match").fetchone()
    to_name = conn.execute("""SELECT COUNT(*) FROM field_deck WHERE source='log'
                               AND name=? AND dropped_at IS NULL""", (UNPLACED,)).fetchone()[0]
    return {"last": {"at": last[0], "added": last[1]} if last else None,
            "matches": n, "record": {"won": won or 0, "lost": lost or 0},
            "unplaced": _unplaced(conn), "to_name": to_name,
            "inventory": latest_inventory(conn)}


def _version_label(w: dict | None, labels: dict) -> str | None:
    """None for the deck's current list (the contract's "as it stands");
    otherwise the version's label, or "close to …" when D48 says it is this
    deck and the nearest version is not equal to what was played."""
    if not w or w.get("current"):
        return None
    label = labels.get(w.get("version_id")) or "a saved version"
    return label if w.get("exact") else f"close to {label}"


def _labels(conn) -> dict[int, str]:
    return {r[0]: r[2] or r[1] for r in conn.execute("SELECT id, reason, label FROM deck_version")}


def _decklist(d: dict, names: dict[int, str]) -> str | None:
    """A played or saved list as text the import reads (Arena's own dialect:
    `Deck` / `Sideboard`). None when a card has no name from any source: a
    list written without it would import one card short and say nothing."""
    out = []
    for zone, head in (("main", "Deck"), ("side", "Sideboard")):
        lines = []
        for g, q in (d.get(zone) or {}).items():
            n = names.get(int(g))
            if not n:
                return None
            lines.append(f"{int(q)} {n}")
        if lines:
            out += ([""] if out else []) + [head] + sorted(lines, key=lambda l: l.split(" ", 1)[1])
    return "\n".join(out) if out else None


def upload(conn, files: list[tuple[str, str]], *, resolve=None, at: str | None = None) -> dict:
    """MtgaUpload: read the files, store what they hold, say what came in.

    The text is parsed in memory and dropped (D50): nothing here writes it,
    prints it or returns it. `warnings` are sentences for a Magic player, and
    each one is there because of something a real log did:
    - Chris's first `Player-prev.log` held 15 entries and no game at all, which
      is normal for a short session -- so "no games" is judged over the whole
      upload, never file by file;
    - his `Player.log` said `DETAILED LOGS: DISABLED` and held all 3 matches
      (the marker is written at launch), so the Detailed Logs advice is given
      only when the upload holds no game, never on the marker alone;
    - `[Message summarized]` gaps were 0 in that log, so they are worth a
      sentence when they do appear: an opponent's cards may be missing.
    """
    at = at or _now()
    parsed = parse(files)
    finfo = parsed["files"]
    warnings: list[str] = []
    not_logs = [f["name"] for f in finfo if not f["entries"]]
    if len(not_logs) == len(finfo):
        return {"added": 0, "already": 0, "unfinished": 0,
                "record": {"won": 0, "lost": 0, "unknown": 0}, "matches": [],
                "bring_in": [], "unplaced": [], "unread": 0, "inventory": None,
                "account_changed": False,
                "warnings": ["That doesn't look like an MTGA log. Choose Player.log (and "
                             "Player-prev.log) from MTGA's Logs folder."]}
    for fname in not_logs:
        warnings.append(f"{fname} doesn't look like an MTGA log, so it was left out.")
    if not sum(f["game_states"] for f in finfo) and not parsed["matches"]:
        if any(f["detailed"] is False for f in finfo):
            warnings.append(
                "MTGA wrote no games into this log because Detailed Logs is off. Turn it "
                "on in MTGA under Options → Account → Detailed Logs (Plugin Support), "
                "restart MTGA and play: games from before that can't be read.")
        else:
            warnings.append(
                "This log holds no games. MTGA starts a new Player.log every time it "
                "opens, so add it after you play and before you open MTGA again.")
    res = ingest(conn, parsed, resolve=resolve, at=at)
    resolve = _resolver(conn, resolve)
    labels = _labels(conn)

    matches = [{"match_id": m["match_id"], "played_at": m["played_at"], "format": m["format"],
                "bo": m["bo"], "won": m["won"], "deck_name": m["deck_name"],
                "deck": m["deck"] and {"deck_id": m["deck"]["deck_id"], "name": m["deck"]["name"],
                                       "version_label": _version_label(m["deck"], labels),
                                       "exact": m["deck"]["exact"]},
                "opponent": m["opponent"] and m["opponent"]["name"]}
               for m in res["matches"]]

    # D51: offered, never imported. Only a list that IS a deck in one of this
    # engine's formats (a Historic or Standard list at full size): Alchemy and
    # Explorer have no format here to import into, and a half-built list in
    # the deck builder is not a deck anyone asked to bring in.
    from . import formats as FM
    by_id = {d["arena_id"]: d for d in parsed.get("decks") or []}
    offer = [d for d in res["decks_not_here"]
             if d["format"] and d["arena_id"] in by_id
             and d["cards"] >= FM.get(d["format"]).deck_size]
    bring_in = []
    if offer:
        ids = sorted({int(g) for d in offer for z in ("main", "side")
                      for g in by_id[d["arena_id"]].get(z) or {}})
        oid = {int(k): v for k, v in (resolve(ids) or {}).items() if v}
        cards = _Cards(conn, oid.values())
        names = {g: cards.name[o] for g, o in oid.items() if o in cards.name}
        missing = [g for g in ids if g not in names]
        if missing:
            try:
                from .arenacards import names_for
                names |= {int(k): v for k, v in names_for(conn, missing).items() if v}
            except Exception:       # no arena_card table yet: those lists wait
                pass
        for d in offer:
            text = _decklist(by_id[d["arena_id"]], names)
            if text:
                c = d["closest"]
                bring_in.append({"arena_id": d["arena_id"], "name": d["name"],
                                 "format": d["format"], "main": d["cards"], "text": text,
                                 "closest": c and {k: c[k] for k in ("deck_id", "name", "common")}})

    unplaced_ids = [m["opponent"]["field_id"] for m in res["matches"]
                    if m["opponent"] and m["opponent"]["name"] == UNPLACED]
    if res["incomplete"]:
        n = res["incomplete"]
        warnings.append(f"{n} match{'es were' if n > 1 else ' was'} still being played when "
                        "this log ends. Add the log again after your next session to count "
                        f"{'them' if n > 1 else 'it'}.")
    other = sum(1 for m in res["matches"] if not m["format"])
    if other:
        warnings.append(f"{other} of these matches {'were' if other > 1 else 'was'} in a queue "
                        "Whetstone doesn't measure (like Alchemy, Explorer or Brawl): counted, "
                        "but not added to your field.")
    gaps = sum(f["summarized"] for f in finfo)
    if gaps and res["matches"]:
        warnings.append("MTGA shortened some game updates in this log, so a card or two an "
                        "opponent showed may be missing.")
    if res["account"]["changed"]:
        warnings.append("This log is from a different MTGA account than the logs you added "
                        "before.")
    if res["partial"]:
        n = res["partial"]
        warnings.append(f"Whetstone couldn't follow every turn of {n} game{'s' if n > 1 else ''}. "
                        f"{'Their results count' if n > 1 else 'Its result counts'}, and "
                        f"{'their' if n > 1 else 'its'} turn-by-turn record is marked as "
                        "incomplete.")
    return {"added": res["new"], "already": res["already"], "unfinished": res["incomplete"],
            "recorded": res["recorded"],
            "record": res["record"], "matches": matches, "bring_in": bring_in,
            "unplaced": _unplaced(conn, unplaced_ids, limit=len(unplaced_ids) or 1),
            "unread": res["unread"],
            "inventory": inventory_out(parsed.get("inventory"), at),
            "account_changed": res["account"]["changed"], "warnings": warnings}


def named(conn, field_id: int, name: str, *, build=None, label: str | None = None,
          resolve=None) -> dict:
    """MtgaNamed. KeyError for a row that is not from the log, ValueError for
    an empty name or a build that isn't the name's: the route's 404 and 400."""
    r = name_opponent(conn, field_id, name, build=build, label=label, resolve=resolve)
    return {"field_id": r["field_id"], "name": r["name"], "placed": r["placed"],
            "build": r["build"], "new_build": r["new_build"]}


def _placed(conn, rows, resolve) -> list[tuple]:
    """(match, `which_deck`) for each match that played one of the member's
    decks (D48's `same`), read from the cards as things stand -- the reading
    `for_deck` and `week_records` share, so the deck page's "on MTGA" line
    and the Decks tile can never credit a match to two different decks. A
    match whose list is no deck of theirs is left out."""
    ids: set[int] = set()
    for r in rows:
        ids |= _ids(json.loads(r["deck_cards"]))
    oid = {int(k): v for k, v in (resolve(sorted(ids)) or {}).items() if v} if ids else {}
    lib = _library(conn)
    cache: dict[str, dict | None] = {}
    out = []
    for r in rows:
        k = r["deck_cards"]
        if k not in cache:
            cache[k] = which_deck(conn, json.loads(k)["main"], oid, lib)
        w = cache[k]
        if w and w["same"]:
            out.append((r, w))
    return out


# M13's window. Rolling, not a calendar week: "this week" would read 0-0 on
# a Monday morning after thirty matches on Sunday.
WEEK_DAYS = 7


def week_records(conn, *, days: int = WEEK_DAYS, now: datetime | None = None,
                 resolve=None) -> dict[int, dict]:
    """{deck_id: {matches, won, lost}}: each deck's MTGA record over the last
    `days` days, for its tile on the Decks page (M13, Chris 2026-11-05). A
    deck with no match in the window is absent, so its tile says nothing.

    A raw record, never a win rate. One week is a handful of matches --
    Chris's first log held 6 for deck 217 (3-3) -- and `MIN_GAMES` (25) is
    the floor for a rate anywhere in this module; a tile is no place to
    print the noise the deck page refuses to.

    Counted in MATCHES, as the deck page's "on MTGA" line counts them
    (`_add`: a match with no result is a match, neither won nor lost), each
    match credited to the deck `_placed` reads it as -- which is `for_deck`'s
    reading, so the tile and the deck page agree. One query for every deck:
    the matches in the window, read once. Played times are ISO UTC
    (`_when`), so the window is a string comparison."""
    since = ((now or datetime.now(timezone.utc)) - timedelta(days=days)) \
        .strftime("%Y-%m-%dT%H:%M:%SZ")
    rows = conn.execute("SELECT * FROM arena_match WHERE played_at >= ? ORDER BY played_at",
                        (since,)).fetchall()
    if not rows:
        return {}
    tally: dict[int, dict] = {}
    for r, w in _placed(conn, rows, _resolver(conn, resolve)):
        _add(tally.setdefault(w["deck_id"], _tally()), r, [])
    return {did: {"matches": t["matches"], "won": t["wins"], "lost": t["losses"]}
            for did, t in tally.items()}


def for_deck(conn, deck_id: int, *, resolve=None, recent: int = 20) -> dict | None:
    """DeckMtga: one deck's results on MTGA, for the "on MTGA" line (D57, D59).

    The deck page's bundle is also every edit's answer, so this returns at
    once for a member with no matches, and reads the deck and version of
    each match from the cards as things stand -- the same reading `results`
    makes. None when no match MTGA played is this deck (D48 against the deck
    and every version).

    `behind` is the one sentence the live test asked for: deck 217 was applied
    on 2026-10-14, and the list MTGA played on 10/16 was v5, "before
    applying" -- the Apply had not reached MTGA. It is set when the most
    recent match is nearest to a saved VERSION rather than the list as it
    stands.
    """
    rows = conn.execute("""SELECT * FROM arena_match
                            ORDER BY played_at DESC, match_id DESC""").fetchall()
    if not rows:
        return None
    resolve = _resolver(conn, resolve)
    mine = [(r, w) for r, w in _placed(conn, rows, resolve) if w["deck_id"] == deck_id]
    if not mine:
        return None
    labels = _labels(conn)
    at_of = {r[0]: r[1] for r in conn.execute("SELECT id, at FROM deck_version")}
    total, gw_total, versions = _tally(), 0, {}
    for r, w in mine:
        games = json.loads(r["games"])
        gw = sum(1 for g in games if g.get("won") is True)
        _add(total, r, games)
        gw_total += gw
        vk = ("current" if w["current"] else w["version_id"], w["exact"])
        v = versions.setdefault(vk, {"t": _tally(), "w": w})
        _add(v["t"], r, games)
    rated = _rate(total, gw_total)

    opp_ids = {g for r, _ in mine[:recent] for g in json.loads(r["opp_cards"])}
    o2 = {int(k): v for k, v in (resolve(sorted(opp_ids)) or {}).items() if v} if opp_ids else {}
    cards = _Cards(conn, o2.values())
    field = {r[0]: (r[1], json.loads(r[2] or "[]")) for r in conn.execute(
        "SELECT id, name, cards FROM field_deck WHERE source='log'")}
    out_recent = []
    for r, w in mine[:recent]:
        games = json.loads(r["games"])
        g1 = games[0] if games else {}
        opp = json.loads(r["opp_cards"])
        if r["field_ref"] in field:
            who, shown = field[r["field_ref"]][0], [c["name"] for c in field[r["field_ref"]][1]]
        else:
            shown = sorted({cards.name[o2[g]] for g in opp if g in o2
                            and o2[g] not in cards.basic and o2[g] in cards.name})
            who = UNPLACED if shown else None
        out_recent.append({"match_id": r["match_id"], "played_at": r["played_at"], "bo": r["bo"],
                           "won": None if r["won"] is None else bool(r["won"]),
                           "on_play": g1.get("on_play"), "turns": int(g1.get("turns") or 0),
                           "version_label": _version_label(w, labels),
                           "opponent": who, "opp_cards": shown})
    last = mine[0][1]
    return {
        **{k: rated[k] for k in ("matches", "games", "wins", "losses", "win_rate", "reliable",
                                 "on_play", "on_draw")},
        "min_games": MIN_GAMES,
        "versions": [{"version_id": None if which == "current" else which,
                      "current": which == "current", "exact": exact,
                      "label": (_version_label(v["w"], labels) if which != "current"
                                else "your list as it stands"),
                      "at": None if which == "current" else at_of.get(which),
                      **{k: v["t"][k] for k in ("matches", "games", "wins", "losses")}}
                     for (which, exact), v in versions.items()],
        "behind": None if last["current"] else {
            "label": _version_label(last, labels), "at": at_of.get(last["version_id"])},
        "recent": out_recent,
    }

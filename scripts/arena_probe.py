#!/usr/bin/env python3
"""P0 of plans/brew-import.md: what Chris's real MTG Arena logs hold.

    .venv/bin/python scripts/arena_probe.py data/raw/arena/            # a folder
    .venv/bin/python scripts/arena_probe.py Player.log Player-prev.log  # files
    ... --json data/raw/arena/probe.json   # the derived facts, for a later session

READ-ONLY, and it never prints who anyone is. A log carries the account's auth
token (`Updated account. DisplayName:…, AccountID:…, Token:…`), session ids,
and both players' names (plans/brew-import.md D50). This prints none of them:
an account is counted by a hash of its id, and players are "you" and "them".
The corpus and the member's deck file are opened `mode=ro`.

Nothing here is the app's parser. It exists to answer, from real files, the
questions O3–O6 wait on: which matches and decks the logs hold, what an
opponent shows, and how many Arena card ids this engine can name. The shapes
it reads are the ones the 2025–26 parsers read (17lands' `mtga_follower.py`,
manasight-parser, MTGA-Tapps; sources in the plan), so the first thing a real
log can do is prove them wrong -- read the "unparsed" counts before trusting
the rest.

Card ids. Arena's `grpId` is Scryfall's `arena_id`, but on 2026-10-16 Scryfall
had none for 747 Historic-legal Arena cards, 268 of them FRA, the newest set.
So a name comes from Scryfall first and from Arena's own card database
(`Raw_CardDatabase_*.mtga`, SQLite, found among the arguments) second, and
that name goes through the same resolver every paste uses (`names.py`).
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from decksmith import db, names  # noqa: E402
from decksmith.scryfall import RAW_DIR  # noqa: E402

# An entry starts at one of these headers; everything until the next is its
# body (the JSON often sits on the line after the header).
_HEADER = re.compile(r"^\[(UnityCrossThreadLogger|Client GRE)\]")
_TIMED = re.compile(r"^\[(?:UnityCrossThreadLogger|Client GRE)\](\d[\d:/ .-]+(?:AM|PM)?)")
_JSON_START = re.compile(r"[\[{]")
_ACCOUNT = re.compile(r"Updated account\. DisplayName:.*?, AccountID:([^,\s]+)")
_DECODER = json.JSONDecoder()

# Face-down placeholders and hidden cards carry no identity (manasight, Tapps).
_NO_CARD = {0, 3}
_CARD_OBJECTS = {"GameObjectType_Card", "GameObjectType_SplitCard"}


def _payload(obj):
    """Arena double-encodes: `request` / `payload` hold JSON inside a string."""
    if not isinstance(obj, dict) or "clientToMatchServiceMessageType" in obj:
        return obj
    for key in ("payload", "Payload", "request"):
        if key in obj:
            inner = obj[key]
            if isinstance(inner, str):
                try:
                    inner = json.loads(inner)
                except ValueError:
                    return obj
            return _payload(inner)
    return obj


def _counts(entries) -> Counter:
    """{cardId, quantity} rows (API messages) or a flat id list (GRE) -> Counter."""
    c: Counter = Counter()
    for e in entries or []:
        if isinstance(e, dict):
            c[int(e.get("cardId") or e.get("grpId") or 0)] += int(e.get("quantity") or 1)
        else:
            c[int(e)] += 1
    c.pop(0, None)
    return c


class Probe:
    def __init__(self):
        self.files: list[dict] = []
        self.matches: dict[str, dict] = {}      # matchId -> match, first file wins
        self.accounts: set[str] = set()
        self.decks_named: dict[str, str] = {}   # Arena DeckId -> name
        self.deck_lists: dict[str, Counter] = {}  # Arena DeckId -> main deck
        self.last_set_deck: dict[str, dict] = {}  # eventId -> last EventSetDeck
        self.inventory: dict | None = None
        self.rank: dict | None = None
        self.starthook_decks = 0
        self.summary_formats: Counter = Counter()  # Arena deck format -> decks
        self.upserts: set[str] = set()   # decks saved in full this session
        self.unparsed = Counter()
        # MEASURED on Chris's first real log (2026-10-16): the GRE's
        # ConnectResp, which carries the deck, lands ~1s BEFORE the room event
        # that names the new match. Attached to "the current match" it went to
        # the previous one: every deck in the log read one match late. It is
        # held here until the next match starts.
        self._pending: dict | None = None

    # ------------------------------------------------------------- reading
    def read(self, path: Path):
        info = {"file": path.name, "bytes": path.stat().st_size, "detailed": None,
                "entries": 0, "first": None, "last": None, "summarized": 0,
                "matches": 0, "game_states": 0}
        self.files.append(info)
        self._file, self._seat, self._match, self._pending = info, None, None, None
        buf: list[str] = []
        with open(path, encoding="utf-8", errors="replace") as fh:
            for raw in fh:
                line = raw.rstrip("\n")
                if line.startswith("DETAILED LOGS:"):
                    info["detailed"] = "ENABLED" in line
                m = _ACCOUNT.search(line)
                if m:
                    self.accounts.add(hashlib.sha256(m.group(1).encode()).hexdigest()[:8])
                if "Message summarized" in line:
                    info["summarized"] += 1
                if _HEADER.match(line):
                    self._entry(buf)
                    buf = [line]
                    t = _TIMED.match(line)
                    if t:
                        info["first"] = info["first"] or t.group(1).strip()
                        info["last"] = t.group(1).strip()
                else:
                    buf.append(line)
        self._entry(buf)

    def _entry(self, buf: list[str]):
        if not buf:
            return
        text = "\n".join(buf)
        head = _HEADER.sub("", buf[0], count=1)
        m = _JSON_START.search(text, len(buf[0]) - len(head))
        if not m:
            return
        label = text[:m.start()]
        try:
            obj, _ = _DECODER.raw_decode(text, m.start())
        except ValueError:
            if "{" in text:
                self.unparsed["json"] += 1
            return
        self._file["entries"] += 1
        try:
            self._dispatch(label, _payload(obj))
        except (KeyError, TypeError, ValueError, AttributeError) as e:
            self.unparsed[f"{type(e).__name__} in {label.strip()[-40:] or 'entry'}"] += 1

    # ------------------------------------------------------------ dispatch
    def _dispatch(self, label: str, obj):
        if not isinstance(obj, dict):
            return
        if "matchGameRoomStateChangedEvent" in obj:
            self._room(obj["matchGameRoomStateChangedEvent"].get("gameRoomInfo") or {})
        elif "greToClientEvent" in obj:
            for msg in obj["greToClientEvent"].get("greToClientMessages") or []:
                self._gre(msg)
        elif obj.get("clientToMatchServiceMessageType"):
            p = obj.get("payload") or {}
            if isinstance(p, dict) and p.get("type") == "ClientMessageType_SubmitDeckResp":
                deck = (p.get("submitDeckResp") or {}).get("deck") or {}
                self._game_deck(deck.get("deckCards"), deck.get("sideboardCards"), "sideboarded")
        elif "EventSetDeck" in label or "Event_SetDeck" in label:
            self._set_deck(obj)
        elif "DeckUpsertDeck" in label:
            # A deck saved in the deck builder, sent in full. StartHook's
            # DeckSummaries carry names and formats only (161 decks, no
            # cards, on the first real log), so this and EventSetDeck are
            # the only full lists a log gives (D51's sync source).
            s = obj.get("Summary") or {}
            if s.get("DeckId") and (obj.get("Deck") or {}).get("MainDeck"):
                self.decks_named[s["DeckId"]] = s.get("Name") or s["DeckId"]
                self.deck_lists[s["DeckId"]] = _counts(obj["Deck"]["MainDeck"])
                self.upserts.add(s["DeckId"])
        elif "EventGetCourses" in label or "Event_GetCourses" in label:
            for c in obj.get("Courses") or []:
                s = c.get("CourseDeckSummary") or {}
                if s.get("DeckId") and s.get("Name"):
                    self.decks_named[s["DeckId"]] = s["Name"]
                    if c.get("CourseDeck"):
                        self.deck_lists[s["DeckId"]] = _counts(c["CourseDeck"].get("MainDeck"))
        elif "RankGetCombinedRankInfo" in label or "Rank_GetCombinedRankInfo" in label:
            self.rank = {k: obj.get(k) for k in ("constructedClass", "constructedLevel",
                                                 "constructedMatchesWon", "constructedMatchesLost")
                         if k in obj}
        if "StartHook" in label:
            self._start_hook(obj)
        inv = obj.get("InventoryInfo") or obj.get("DTO_InventoryInfo")
        if isinstance(inv, dict) and any(k.startswith("WildCard") for k in inv):
            self.inventory = {k: inv.get(k) for k in ("WildCardCommons", "WildCardUnCommons",
                                                       "WildCardRares", "WildCardMythics",
                                                       "Gems", "Gold") if k in inv}

    def _start_hook(self, obj: dict):
        decks = obj.get("Decks") or obj.get("DecksInternal") or {}
        summaries = obj.get("DeckSummaries") or []
        if isinstance(decks, dict) and decks:
            self.starthook_decks = max(self.starthook_decks, len(decks))
            for did, d in decks.items():
                if isinstance(d, dict) and d.get("MainDeck"):
                    self.deck_lists[did] = _counts(d["MainDeck"])
        if isinstance(summaries, list) and summaries:
            self.summary_formats = Counter(
                next((a.get("value") for a in s.get("Attributes") or []
                      if a.get("name") == "Format"), None) or "?" for s in summaries)
        for s in summaries if isinstance(summaries, list) else []:
            did = s.get("DeckId") or s.get("DeckIdInternal")
            if did and s.get("Name"):
                self.decks_named[did] = s["Name"]

    def _set_deck(self, obj: dict):
        s = obj.get("Summary") or {}
        fmt = next((a.get("value") for a in s.get("Attributes") or []
                    if a.get("name") == "Format"), None)
        main = _counts((obj.get("Deck") or {}).get("MainDeck"))
        if s.get("DeckId"):
            if s.get("Name"):
                self.decks_named[s["DeckId"]] = s["Name"]
            self.deck_lists[s["DeckId"]] = main
        self.last_set_deck[obj.get("EventName") or ""] = {
            "deck_id": s.get("DeckId"), "name": s.get("Name"), "format": fmt, "main": main}

    # ------------------------------------------------------------ matches
    def _seen_elsewhere(self, mid: str) -> bool:
        """A match already completed in an earlier file is skipped, not merged:
        `Player-prev.log` and the dated archive hold the same session, and a
        second reading would count its sideboarding as extra games."""
        m = self.matches.get(mid)
        return bool(m and m["completed"] and m["file"] != self._file["file"])

    def _get_match(self, mid: str) -> dict:
        if mid not in self.matches:
            self.matches[mid] = {
                "file": self._file["file"], "event": None, "seat": None, "teams": {},
                "bo3": False, "result": None, "games": {}, "deck": None,
                "deck_name": None, "deck_format": None, "opp_cards": set(),
                "opp_seen_by_game": defaultdict(set), "completed": False}
            self._file["matches"] += 1
            if self._pending is not None:
                self.matches[mid]["seat"] = self._pending.pop("seat", None)
                self._game(self.matches[mid], 1)["deck"] = self._pending
                self.matches[mid]["deck"] = self._pending
                self._pending = None
        return self.matches[mid]

    def _room(self, info: dict):
        cfg = info.get("gameRoomConfig") or {}
        mid = cfg.get("matchId")
        if not mid:
            return
        if self._seen_elsewhere(mid):
            self._match = None
            return
        m = self._get_match(mid)
        self._match = m
        players = cfg.get("reservedPlayers") or []
        m["event"] = cfg.get("eventId") or next((p.get("eventId") for p in players
                                                 if p.get("eventId")), m["event"])
        for p in players:
            if p.get("systemSeatId") is not None:
                m["teams"][p["systemSeatId"]] = p.get("teamId")
        sd = self.last_set_deck.get(m["event"] or "")
        if sd and not m["deck_name"]:
            m["deck_name"], m["deck_format"] = sd["name"], sd["format"]
        final = info.get("finalMatchResult")
        if final:
            m["completed"] = True
            for r in final.get("resultList") or []:
                if r.get("scope") == "MatchScope_Match":
                    m["result"] = r.get("winningTeamId")

    def _game(self, m: dict, n: int) -> dict:
        return m["games"].setdefault(n, {"winner": None, "turns": 0, "first": None,
                                         "mulligans": 0, "deck": None})

    def _game_deck(self, main, side, how):
        m = self._match
        if m is None:
            return
        n = max(m["games"]) + 1 if m["games"] else 1
        self._game(m, n)["deck"] = {"main": _counts(main), "side": _counts(side), "how": how}
        if m["deck"] is None:
            m["deck"] = self._game(m, n)["deck"]

    def _gre(self, msg: dict):
        t = msg.get("type")
        seats = msg.get("systemSeatIds") or []
        if t == "GREMessageType_ConnectResp":
            if seats:
                self._seat = seats[0]
            dm = (msg.get("connectResp") or {}).get("deckMessage") or {}
            deck = {"main": _counts(dm.get("deckCards")),
                    "side": _counts(dm.get("sideboardCards")), "how": "connect"}
            m = self._match
            if m is not None and not m["completed"]:
                # A later game of a match already running (a reconnect, or
                # Bo3): the deck belongs to the next game without one.
                n = next((k for k, g in sorted(m["games"].items()) if g["deck"] is None),
                         max(m["games"]) + 1 if m["games"] else 1)
                self._game(m, n)["deck"] = deck
                m["deck"] = m["deck"] or deck
                m["seat"] = m["seat"] or self._seat
            else:
                self._pending = {**deck, "seat": self._seat}
            return
        if t not in ("GREMessageType_GameStateMessage", "GREMessageType_QueuedGameStateMessage"):
            return
        if seats:
            self._seat = seats[0]
        self._file["game_states"] += 1
        gsm = msg.get("gameStateMessage") or {}
        gi = gsm.get("gameInfo") or {}
        mid = gi.get("matchID")
        if mid:
            self._match = None if self._seen_elsewhere(mid) else self._get_match(mid)
        m = self._match
        if m is None:
            return
        if self._seat is not None and m["seat"] is None:
            m["seat"] = self._seat
        if "Best2of3" in (gi.get("matchWinCondition") or ""):
            m["bo3"] = True
        n = gi.get("gameNumber") or (max(m["games"]) if m["games"] else 1)
        if n > 1:
            m["bo3"] = True
        g = self._game(m, n)
        ti = gsm.get("turnInfo") or {}
        if ti.get("turnNumber"):
            g["turns"] = max(g["turns"], ti["turnNumber"])
            if ti["turnNumber"] == 1 and g["first"] is None and ti.get("activePlayer"):
                g["first"] = ti["activePlayer"]
        for p in gsm.get("players") or []:
            if p.get("systemSeatNumber") == m["seat"]:
                g["mulligans"] = max(g["mulligans"], p.get("mulliganCount") or 0)
        if gi.get("stage") == "GameStage_GameOver":
            for r in gi.get("results") or []:
                if r.get("scope") == "MatchScope_Game":
                    g["winner"] = r.get("winningTeamId")
        for o in gsm.get("gameObjects") or []:
            if o.get("type") not in _CARD_OBJECTS or o.get("isFacedown"):
                continue
            if o.get("visibility") == "Visibility_Private":
                continue
            gid = o.get("overlayGrpId") or o.get("grpId")
            owner = o.get("ownerSeatId")
            if gid in _NO_CARD or owner is None or m["seat"] is None or owner == m["seat"]:
                continue
            m["opp_cards"].add(int(gid))
            m["opp_seen_by_game"][n].add(int(gid))


# ------------------------------------------------------------- card names

def scryfall_arena_ids() -> dict[int, str]:
    """arena_id -> oracle_id from the newest Scryfall dump on disk."""
    dumps = sorted(RAW_DIR.glob("default_cards-*.jsonl.gz"))
    if not dumps:
        return {}
    out: dict[int, str] = {}
    with gzip.open(dumps[-1], "rt", encoding="utf-8") as fh:
        for line in fh:
            if '"arena_id"' not in line:
                continue
            c = json.loads(line.strip().rstrip(","))
            oid = c.get("oracle_id") or ((c.get("card_faces") or [{}])[0].get("oracle_id"))
            if oid:
                out[int(c["arena_id"])] = oid
    return out


_MARKUP = re.compile(r"<[^>]+>")


def arena_db_names(paths: list[Path]) -> dict[int, str]:
    """GrpId -> English name from Arena's own card database (newest file wins).
    Cards.TitleId joins Localizations_enUS.LocId; Formatted = 0 is the clean
    variant where one exists (mtga-mcp's reading)."""
    out: dict[int, str] = {}
    for p in sorted(paths, key=lambda x: x.stat().st_mtime):
        con = sqlite3.connect(f"file:{p}?mode=ro&immutable=1", uri=True)
        try:
            rows = con.execute(
                """SELECT c.GrpId, l.Loc, l.Formatted FROM Cards c
                   JOIN Localizations_enUS l ON l.LocId = c.TitleId
                   WHERE COALESCE(c.IsToken, 0) = 0 AND l.Loc IS NOT NULL AND l.Loc <> ''
                   ORDER BY l.Formatted DESC""").fetchall()
        except sqlite3.Error as e:
            print(f"  ! {p.name}: not the expected card database ({e})")
            continue
        finally:
            con.close()
        for gid, loc, _ in rows:      # Formatted=0 rows come last and win
            out[int(gid)] = _MARKUP.sub("", loc).strip()
    return out


# ------------------------------------------------------------------ report

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("paths", nargs="+", type=Path)
    ap.add_argument("--user", default="chris", help="whose decks D48 matches against")
    ap.add_argument("--json", type=Path, help="write the derived facts here")
    a = ap.parse_args()

    logs: list[Path] = []
    cards_dbs: list[Path] = []
    for p in a.paths:
        items = sorted(p.rglob("*")) if p.is_dir() else [p]
        for f in items:
            if f.is_file() and f.suffix == ".log":
                logs.append(f)
            elif f.is_file() and f.name.startswith("Raw_CardDatabase") and f.suffix == ".mtga":
                cards_dbs.append(f)
    if not logs:
        print("no .log files found")
        return 1
    # Player.log first, then -prev, then the dated archives: a match in two
    # files keeps its first reading.
    logs.sort(key=lambda f: (0 if f.name == "Player.log" else
                             1 if f.name == "Player-prev.log" else 2, f.name))

    pr = Probe()
    for f in logs:
        pr.read(f)

    print("FILES")
    for i in pr.files:
        # The marker is written at LAUNCH. Chris's first log said DISABLED and
        # still held 3 matches of game data, because the setting was turned
        # on after Arena started -- so report both, and trust the second.
        det = {True: "marker ON", False: "marker OFF at launch",
               None: "no marker"}[i["detailed"]]
        print(f"  {i['file']}: {i['bytes']/1e6:.1f} MB, {det}, "
              f"{i['game_states']} game-state messages, {i['entries']} entries, "
              f"{i['matches']} new matches, {i['summarized']} summarized, "
              f"{i['first'] or '?'} -> {i['last'] or '?'}")
    print(f"  accounts seen: {len(pr.accounts)}")
    if pr.unparsed:
        print(f"  UNPARSED: {dict(pr.unparsed.most_common(8))}")

    # --- names for every id the logs mention
    ids: set[int] = set()
    for m in pr.matches.values():
        ids |= m["opp_cards"]
        for g in m["games"].values():
            if g["deck"]:
                ids |= set(g["deck"]["main"]) | set(g["deck"]["side"])
    for c in pr.deck_lists.values():
        ids |= set(c)
    sf = scryfall_arena_ids()
    ar = arena_db_names(cards_dbs)
    shared = db.connect_shared()
    idx = names.index(shared)
    oid_name = {r[0]: r[1] for r in shared.execute("SELECT oracle_id, name FROM corpus.card")}
    resolved: dict[int, str] = {}
    via = Counter()
    unresolved: dict[int, str | None] = {}
    for gid in ids:
        if gid in sf:
            resolved[gid] = sf[gid]
            via["scryfall"] += 1
        elif gid in ar and names.resolve_in(idx, ar[gid]):
            resolved[gid] = names.resolve_in(idx, ar[gid])
            via["arena db"] += 1
        else:
            unresolved[gid] = ar.get(gid)
            via["neither"] += 1

    def nm(gid: int) -> str:
        return oid_name.get(resolved.get(gid), unresolved.get(gid) or f"#{gid}")

    # --- the member's decks, for D48
    ud = sqlite3.connect(f"file:{db.user_path(a.user)}?mode=ro", uri=True)
    mine: dict[int, tuple[str, Counter]] = {}
    brews = {r[0] for r in ud.execute("SELECT deck_id FROM brew")}
    for did, dname, oid, q in ud.execute(
            """SELECT d.id, d.name, c.oracle_id, c.quantity FROM deck d
               JOIN deck_card c ON c.deck_id = d.id WHERE c.zone = 'main'"""):
        mine.setdefault(did, (dname, Counter()))[1][oid] += q

    def d48(main: Counter) -> str:
        want = Counter()
        for gid, q in main.items():
            if gid in resolved:
                want[resolved[gid]] += q
        size = sum(main.values())
        # A tie goes to the ORIGINAL, not its brew: after an Apply the two hold
        # the same list (217 and 218 on 2026-10-16), and the deck a player
        # plays is the one on their Decks list (D43).
        best = max(((sum((want & c).values()), did not in brews, -did, did, n)
                    for did, (n, c) in mine.items()), default=(0, 0, 0, None, None))
        same = size and best[0] >= size * 50 / 60
        return (f"{'SAME as' if same else 'closest:'} deck {best[3]} {best[4]!r} "
                f"({best[0]}/{size} main in common)") if best[3] else "no decks to match"

    done = [m for m in pr.matches.values() if m["completed"]]
    print(f"\nMATCHES: {len(pr.matches)} seen, {len(done)} completed")
    wins = 0
    def known(a, b, yes: str, no: str) -> str:
        # Unknown on either side is "?": None == None would read as a win.
        return "?" if a is None or b is None else yes if a == b else no

    for mid, m in pr.matches.items():
        team = m["teams"].get(m["seat"])
        res = known(m["result"], team, "WIN", "loss")
        wins += res == "WIN"
        games = " ".join(
            f"g{n}:{known(g['winner'], team, 'W', 'L')}"
            f"/{known(g['first'], m['seat'], 'play', 'draw')}"
            f"/mull{g['mulligans']}/t{g['turns']}"
            for n, g in sorted(m["games"].items()))
        main = sum(m["deck"]["main"].values()) if m["deck"] else 0
        print(f"  {m['event'] or '?'} {'Bo3' if m['bo3'] else 'Bo1'} {res:4} [{games}] "
              f"deck {m['deck_name'] or '(unnamed)'} {main} cards, "
              f"opp showed {len(m['opp_cards'])}")
    if done:
        print(f"  record: {wins} won of {len(done)} completed")

    def same(a, b):
        return None if a is None or b is None else a == b

    print("\nDECKS PLAYED")
    by_list: dict[tuple, list] = defaultdict(list)
    for m in pr.matches.values():
        if m["deck"]:
            by_list[tuple(sorted(m["deck"]["main"].items()))].append(m)
    for key, ms in by_list.items():
        main = Counter(dict(key))
        name = next((m["deck_name"] for m in ms if m["deck_name"]), None)
        print(f"  {name or '(unnamed)'}: {len(ms)} matches, {sum(main.values())} main, "
              f"{sum(1 for g in main if g not in resolved)} ids unread -> {d48(main)}")

    print("\nWHAT OPPONENTS SHOWED (cards seen in N matches; a floor, not a count)")
    seen = Counter(g for m in pr.matches.values() for g in m["opp_cards"])
    for gid, n in seen.most_common(25):
        print(f"  {n:3}  {nm(gid)}")

    print("\nCARD IDS")
    print(f"  {len(ids)} distinct: {dict(via)}"
          f"  (Scryfall dump: {len(sf)} ids; Arena card DBs: {len(cards_dbs)}, {len(ar)} ids)")
    if unresolved:
        played = {g for m in pr.matches.values() for gm in m["games"].values()
                  if gm["deck"] for g in gm["deck"]["main"] | gm["deck"]["side"]}
        theirs = {g for m in pr.matches.values() for g in m["opp_cards"]}
        for label, part in (("in your decks", played), ("opponents'", theirs - played),
                            ("only in saved decks", set(unresolved) - played - theirs)):
            hit = [g for g in unresolved if g in part]
            if hit:
                print(f"  unread {label}: " + ", ".join(
                    f"#{g}" + (f" {unresolved[g]!r}" if unresolved[g] else "") for g in hit[:15]))

    print("\nYOUR ARENA LIBRARY")
    print(f"  deck summaries at startup: {sum(pr.summary_formats.values()) or 'none'}"
          + (f" -- {dict(pr.summary_formats.most_common(10))}" if pr.summary_formats else ""))
    print(f"  full card lists in these logs: {len(pr.deck_lists)} "
          f"({len(pr.upserts)} saved in the deck builder; StartHook full decks: "
          f"{pr.starthook_decks or 0})")
    for did in sorted(pr.deck_lists, key=lambda d: pr.decks_named.get(d, d)):
        lst = pr.deck_lists[did]
        if sum(lst.values()) >= 40:
            print(f"    {pr.decks_named.get(did, '(unnamed)')}: {sum(lst.values())} main -> {d48(lst)}")

    print("\nOTHER")
    print(f"  wildcards/inventory: {pr.inventory or 'not in these logs'}")
    print(f"  rank: {pr.rank or 'not in these logs'}")

    if a.json:
        a.json.write_text(json.dumps({
            "files": pr.files, "accounts": len(pr.accounts),
            "matches": [{"event": m["event"], "bo3": m["bo3"], "completed": m["completed"],
                         "won": same(m["result"], m["teams"].get(m["seat"])),
                         "deck_name": m["deck_name"],
                         "deck": {nm(g): q for g, q in (m["deck"] or {"main": {}})["main"].items()},
                         "games": [{"n": n, "won": same(g["winner"], m["teams"].get(m["seat"])),
                                    "on_play": same(g["first"], m["seat"]),
                                    "mulligans": g["mulligans"], "turns": g["turns"]}
                                   for n, g in sorted(m["games"].items())],
                         "opp_showed": sorted(nm(g) for g in m["opp_cards"])}
                        for m in pr.matches.values()],
            "ids": dict(via), "unread": {str(g): n for g, n in unresolved.items()},
            "inventory": pr.inventory, "rank": pr.rank,
            "starthook_decks": pr.starthook_decks}, indent=1))
        print(f"\nwrote {a.json}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

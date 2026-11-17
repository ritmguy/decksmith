"""One Arena game, turn by turn, from the log `arenalog` is already reading (plans/game-memory.md B1).

`arenalog` keeps five facts per game. This keeps the game itself, so that a
review can say what happened and a note can COUNT it instead of taking the
model's word (the engine measures, the model explains). The log is never kept
(D50); what is kept is derived, in three tables of the member's own file:
`arena_game` (one row a game), `arena_turn` (one a turn), `arena_event` (one per
thing that happened). Card ids stay RAW, Arena's grpId, for the reason
`arena_match` gives: the corpus names more of them after a refresh, and a
stored name could not heal.

Measured first, by `scripts/arena_replay_probe.py` on Chris's first Detailed
Logs session (2026-11-15/16: 5 Historic Bo1 games): all 30 of its checks held,
every one of his 27 turns holding all 60 cards. The record carries the same
checks (`checks`, `complete`), so a game that could not be followed is marked
rather than silently half-told, and a note can count complete games only.

Traps, each paid for on that session:
- **The local seat is the one a message is addressed to ALONE.** 178 of 2,311
  game messages went to both seats (timers, prompts, the die roll), and
  "the first seat listed" read seat 1 while Chris sat in seat 2: his own
  discards to Liliana came out as the opponent's hand.
- **"Not cast" needs three corrections, or it is noise.** (1) The LAST offer of
  your main phases counts, not any offer: Liliana spent the mana Fatal Push was
  "payable" with earlier. (2) And within the lands still untapped as the turn
  ended: after a cast Arena auto-passes without asking again, so the last
  offer can predate the spending (Inquisition "payable" after Hopeless
  Nightmare took the only land). (3) Not on a turn the game ended inside. With
  all three, an `unused` event is a card you could still have cast as you
  passed. Whether holding it was a CHOICE (instant, flash) is the card's speed,
  which the reader joins from the corpus: the log names no flash.
- **An offer's `manaCost` is the card's mana value**: 191 of 191 Cast offers
  agreed with the corpus, so `mana` needs no lookup here. `autoTapSolution` on
  an offer means "payable now": 181 of 191 agree with a plain count of untapped
  lands, the rest plausibly mana from something else.
- **A discard choice is a `SelectNResp`** whose ids are instance ids: from the
  opponent's hand it is `took` (Thoughtseize, Inquisition: 5 that session);
  from your own it shows as your `discard` (Liliana's +1: 4).
- **4 of 5 games ended in a concession**, so `ended` and `conceded` are kept:
  life at the end does not say who was ahead (D10 counts them anyway).

Everything here is pure: messages in, plain data out. `store` writes it.
"""
from __future__ import annotations

import json
from collections import Counter

# The record's own format. A record cannot be rebuilt (the log is gone), so a
# reader needs to know which rules wrote it.
RECORD = 1

_NO_CARD = {0, 3, None}
_CARDISH = {"GameObjectType_Card", "GameObjectType_SplitCard"}
# Not "where a card of yours is": Limbo holds the OLD ids of cards that moved
# (`ObjectIdChanged`: 86 times in the 10/16 log); Revealed holds RevealedCard
# copies of cards still in a hand.
_NOT_A_PLACE = {"ZoneType_Limbo", "ZoneType_Revealed", "ZoneType_Pending",
                "ZoneType_Suppressed", "ZoneType_Sideboard"}
_MAIN = {"Phase_Main1", "Phase_Main2"}
# Zone transfers and their event kind. MEASURED: the 17 categories in all four
# real logs (8 games, 10/16 and 11/15), most common first: Draw 80, CastSpell
# 76, Resolve 75, PlayLand 54, Discard 19, Sacrifice 17, Put 12, SBA_Damage 9,
# Mill 8, Exile 7, Destroy 6, then one each of nil, Seek, SBA_ZeroToughness,
# SBA_ZeroLoyalty, SBA_UnattachedAura, Return. `Countered` was not seen but
# is in every public tracker. `Resolve` (stack to wherever) is left out: it
# doubles every cast. A category not listed is kept as `moved`, never dropped.
_KIND = {"Draw": "draw", "PlayLand": "land", "CastSpell": "cast", "Discard": "discard",
         "Destroy": "destroy", "Exile": "exile", "Sacrifice": "sacrifice", "Mill": "mill",
         "SBA_Damage": "died", "SBA_ZeroToughness": "died", "SBA_ZeroLoyalty": "died",
         "SBA_UnattachedAura": "died", "SBA_Deathtouch": "died", "Countered": "countered",
         "Put": "put", "Return": "return", "Seek": "seek"}
_SKIP = {"Resolve", "nil", None}
EVENT_KINDS = tuple(sorted(set(_KIND.values()) | {"moved", "unused", "seen", "took"}))


def _short(enum: str | None, prefix: str) -> str | None:
    return None if enum is None else enum.replace(prefix, "").lower()


def _details(a: dict) -> dict:
    out = {}
    for x in a.get("details") or []:
        for k in ("valueInt32", "valueString", "valueUint32", "valueInt64"):
            v = x.get(k)
            if v:
                out[x.get("key")] = v[0] if len(v) == 1 else v
                break
    return out


def _mana(cost) -> int | None:
    if not isinstance(cost, list):
        return None
    return sum(int(x.get("count") or 0) for x in cost if isinstance(x, dict))


class Recorder:
    """One game. Fed in log order: `state` for every game-state message,
    `offer` for every `ActionsAvailableReq`, `mulligan` for every
    `MulliganReq`, `sent` for what the client answered. `finish` is the
    record."""

    def __init__(self, seat: int | None):
        self.me = seat
        self.objs: dict[int, dict] = {}
        self.zones: dict[int, dict] = {}
        self.life: dict[int, int] = {}
        self.turn = 0
        self.active = self.phase = self.first = None
        self.T: dict[int, dict] = {}
        self.events: list[dict] = []
        self.choices: list[tuple] = []
        self.opening: list[int] | None = None
        self.keeps: list[str] = []
        self.seen: set[int] = set()
        self.conceded = False
        self.reason = None
        self.over = False
        self.summarized = 0

    # ------------------------------------------------------------- helpers
    def _rec(self, n: int) -> dict:
        r = self.T.get(n)
        if r is None:
            r = self.T[n] = {"active": None, "life": {}, "hand": None, "lands": None,
                             "left": None, "census": None, "spent": Counter(),
                             "offered": {}, "mana": {}, "drew": 0}
        return r

    def _ids(self, ztype: str, owner=None) -> list[int]:
        out = []
        for z in self.zones.values():
            if z.get("type") == ztype and (owner is None or z.get("ownerSeatId") == owner):
                out += z.get("objectInstanceIds") or []
        return out

    def _gid(self, i):
        o = self.objs.get(i) or {}
        g = o.get("overlayGrpId") or o.get("grpId")
        return None if g in _NO_CARD else g

    def _who(self, seat) -> str | None:
        return None if seat is None or self.me is None else "you" if seat == self.me else "them"

    def _lands(self) -> list[dict]:
        out = []
        for i in self._ids("ZoneType_Battlefield"):
            o = self.objs.get(i)
            if o and o.get("controllerSeatId") == self.me and "CardType_Land" in (o.get("cardTypes") or []):
                out.append(o)
        return out

    def _census(self) -> dict:
        """Where your cards are: what `deck accounted for` sums to the deck."""
        c = Counter()
        for z in self.zones.values():
            zt, ids = z.get("type"), z.get("objectInstanceIds") or []
            if zt in _NOT_A_PLACE:
                continue
            if z.get("ownerSeatId") is not None:
                if z["ownerSeatId"] == self.me:
                    c[zt] += len(ids)
                continue
            for i in ids:
                o = self.objs.get(i)
                if o is None:
                    c["unknown"] += 1
                elif o.get("ownerSeatId") == self.me and o.get("type") in _CARDISH:
                    c[zt] += 1
        return dict(c)

    def _event(self, who, kind, grp=None, **kw):
        self.events.append({"turn": self.turn, "who": who, "kind": kind, "grp_id": grp,
                            "phase": _short(self.phase, "Phase_"), **kw})

    # ------------------------------------------------- what the game sent
    def state(self, gsm: dict):
        if gsm.get("type") == "GameStateType_Full":
            self.zones, self.objs = {}, {}
        for z in gsm.get("zones") or []:
            if isinstance(z, dict) and "zoneId" in z:
                self.zones[z["zoneId"]] = z
        for o in gsm.get("gameObjects") or []:
            if isinstance(o, dict) and "instanceId" in o:
                self.objs[o["instanceId"]] = o
        for i in gsm.get("diffDeletedInstanceIds") or []:
            self.objs.pop(i, None)
        for p in gsm.get("players") or []:
            if isinstance(p, dict) and "lifeTotal" in p:
                self.life[p.get("systemSeatNumber")] = p["lifeTotal"]
        ti = gsm.get("turnInfo") or {}
        if ti.get("turnNumber"):
            self.turn = ti["turnNumber"]
        if ti.get("activePlayer"):
            self.active = ti["activePlayer"]
        if "phase" in ti:
            self.phase = ti["phase"]
        if self.turn == 1 and self.first is None and self.active:
            self.first = self.active
        gi = gsm.get("gameInfo") or {}
        if gi.get("stage") == "GameStage_GameOver":
            for r in gi.get("results") or []:
                if r.get("scope") == "MatchScope_Game":
                    self.reason, self.over = r.get("reason"), True
        rec = self._rec(self.turn) if self.turn else None
        for a in gsm.get("annotations") or []:
            if isinstance(a, dict):
                self._annotation(a, rec)
        if rec is None:
            return
        rec["active"] = self.active
        rec["life"] = dict(self.life)
        if self.active == self.me:
            rec["left"] = sum(1 for o in self._lands() if not o.get("isTapped"))
            if self.phase == "Phase_Main1" and rec["hand"] is None:
                rec["hand"] = [self._gid(i) for i in self._ids("ZoneType_Hand", self.me)]
                rec["lands"] = len(self._lands())
                rec["census"] = self._census()
        # Their hand, when something of yours shows it: the first sight of each
        # card (an instance id is stable while it stays in the hand).
        for i in self._ids("ZoneType_Hand"):
            o = self.objs.get(i)
            if (o and i not in self.seen and o.get("ownerSeatId") not in (None, self.me)
                    and self._gid(i) is not None):
                self.seen.add(i)
                self._event("them", "seen", self._gid(i))

    def _annotation(self, a: dict, rec):
        types = a.get("type") or []
        d = _details(a)
        if "AnnotationType_ZoneTransfer" in types and rec is not None:
            cat = d.get("category")
            kind = None if cat in _SKIP else _KIND.get(cat, "moved")
            dest = self.zones.get(d.get("zone_dest")) or {}
            for i in a.get("affectedIds") or []:
                o = self.objs.get(i) or {}
                seat = o.get("ownerSeatId") or o.get("controllerSeatId") or dest.get("ownerSeatId")
                if kind == "draw":
                    rec["drew"] += seat == self.me
                if kind:
                    self._event(self._who(seat), kind, self._gid(i),
                                zone=_short(dest.get("type"), "ZoneType_"))
        if "AnnotationType_ManaPaid" in types and rec is not None:
            src = self.objs.get(a.get("affectorId")) or {}
            rec["spent"][src.get("controllerSeatId")] += 1

    def offer(self, req: dict):
        """The plays the game offered you at one priority stop."""
        if not self.turn:
            return
        rec = self._rec(self.turn)
        hand = set(self._ids("ZoneType_Hand", self.me))
        now: dict[int, bool] = {}
        for act in req.get("actions") or []:
            if not isinstance(act, dict) or act.get("actionType") != "ActionType_Cast":
                continue
            if act.get("instanceId") not in hand:
                continue
            g = act.get("grpId")
            now[g] = now.get(g, False) or bool(act.get("autoTapSolution"))
            mana = _mana(act.get("manaCost"))
            if mana is not None:
                rec["mana"][g] = mana
        if self.active == self.me and self.phase in _MAIN:
            rec["offered"] = now

    def mulligan(self):
        """The hand being decided on; the last one asked about is the one kept."""
        self.opening = [self._gid(i) for i in self._ids("ZoneType_Hand", self.me)]

    def sent(self, p: dict):
        t = p.get("type")
        if t == "ClientMessageType_PerformActionResp":
            for act in (p.get("performActionResp") or {}).get("actions") or []:
                if isinstance(act, dict):
                    self.choices.append((self.turn, act.get("actionType"), act.get("grpId")))
        elif t == "ClientMessageType_MulliganResp":
            self.keeps.append(_short((p.get("mulliganResp") or {}).get("decision"),
                                     "MulliganOption_"))
        elif t == "ClientMessageType_ConcedeReq":
            self.conceded = True
        elif t == "ClientMessageType_SelectNResp":
            for i in (p.get("selectNResp") or {}).get("ids") or []:
                o = self.objs.get(i) or {}
                z = self.zones.get(o.get("zoneId")) or {}
                if z.get("type") == "ZoneType_Hand" and z.get("ownerSeatId") not in (None, self.me):
                    self._event("you", "took", self._gid(i))

    # ------------------------------------------------------------ the record
    def finish(self, deck_size: int | None) -> dict | None:
        """The record, or None for a game there is nothing to rebuild from: no
        turns (a log without Detailed Logs holds the match and nothing of its
        play), or no zones ever sent. A game whose zones never came is in the
        same position, not a half-told one: "incomplete" is kept for a real
        gap inside a game that WAS followed, so its warning stays worth
        reading."""
        if not self.T or not self.zones:
            return None
        last = max(self.T)
        turns, unused = [], []
        for n in sorted(self.T):
            r = self.T[n]
            mine = r["active"] == self.me
            them = next((s for s in r["life"] if s != self.me), None)
            turns.append({"turn": n, "whose": self._who(r["active"]),
                          "life_you": r["life"].get(self.me), "life_them": r["life"].get(them),
                          "lands": r["lands"] if mine else None,
                          "lands_left": r["left"] if mine else None,
                          "spent_you": r["spent"].get(self.me, 0),
                          "spent_them": sum(v for s, v in r["spent"].items()
                                            if s is not None and s != self.me),
                          "hand": r["hand"] if mine else None})
            if not mine or (n == last and self.over):
                continue
            cast = {e["grp_id"] for e in self.events
                    if e["turn"] == n and e["who"] == "you" and e["kind"] == "cast"}
            left = r["left"] or 0
            for g, payable in sorted(r["offered"].items()):
                mana = r["mana"].get(g)
                if payable and g not in cast and (mana is None or mana <= left):
                    unused.append({"turn": n, "who": "you", "kind": "unused", "grp_id": g,
                                   "phase": "main", "mana": mana})
        # Each turn's own events in the order they happened, then its unused.
        events = sorted(self.events + unused,
                        key=lambda e: (e["turn"], e["kind"] == "unused"))
        for k, e in enumerate(events, 1):
            e["seq"] = k
        checks = self._checks(deck_size)
        them = next((s for s in self.life if s != self.me), None)
        concede = self.reason == "ResultReason_Concede"
        return {"record": RECORD,
                "complete": all(ok for ok, _ in checks.values()),
                "checks": checks,
                "on_play": None if self.first is None else self.first == self.me,
                "turns": last,
                "ended": _short(self.reason, "ResultReason_"),
                "conceded": ("you" if self.conceded else "them") if concede else None,
                "life_you": self.life.get(self.me), "life_them": self.life.get(them),
                "opening": self.opening, "keeps": self.keeps,
                "turn_rows": turns, "events": events}

    def _checks(self, size: int | None) -> dict:
        out = {}
        snaps = [(n, r["census"]) for n, r in sorted(self.T.items()) if r["census"] is not None]
        bad = [n for n, c in snaps if sum(v for k, v in c.items() if k != "unknown") != size]
        out["deck accounted for"] = (bool(snaps) and size is not None and not bad,
                                     f"{len(snaps) - len(bad)} of {len(snaps)} of your turns "
                                     f"hold all {size}" + (f"; not turn {bad[0]}" if bad else ""))
        hands = [g for r in self.T.values() if r["hand"] is not None for g in r["hand"]]
        blind = sum(1 for g in hands if g is None)
        out["hand has identities"] = (blind == 0, f"{len(hands) - blind} of {len(hands)}")
        mine = [n for n, r in self.T.items() if r["active"] == self.me]
        natural = len(mine) - (1 if self.first == self.me else 0)
        drew = sum(r["drew"] for r in self.T.values())
        last_mine = self.T[max(self.T)]["active"] == self.me
        out["draws add up"] = (drew >= natural - (1 if last_mine else 0),
                               f"{drew} drawn, {natural} natural")
        want = Counter((n, "cast" if t == "ActionType_Cast" else "land", g)
                       for n, t, g in self.choices if t in ("ActionType_Cast", "ActionType_Play"))
        have = Counter((e["turn"], e["kind"], e["grp_id"]) for e in self.events
                       if e["who"] == "you" and e["kind"] in ("cast", "land"))
        missing = sum((want - have).values())
        out["what you chose happened"] = (missing == 0,
                                          f"{sum(want.values())} sent, {missing} without a move")
        turns = sorted(self.T)
        out["turns run 1..N"] = (turns == list(range(1, len(turns) + 1)), f"{len(turns)} turns")
        out["end is known"] = (self.over, _short(self.reason, "ResultReason_") or "no end seen")
        out["no summarized states"] = (self.summarized == 0, f"{self.summarized} stand-ins")
        return out


# ===================================================================== store

def stored(conn) -> set[str]:
    """Matches that already have a record."""
    return {r[0] for r in conn.execute("SELECT DISTINCT match_id FROM arena_game")}


def store(conn, match_id: str, games: list[dict]) -> int:
    """Write the records of one match's games; returns how many were written.
    A match that already has one is left alone: the log a record came from is
    gone, so a record is never replaced by a later reading of a repeat."""
    if conn.execute("SELECT 1 FROM arena_game WHERE match_id=? LIMIT 1", (match_id,)).fetchone():
        return 0
    n = 0
    for g in games:
        r = g.get("record")
        if not r:
            continue
        conn.execute(
            """INSERT INTO arena_game (match_id, game, record, on_play, won, turns, mulligans,
                   ended, conceded, life_you, life_them, opening, keeps, complete, checks)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (match_id, g["n"], r["record"], None if r["on_play"] is None else int(r["on_play"]),
             None if g.get("won") is None else int(g["won"]), r["turns"], g.get("mulligans") or 0,
             r["ended"], r["conceded"], r["life_you"], r["life_them"],
             None if r["opening"] is None else json.dumps(r["opening"]), json.dumps(r["keeps"]),
             int(r["complete"]), json.dumps({k: list(v) for k, v in r["checks"].items()})))
        conn.executemany(
            """INSERT INTO arena_turn (match_id, game, turn, whose, life_you, life_them, lands,
                   lands_left, spent_you, spent_them, hand) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            [(match_id, g["n"], t["turn"], t["whose"] or "?", t["life_you"], t["life_them"],
              t["lands"], t["lands_left"], t["spent_you"], t["spent_them"],
              None if t["hand"] is None else json.dumps(t["hand"])) for t in r["turn_rows"]])
        conn.executemany(
            """INSERT INTO arena_event (match_id, game, seq, turn, who, kind, grp_id, mana, phase,
                   zone) VALUES (?,?,?,?,?,?,?,?,?,?)""",
            [(match_id, g["n"], e["seq"], e["turn"], e["who"] or "?", e["kind"], e["grp_id"],
              e.get("mana"), e.get("phase"), e.get("zone")) for e in r["events"]])
        n += 1
    return n


# ====================================================================== read
#
# The Match log's two reads (plans/game-memory.md B2). Names come at READ time,
# through the same resolver every other Arena read uses, so a card the corpus
# learns later is named the next time the page loads.

def _cards(conn, grp_ids, resolve=None) -> dict[int, dict]:
    """grp_id -> {name, oracle_id, fast}. `fast` is instant or flash: True,
    False, or None when the corpus does not know the card. It is what splits
    an `unused` card into HELD (a choice: Bowmasters through game 2 on 11/15)
    and STUCK (sorcery speed, and you had the mana)."""
    from .arenalog import _resolver
    ids = sorted({int(g) for g in grp_ids if g is not None})
    if not ids:
        return {}
    oid = {int(k): v for k, v in (_resolver(conn, resolve)(ids) or {}).items() if v}
    rows: dict[str, tuple] = {}
    want = sorted(set(oid.values()))
    for i in range(0, len(want), 500):
        part = want[i:i + 500]
        for o, name, type_line, keywords in conn.execute(
                f"SELECT oracle_id, name, type_line, keywords FROM card WHERE oracle_id IN "
                f"({','.join('?' * len(part))})", part):
            rows[o] = (name, type_line or "", keywords or "")
    alt: dict[int, str] = {}
    missing = [g for g in ids if oid.get(g) not in rows]
    if missing:
        try:
            from .arenacards import names_for
            alt = names_for(conn, missing)
        except Exception:       # no arena_card table yet: those stay numbered
            pass
    out = {}
    for g in ids:
        r = rows.get(oid.get(g))
        if r:
            out[g] = {"name": r[0], "oracle_id": oid[g],
                      "fast": "Instant" in r[1] or '"Flash"' in r[2]}
        else:
            out[g] = {"name": alt.get(g) or f"#{g}", "oracle_id": None, "fast": None}
    return out


def _heads(conn, where: str = "", args: tuple = ()) -> list[dict]:
    from .arenalog import UNPLACED
    rec = {(r[0], r[1]): r for r in conn.execute(
        "SELECT match_id, game, complete, ended, conceded FROM arena_game")}
    out = []
    for r in conn.execute(
            f"""SELECT m.match_id, m.played_at, m.format, m.bo, m.games, m.deck_name,
                       m.deck_id, d.name, f.name
                FROM arena_match m
                LEFT JOIN deck d ON d.id = m.deck_id
                LEFT JOIN field_deck f ON f.id = m.field_ref
                {where} ORDER BY m.played_at DESC, m.match_id""", args):
        for g in json.loads(r[4] or "[]"):
            k = rec.get((r[0], g.get("n")))
            out.append({"match_id": r[0], "n": g.get("n"), "played_at": r[1], "format": r[2],
                        "bo": r[3], "deck_name": r[5],
                        "deck": {"deck_id": r[6], "name": r[7]} if r[6] and r[7] else None,
                        "opponent": None if r[8] in (None, UNPLACED) else r[8],
                        "won": g.get("won"), "on_play": g.get("on_play"),
                        "turns": g.get("turns"), "mulligans": g.get("mulligans") or 0,
                        "recorded": k is not None,
                        "complete": None if k is None else bool(k[2]),
                        "ended": k[3] if k else None, "conceded": k[4] if k else None})
    return out


def games(conn, *, deck_id: int | None = None) -> dict:
    """ArenaGames: every game of every match, newest match first. A game with
    no record (uploaded before records, or played with Detailed Logs off) is
    listed all the same: its result is real, it just cannot be opened."""
    rows = _heads(conn, "WHERE m.deck_id = ?", (deck_id,)) if deck_id else _heads(conn)
    deck = None
    if deck_id:
        d = conn.execute("SELECT id, name FROM deck WHERE id=?", (deck_id,)).fetchone()
        deck = {"deck_id": d[0], "name": d[1]} if d else None
    return {"games": rows, "deck": deck,
            "recorded": sum(1 for g in rows if g["recorded"])}


def game(conn, match_id: str, n: int, *, resolve=None) -> dict | None:
    """ArenaGame: one game turn by turn, named. None when it has no record."""
    heads = [h for h in _heads(conn, "WHERE m.match_id = ?", (match_id,)) if h["n"] == n]
    g = conn.execute("SELECT * FROM arena_game WHERE match_id=? AND game=?",
                     (match_id, n)).fetchone()
    if g is None or not heads:
        return None
    head = heads[0]
    turns = conn.execute("SELECT * FROM arena_turn WHERE match_id=? AND game=? ORDER BY turn",
                         (match_id, n)).fetchall()
    events = conn.execute("SELECT * FROM arena_event WHERE match_id=? AND game=? ORDER BY seq",
                          (match_id, n)).fetchall()
    opening = json.loads(g["opening"]) if g["opening"] else None
    hands = {t["turn"]: json.loads(t["hand"]) for t in turns if t["hand"]}
    ids = set(opening or []) | {x for h in hands.values() for x in h} | {
        e["grp_id"] for e in events if e["grp_id"] is not None}
    named = _cards(conn, ids, resolve)

    def card(x):
        if x is None:
            return None
        c = named.get(int(x)) or {"name": f"#{x}", "oracle_id": None}
        return {"name": c["name"], "oracle_id": c["oracle_id"]}

    def hand(xs):
        return sorted((card(x) for x in xs if x is not None), key=lambda c: c["name"])

    by_turn: dict[int, list] = {}
    for e in events:
        kind = e["kind"]
        if kind == "unused":
            fast = (named.get(e["grp_id"]) or {}).get("fast")
            kind = "unused" if fast is None else "held" if fast else "stuck"
        by_turn.setdefault(e["turn"], []).append(
            {"who": e["who"], "kind": kind, "card": card(e["grp_id"]), "zone": e["zone"],
             "mana": e["mana"]})
    checks = json.loads(g["checks"])
    return {**head, "record": g["record"],
            "gaps": [k for k, v in checks.items() if not v[0]],
            "life_you": g["life_you"], "life_them": g["life_them"],
            "opening": None if opening is None else hand(opening),
            "keeps": json.loads(g["keeps"] or "[]"),
            "turn_rows": [{"turn": t["turn"], "whose": t["whose"],
                           "life_you": t["life_you"], "life_them": t["life_them"],
                           "lands": t["lands"], "lands_left": t["lands_left"],
                           "spent_you": t["spent_you"], "spent_them": t["spent_them"],
                           "hand": hand(hands[t["turn"]]) if t["turn"] in hands else None,
                           "events": by_turn.get(t["turn"], [])} for t in turns]}

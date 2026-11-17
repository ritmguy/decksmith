#!/usr/bin/env python3
"""Can one Arena game be rebuilt turn by turn from `Player.log`? (the game-record probe)

    .venv/bin/python scripts/arena_replay_probe.py data/raw/arena/2026-11-15/ \
        [data/raw/arena/Raw_CardDatabase_*.mtga] [--json out.json] [--quiet]

Why. The engine keeps five facts per game (won, play or draw, mulligans, turns,
the opponent's cards: `arenalog._out`) and throws the log away (D50). A game
review, and notes the engine can COUNT rather than take on the model's word,
need the game itself: what you drew, held, cast and were offered, and when.
This answers, from real files and before any app code, whether that record is
complete. Every check below either holds on a real log or names the gap.

On 2026-11-15 the 10/16 log held 112 zone transfers, 50 mana payments and 37
`ActionsAvailableReq` (the legal plays offered, ~8 each) that nothing read; the
11/15 session added both sides of every decision: 68 offers and 67
`PerformActionResp` (what was chosen) in Player-prev.log alone.

The checks, per game:
- **Your deck is all accounted for** at the start of each of your turns:
  library + hand + graveyard + exile + your cards on the battlefield and the
  stack = the deck you queued with. Old instance ids parked in Limbo after a
  zone move are not counted (`ObjectIdChanged` re-ids a card on every move:
  86 times in the 10/16 log).
- **Your hand has identities**: your hand is private TO you, so every card in
  it should carry a grpId. Naming it is a separate question (the corpus, then
  Arena's own card database).
- **Draws add up**: one per turn of yours, less the first on the play.
- **What you chose happened**: each Cast / Play you sent has its CastSpell /
  PlayLand zone transfer in the same turn.
- **Turns run 1..N with no gap, and the end is known**, with the reason: 3 of
  the 4 losses on 11/15 were concessions, so the life totals at the end do not
  say who was ahead.
- **What "offered" means**: whether a Cast offer with `autoTapSolution` is one
  you could pay for right then, tested against your untapped lands.

**Measured 2026-11-16** on Chris's first Detailed Logs session (11/15-16:
5 Historic Bo1 games, 1 won, the same 60 in all five):
- all 30 checks hold: every one of his 27 turns holds all 60 cards, and
  every draw, cast and land drop is there;
- `autoTapSolution` means "payable now": 181 of 191 Cast offers agree with a
  plain count of untapped lands, and the 10 that don't are probably mana from
  something other than lands;
- no sorcery-speed card was left uncast with the lands to cast it. What is
  left is instants and flash held with mana up (Bowmasters, turns 4-12 of
  game 2, never cast): choices to review, not errors to count;
- 4 of 5 games ended by concession, the one win on turn 1 by the opponent's;
- the opponent's hand is named in 3 of 5 games (5, 12 and 7 cards), shown by
  his discard spells, and the card he took is a `SelectNResp`.

READ-ONLY, and like arena_probe.py it never prints who anyone is: seats are
"you" and "them", and nothing from the log is printed but enum values, counts
and card names. An object's `name` field is a localisation id and is not read.
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
import arena_probe as ap  # noqa: E402
from decksmith import db  # noqa: E402

_JSON = re.compile(r"[\[{]")
_DEC = json.JSONDecoder()
_NO_CARD = {0, 3, None}
_CARDISH = {"GameObjectType_Card", "GameObjectType_SplitCard"}
# Zones that are not "where a card of yours is": Limbo holds the OLD ids of
# cards that moved; Revealed holds RevealedCard copies of cards still in hand.
_NOT_A_PLACE = {"ZoneType_Limbo", "ZoneType_Revealed", "ZoneType_Pending",
                "ZoneType_Suppressed", "ZoneType_Sideboard"}
_MAIN = {"Phase_Main1", "Phase_Main2"}


# ------------------------------------------------------------------ reading
def _entries(text: str):
    buf: list[str] = []
    for line in text.splitlines():
        if ap._HEADER.match(line):
            yield from _decode(buf)
            buf = [line]
        elif buf:
            buf.append(line)
    yield from _decode(buf)


def _decode(buf: list[str]):
    if not buf:
        return
    t = "\n".join(buf)
    m = _JSON.search(t, ap._HEADER.match(buf[0]).end())
    if not m:
        return
    try:
        obj, _ = _DEC.raw_decode(t, m.start())
    except ValueError:
        return
    if isinstance(obj, dict):
        yield obj


def _messages(obj: dict):
    """('gre', message to you) | ('c2g', what your client sent)."""
    g = obj.get("greToClientEvent")
    if isinstance(g, dict):
        for msg in g.get("greToClientMessages") or []:
            if isinstance(msg, dict):
                yield "gre", msg
        return
    if obj.get("clientToMatchServiceMessageType"):
        p = obj.get("payload")
        if isinstance(p, str):
            try:
                p = json.loads(p)
            except ValueError:
                return
        if isinstance(p, dict):
            yield "c2g", p


def _details(a: dict) -> dict:
    out = {}
    for x in a.get("details") or []:
        for k in ("valueInt32", "valueString", "valueUint32", "valueInt64"):
            v = x.get(k)
            if v:
                out[x.get("key")] = v[0] if len(v) == 1 else v
                break
    return out


# -------------------------------------------------------------------- names
class Names:
    """grpId -> name and mana value: Scryfall's arena_id first, Arena's own
    card database second (tokens included: a game is full of them)."""

    def __init__(self, cards_dbs: list[Path]):
        self.sf = ap.scryfall_arena_ids()
        shared = db.connect_shared()
        self.card = {r[0]: (r[1], r[2], r[3], r[4]) for r in shared.execute(
            "SELECT oracle_id, name, mana_value, type_line, keywords FROM corpus.card")}
        self.ar: dict[int, str] = {}
        for p in sorted(cards_dbs, key=lambda x: x.stat().st_mtime):
            con = sqlite3.connect(f"file:{p}?mode=ro&immutable=1", uri=True)
            try:
                for gid, loc in con.execute(
                        """SELECT c.GrpId, l.Loc FROM Cards c JOIN Localizations_enUS l
                           ON l.LocId = c.TitleId WHERE l.Loc <> '' ORDER BY l.Formatted DESC"""):
                    self.ar[int(gid)] = ap._MARKUP.sub("", loc).strip()
            except sqlite3.Error:
                pass
            finally:
                con.close()

    def name(self, gid) -> str:
        if gid in _NO_CARD:
            return "(hidden)"
        c = self.card.get(self.sf.get(gid))
        return c[0] if c else self.ar.get(gid) or f"#{gid}"

    def named(self, gid) -> bool:
        return gid not in _NO_CARD and (self.sf.get(gid) in self.card or gid in self.ar)

    def mv(self, gid):
        c = self.card.get(self.sf.get(gid))
        return None if c is None or c[1] is None else int(c[1])

    def fast(self, gid):
        """Instant or flash: holding it on your own turn is a choice, not a
        stuck card. Game 2 on 11/15 held Orcish Bowmasters (flash) through five
        turns it was offered and payable; without this it read as stranded.
        None when the corpus does not know the card."""
        c = self.card.get(self.sf.get(gid))
        if c is None:
            return None
        return "Instant" in (c[2] or "") or '"Flash"' in (c[3] or "")


# --------------------------------------------------------------------- game
class Game:
    def __init__(self, key, deck, me):
        self.key, self.deck, self.me = key, deck, me
        self.objs: dict[int, dict] = {}
        self.zones: dict[int, dict] = {}
        self.life: dict[int, int] = {}
        self.team: dict[int, int] = {}
        self.turn = 0
        self.active = self.phase = self.first = None
        self.T: dict[int, dict] = {}
        self.choices: list[tuple] = []
        self.casts: list[tuple] = []       # (turn, seat, category, grpId)
        self.opening = None
        self.keeps: list[str] = []
        self.mulligans = 0
        self.conceded = False
        self.winner = self.reason = None
        self.over = False
        self.summarized = self.reids = self.pregame_draws = 0
        self.offers = Counter()            # (actionType, payable) -> n
        self.afford: dict[str, list[int]] = {"payable": [], "not payable": []}

    # --- helpers
    def _rec(self, n: int) -> dict:
        r = self.T.get(n)
        if r is None:
            r = self.T[n] = {"turn": n, "active": None, "life": {}, "hand": None,
                             "lands": None, "census": None, "drew": [], "drawn": Counter(),
                             "played": {}, "cast": {}, "spent": Counter(), "offered": {},
                             "requests": 0}
        return r

    def _zone_ids(self, ztype: str, owner=None) -> list[int]:
        out = []
        for z in self.zones.values():
            if z.get("type") == ztype and (owner is None or z.get("ownerSeatId") == owner):
                out += z.get("objectInstanceIds") or []
        return out

    def _gid(self, i):
        o = self.objs.get(i) or {}
        return o.get("overlayGrpId") or o.get("grpId")

    def _my_lands(self):
        out = []
        for i in self._zone_ids("ZoneType_Battlefield"):
            o = self.objs.get(i)
            if o and o.get("controllerSeatId") == self.me and "CardType_Land" in (o.get("cardTypes") or []):
                out.append(o)
        return out

    def census(self) -> Counter:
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
                    c[f"unknown in {zt}"] += 1
                elif o.get("ownerSeatId") == self.me and o.get("type") in _CARDISH:
                    c[zt] += 1
        return c

    # --- what the game sent
    def state(self, gsm: dict):
        if gsm.get("type") == "GameStateType_Full":
            self.zones, self.objs = {}, {}
        for z in gsm.get("zones") or []:
            self.zones[z["zoneId"]] = z
        for o in gsm.get("gameObjects") or []:
            self.objs[o["instanceId"]] = o
        for i in gsm.get("diffDeletedInstanceIds") or []:
            self.objs.pop(i, None)
        for p in gsm.get("players") or []:
            s = p.get("systemSeatNumber")
            if "lifeTotal" in p:
                self.life[s] = p["lifeTotal"]
            if "teamId" in p:
                self.team[s] = p["teamId"]
            if s == self.me:
                self.mulligans = max(self.mulligans, p.get("mulliganCount") or 0)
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
                    self.winner, self.reason, self.over = r.get("winningTeamId"), r.get("reason"), True
        rec = self._rec(self.turn) if self.turn else None
        for a in gsm.get("annotations") or []:
            self._annotation(a, rec)
        if rec:
            rec["active"] = self.active
            rec["life"] = dict(self.life)
            if self.active == self.me:
                rec["untapped_end"] = sum(1 for o in self._my_lands() if not o.get("isTapped"))
            if self.active == self.me and self.phase == "Phase_Main1" and rec["hand"] is None:
                rec["hand"] = [self._gid(i) for i in self._zone_ids("ZoneType_Hand", self.me)]
                lands = self._my_lands()
                rec["lands"] = (len(lands), sum(1 for o in lands if not o.get("isTapped")))
                rec["census"] = self.census()

    def _annotation(self, a: dict, rec):
        types = a.get("type") or []
        d = _details(a)
        if "AnnotationType_ObjectIdChanged" in types:
            self.reids += 1
        if "AnnotationType_ZoneTransfer" in types:
            cat = d.get("category")
            dest = self.zones.get(d.get("zone_dest")) or {}
            for i in a.get("affectedIds") or []:
                o = self.objs.get(i) or {}
                gid = o.get("overlayGrpId") or o.get("grpId")
                seat = o.get("controllerSeatId") or o.get("ownerSeatId") or dest.get("ownerSeatId")
                if rec is None:
                    self.pregame_draws += cat == "Draw"
                    continue
                if cat == "Draw":
                    rec["drawn"][seat] += 1
                    if seat == self.me:
                        rec["drew"].append(gid)
                elif cat in ("PlayLand", "CastSpell"):
                    rec["played" if cat == "PlayLand" else "cast"].setdefault(seat, []).append(gid)
                    self.casts.append((self.turn, seat, cat, gid))
        if "AnnotationType_ManaPaid" in types and rec is not None:
            src = self.objs.get(a.get("affectorId")) or {}
            rec["spent"][src.get("controllerSeatId")] += 1

    def offer(self, req: dict):
        if not self.turn:
            return
        rec = self._rec(self.turn)
        rec["requests"] += 1
        hand = set(self._zone_ids("ZoneType_Hand", self.me))
        untapped = sum(1 for o in self._my_lands() if not o.get("isTapped"))
        now: dict[int, bool] = {}
        for act in req.get("actions") or []:
            t = act.get("actionType")
            if t not in ("ActionType_Cast", "ActionType_Play"):
                continue
            payable = bool(act.get("autoTapSolution"))
            self.offers[(t, payable)] += 1
            if t != "ActionType_Cast" or act.get("instanceId") not in hand:
                continue
            gid = act.get("grpId")
            mv = NAMES.mv(gid)
            if mv is not None:
                self.afford["payable" if payable else "not payable"].append(mv - untapped)
            now[gid] = now.get(gid, False) or payable
        # The LAST offer of your main phases is the one that counts: payable
        # then means you could still cast it as you passed the turn. Kept
        # "payable at any point", game 1 turn 6 listed Fatal Push and Go for
        # the Throat after Liliana had spent the mana.
        if self.active == self.me and self.phase in _MAIN:
            rec["offered"] = now

    def sent(self, p: dict):
        t = p.get("type")
        if t == "ClientMessageType_PerformActionResp":
            for act in (p.get("performActionResp") or {}).get("actions") or []:
                self.choices.append((self.turn, act.get("actionType"), act.get("grpId")))
        elif t == "ClientMessageType_MulliganResp":
            self.keeps.append((p.get("mulliganResp") or {}).get("decision"))
        elif t == "ClientMessageType_ConcedeReq":
            self.conceded = True

    # --- the record's checks
    def checks(self) -> list[tuple[str, bool, str]]:
        out = []
        size = len(self.deck) if self.deck else None
        snaps = [(n, r["census"]) for n, r in sorted(self.T.items()) if r["census"] is not None]
        bad = [(n, c) for n, c in snaps
               if sum(v for k, v in c.items() if not k.startswith("unknown")) != size]
        unknown = sum(v for _, c in snaps for k, v in c.items() if k.startswith("unknown"))
        detail = f"{len(snaps) - len(bad)} of {len(snaps)} of your turns hold all {size}"
        if bad:
            n, c = bad[0]
            detail += f"; first miss turn {n}: {dict(c)}"
        if unknown:
            detail += f"; {unknown} objects of unknown owner"
        out.append(("deck accounted for", bool(snaps) and not bad and size is not None, detail))

        hands = [g for _, r in self.T.items() if r["hand"] is not None for g in r["hand"]]
        blind = sum(1 for g in hands if g in _NO_CARD)
        unnamed = sorted({g for g in hands if g not in _NO_CARD and not NAMES.named(g)})
        out.append(("hand has identities", blind == 0,
                    f"{len(hands) - blind} of {len(hands)} hand cards across your turns"
                    + (f"; named by neither source: {unnamed}" if unnamed else "")))

        mine = [n for n, r in self.T.items() if r["active"] == self.me]
        natural = len(mine) - (1 if self.first == self.me else 0)
        drew = sum(len(r["drew"]) for r in self.T.values())
        last_mine = bool(self.T) and self.T[max(self.T)]["active"] == self.me
        out.append(("draws add up", drew >= natural - (1 if last_mine else 0),
                    f"{drew} drawn on {len(mine)} turns of yours; {natural} natural draws expected"
                    + (f"; {self.pregame_draws} before turn 1" if self.pregame_draws else "")))

        want = Counter((n, "CastSpell" if t == "ActionType_Cast" else "PlayLand", g)
                       for n, t, g in self.choices if t in ("ActionType_Cast", "ActionType_Play"))
        have = Counter((n, c, g) for n, s, c, g in self.casts if s == self.me)
        missing = want - have
        out.append(("what you chose happened", not missing,
                    f"{sum(want.values())} casts and land plays sent"
                    + (f"; no transfer for {[(n, c, NAMES.name(g)) for n, c, g in missing]}"
                       if missing else "")))

        turns = sorted(self.T)
        out.append(("turns run 1..N", turns == list(range(1, len(turns) + 1)),
                    f"{len(turns)} turns" + ("" if turns == list(range(1, len(turns) + 1))
                                              else f": {turns}")))
        out.append(("end is known", self.over and self.winner is not None,
                    f"{self.result()}, {str(self.reason).replace('ResultReason_', '')}"
                    + ("; you conceded" if self.conceded else "")))
        if self.summarized:
            out.append(("no summarized states", False, f"{self.summarized} stand-ins"))
        return out

    def result(self) -> str:
        t = self.team.get(self.me)
        return "?" if self.winner is None or t is None else ("won" if self.winner == t else "lost")

    def who(self, seat) -> str:
        return "you" if seat == self.me else "them" if seat is not None else "?"


# ------------------------------------------------------------------ the run
def read(paths: list[Path]) -> list[Game]:
    games: dict[tuple, Game] = {}
    order: list[tuple] = []
    done_before: set[tuple] = set()
    # Oldest first: a game is told in time order, and a game finished in an
    # earlier file is not read again from a later one.
    for path in sorted(paths, key=lambda p: (p.name != "Player-prev.log", p.name)):
        cur: Game | None = None
        deck, seat = None, None
        finished_here: set[tuple] = set()
        for obj in _entries(path.read_text(errors="replace")):
            for kind, m in _messages(obj):
                if kind == "c2g":
                    if cur is not None:
                        cur.sent(m)
                    continue
                # Addressed to you ALONE: 178 of 2,311 messages on 11/15 went
                # to both seats, and "first listed" is seat 1 whoever you are.
                if len(m.get("systemSeatIds") or []) == 1:
                    seat = m["systemSeatIds"][0]
                t = m.get("type")
                if t == "GREMessageType_ConnectResp":
                    dm = (m.get("connectResp") or {}).get("deckMessage") or {}
                    deck = list(dm.get("deckCards") or [])
                    continue
                if t in ("GREMessageType_GameStateMessage", "GREMessageType_QueuedGameStateMessage"):
                    gsm = m.get("gameStateMessage")
                    if not isinstance(gsm, dict):
                        if cur is not None:
                            cur.summarized += 1
                        continue
                    gi = gsm.get("gameInfo") or {}
                    if gi.get("matchID"):
                        key = (gi["matchID"], gi.get("gameNumber") or 1)
                        if key in done_before:
                            cur = None
                        elif key not in games:
                            games[key] = cur = Game(key, deck, seat)
                            order.append(key)
                        else:
                            cur = games[key]
                    if cur is not None:
                        cur.state(gsm)
                        if cur.over:
                            finished_here.add(cur.key)
                elif t == "GREMessageType_ActionsAvailableReq" and cur is not None:
                    cur.offer(m.get("actionsAvailableReq") or {})
                elif t == "GREMessageType_MulliganReq" and cur is not None and cur.opening is None:
                    cur.opening = [cur._gid(i) for i in cur._zone_ids("ZoneType_Hand", cur.me)]
        done_before |= finished_here
    return [games[k] for k in order]


def show(gs: list[Game], quiet: bool) -> list[dict]:
    out = []
    nm = NAMES.name
    for k, g in enumerate(gs, 1):
        play = "play" if g.first == g.me else "draw" if g.first else "?"
        print(f"\nGAME {k}: {g.result()} on the {play}, {len(g.T)} turns, "
              f"mulligans {g.mulligans}, deck {len(g.deck or [])}")
        if g.opening is not None:
            print(f"  opening hand ({', '.join(g.keeps) or 'no answer seen'}): "
                  f"{', '.join(sorted(nm(x) for x in g.opening))}")
        checks = g.checks()
        for name, ok, detail in checks:
            print(f"  {'ok ' if ok else 'GAP'}  {name}: {detail}")
        turns = []
        for n, r in sorted(g.T.items()):
            w = g.who(r["active"])
            life = "-".join(str(r["life"].get(s, "?")) for s in (g.me, *(x for x in r["life"] if x != g.me)))
            mine = r["active"] == g.me
            line = {"turn": n, "whose": w, "life_you_them": life,
                    "drew": [nm(x) for x in r["drew"]] if mine else r["drawn"].get(r["active"], 0),
                    "land": [nm(x) for x in r["played"].get(r["active"], [])],
                    "cast": {g.who(s): [nm(x) for x in v] for s, v in r["cast"].items()},
                    "mana_spent": {g.who(s): v for s, v in r["spent"].items() if s is not None}}
            if mine and r["hand"] is not None:
                cast_now = set(r["cast"].get(g.me, []))
                line["hand_at_main1"] = sorted(nm(x) for x in r["hand"])
                line["lands_untapped_at_main1"] = list(r["lands"])
                # Payable at the last offer AND within the lands still untapped
                # as the turn ended: after a cast Arena auto-passes without
                # asking again, so the last offer can predate the spending
                # (game 2 turn 2: Inquisition "payable" after Hopeless
                # Nightmare took the only land). Lands only, so mana from a
                # rock or a creature can hide a card here, never invent one.
                # A turn the game ended inside did not finish: nothing in it
                # was "not cast".
                left = r.get("untapped_end", 0)
                ended_inside = n == max(g.T) and g.over
                idle = [] if ended_inside else [
                    x for x, pay in r["offered"].items()
                    if pay and x not in cast_now and (NAMES.mv(x) is None or NAMES.mv(x) <= left)]
                line["lands_untapped_at_end"] = left
                line["offered_payable_not_cast"] = sorted(
                    nm(x) for x in idle if NAMES.fast(x) is False)
                line["held_instant_or_flash"] = sorted(nm(x) for x in idle if NAMES.fast(x))
                line["offered_speed_unknown"] = sorted(nm(x) for x in idle if NAMES.fast(x) is None)
                line["offers_asked"] = r["requests"]
            turns.append(line)
            if quiet:
                continue
            print(f"  T{n:<2} {w:4} life {life:7}", end="")
            if mine and r["hand"] is not None:
                lands, untapped = r["lands"]
                print(f" lands {lands} ({untapped} untapped)  spent {r['spent'].get(g.me, 0)}")
                print(f"        hand: {', '.join(line['hand_at_main1']) or '(empty)'}")
                print(f"        drew: {', '.join(line['drew']) or '-'}")
            else:
                print(f" drew {line['drew'] if not mine else len(line['drew'])}"
                      f"  spent {r['spent'].get(r['active'], 0)}")
            for s, v in line["cast"].items():
                print(f"        {s} cast: {', '.join(v)}")
            if line["land"]:
                print(f"        land: {', '.join(line['land'])}")
            if line.get("offered_payable_not_cast"):
                print(f"        sorcery-speed, payable, not cast: {', '.join(line['offered_payable_not_cast'])}")
            if line.get("held_instant_or_flash"):
                print(f"        held (instant or flash): {', '.join(line['held_instant_or_flash'])}")
            if line.get("offered_speed_unknown"):
                print(f"        payable, not cast, speed unknown: {', '.join(line['offered_speed_unknown'])}")
        out.append({"game": k, "result": g.result(), "reason": g.reason, "conceded": g.conceded,
                    "on_play": None if g.first is None else g.first == g.me,
                    "mulligans": g.mulligans, "keeps": g.keeps,
                    "opening": None if g.opening is None else sorted(nm(x) for x in g.opening),
                    "checks": [{"check": c, "ok": ok, "detail": d} for c, ok, d in checks],
                    "turns": turns})
    return out


def offer_meaning(gs: list[Game]):
    offers = sum((g.offers for g in gs), Counter())
    aff = {"payable": [], "not payable": []}
    for g in gs:
        for k, v in g.afford.items():
            aff[k] += v
    print("\nWHAT AN OFFER MEANS (Cast/Play actions in ActionsAvailableReq)")
    for (t, pay), n in sorted(offers.items()):
        print(f"  {t.replace('ActionType_', ''):5} {'with' if pay else 'without'} autoTapSolution: {n}")
    for k, v in aff.items():
        over = sum(1 for x in v if x > 0)
        print(f"  Cast from hand, {k}: {len(v)}; mana value above your untapped lands in {over}"
              + (f" (by up to {max(v)})" if v else ""))
    return {"offers": {f"{t}|{p}": n for (t, p), n in offers.items()},
            "afford": {k: Counter(v) for k, v in aff.items()}}


def main() -> int:
    global NAMES
    a = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    a.add_argument("paths", nargs="+", type=Path)
    a.add_argument("--json", type=Path)
    a.add_argument("--quiet", action="store_true", help="checks only, no turn-by-turn")
    o = a.parse_args()
    logs, cards = [], []
    for p in o.paths:
        found = [p] if p.is_file() else sorted(p.rglob("*"))
        logs += [f for f in found if f.suffix == ".log"]
        cards += [f for f in found if f.name.startswith("Raw_CardDatabase_")]
    NAMES = Names(cards)
    gs = read(logs)
    print(f"{len(gs)} games in {len(logs)} files; card names from Scryfall + {len(cards)} Arena card DBs")
    out = show(gs, o.quiet)
    meaning = offer_meaning(gs)
    if o.json:
        o.json.write_text(json.dumps({"games": out, "offer_meaning": meaning}, indent=1, default=str))
        print(f"\nwrote {o.json}")
    return 0


NAMES: Names


if __name__ == "__main__":
    raise SystemExit(main())

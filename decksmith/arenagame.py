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
#   1: hands, draws, casts, land drops, life, mana, offers, revealed hands (B1).
#   2: + combat and what things did to each other (B1b, D26-D29): attacks,
#      blocks, damage with its source, targets, planeswalker activations, life
#      changed beyond damage, and the CAUSE of every removal. Chris's first live
#      review of a loss "couldn't tell me what killed my creatures and
#      planeswalker"; P2 (`scripts/arena_combat_probe.py`) found all of it in
#      the log, 35 of 35 checks holding on the 7 games on disk.
#   3: + the board (D30, 2026-11-18): every permanent on the battlefield as
#      each turn's first main phase begins, both sides', with its types,
#      power, toughness, loyalty, whether it is tapped and whether it is a
#      token. The first "What to try" a live review wrote ("when their board is
#      light and your hand has discard, spend the mana", 11/17) could not be
#      counted: a query would have had to rebuild the battlefield from cast,
#      died and exile events, exactly where a written query goes wrong.
# A newer reading of a match REPLACES its older record (D28); a record of the
# current format is never replaced.
RECORD = 3

_NO_CARD = {0, 3, None}
_CARDISH = {"GameObjectType_Card", "GameObjectType_SplitCard"}
# Not "where a card of yours is": Limbo holds the OLD ids of cards that moved
# (`ObjectIdChanged`: 86 times in the 10/16 log); Revealed holds RevealedCard
# copies of cards still in a hand.
_NOT_A_PLACE = {"ZoneType_Limbo", "ZoneType_Revealed", "ZoneType_Pending",
                "ZoneType_Suppressed", "ZoneType_Sideboard"}
_MAIN = {"Phase_Main1", "Phase_Main2"}
# What can sit on the battlefield as a permanent: a card (a split card is one)
# or a token. Anything else in that zone is not a permanent to count.
_PERMANENT = {"GameObjectType_Card", "GameObjectType_SplitCard", "GameObjectType_Token"}
# A type line's order, so an artifact creature always reads "Artifact Creature"
# whatever order Arena lists `cardTypes` in. Types only: no supertypes.
_TYPE_ORDER = ("Kindred", "Battle", "Enchantment", "Artifact", "Land", "Creature",
               "Planeswalker")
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
# Format 2 (B1b). `combat_damage` is DamageDealt `type` 1, `damage` anything
# else: P2 read the Bowmasters ping as type 2 and every combat hit as type 1.
_COMBAT = ("attack", "block", "combat_damage", "damage", "target", "activate", "life")
EVENT_KINDS = tuple(sorted(set(_KIND.values()) | {"moved", "unused", "seen", "took"}
                           | set(_COMBAT)))
# A death the state-based rules caused carries no affector (P2 on 11/15:
# SBA_Damage 9, ZeroLoyalty 1, ZeroToughness 1, none with one); its cause is
# what damaged the card that turn. Every other removal names its own (Destroy
# 6, Exile 7, Sacrifice 17, Discard 19, all with an affectorId).
_SBA_DAMAGE = {"SBA_Damage", "SBA_Deathtouch", "SBA_ZeroLoyalty"}
# No cause is stored on a card arriving by its owner's own act.
_NO_CAUSE = {"land", "cast"}
_LOYALTY = 7            # counter_type of loyalty (P2: Liliana, Karn)
_PLAYERS = {1, 2}       # seat ids; every card's instance id is in the hundreds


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


def _value(x):
    """A `{"value": n}` stat. Arena's JSON drops a zero (proto3), so a key
    that is there with no value is 0, and a key that is absent is None."""
    if not isinstance(x, dict):
        return None
    return x.get("value", 0)


def _types(o: dict) -> str:
    ts = [t.replace("CardType_", "") for t in o.get("cardTypes") or []]
    rank = {t: k for k, t in enumerate(_TYPE_ORDER)}
    return " ".join(sorted(set(ts), key=lambda t: (rank.get(t, len(rank)), t)))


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
        # Format 2 (B1b).
        self.known: dict[int, dict] = {}      # every object ever sent, by instance id
        self.renamed: dict[int, int] = {}     # new instance id -> the one before it
        self.attacks: dict[tuple, dict] = {}  # (turn, instance) -> its `attack` event
        self.blocks: dict[tuple, dict] = {}
        self.specs: set = set()               # TargetSpec annotation ids already read
        self.hurt: dict[tuple, dict] = {}     # (turn, instance) -> {source grp: damage}
        self.lifemods: Counter = Counter()    # (turn, seat) -> life changed, all causes
        self.life0: dict[int, int] = {}       # life as the game began
        self.tokens: dict[int, str] = {}      # token grp -> "Elf Warrior"

    # ------------------------------------------------------------- helpers
    def _rec(self, n: int) -> dict:
        r = self.T.get(n)
        if r is None:
            r = self.T[n] = {"active": None, "life": {}, "hand": None, "lands": None,
                             "left": None, "census": None, "spent": Counter(),
                             "offered": {}, "mana": {}, "drew": 0, "board": None}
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

    def _obj(self, i) -> dict:
        """The object, even one deleted since: a card that died to damage is
        often never sent again under its new id (a token just ceases)."""
        return self.objs.get(i) or self.known.get(i) or {}

    def _chain(self, i) -> list:
        """An instance id and every id it had before: Arena re-numbers a card on
        each move (`ObjectIdChanged`, 86 times in the 10/16 log)."""
        out, seen = [], set()
        while i is not None and i not in seen:
            seen.add(i)
            out.append(i)
            i = self.renamed.get(i)
        return out

    def _card_of(self, i):
        """(grp, seat) of what an affector or a target IS. An ability on the
        stack is its card (`objectSourceGrpId`): its own grpId is the ability's
        id (P2: Liliana's +1 is 18643, which no card list knows)."""
        for x in self._chain(i):
            o = self._obj(x)
            if not o:
                continue
            seat = o.get("controllerSeatId") or o.get("ownerSeatId")
            if o.get("type") == "GameObjectType_Ability":
                return o.get("objectSourceGrpId"), seat
            g = o.get("overlayGrpId") or o.get("grpId")
            if g not in _NO_CARD:
                return g, seat
        return None, None

    def _aim(self, t) -> dict:
        """A target or a victim: a player (target_who only) or a card (its grp,
        and whose it is)."""
        if t in _PLAYERS and t not in self.objs and t not in self.known:
            return {"target_grp": None, "target_who": self._who(t)}
        g, seat = self._card_of(t)
        return {"target_grp": g, "target_who": self._who(seat)}

    def _note_object(self, o: dict):
        i = o["instanceId"]
        self.known[i] = o
        if o.get("type") == "GameObjectType_Token":
            g = o.get("grpId")
            if g not in _NO_CARD and g not in self.tokens:
                # Named from its own types: the corpus has no token ids (P2:
                # `arena_card` holds 25,574 rows and not one token), and a
                # token must never enter it or the name index (the token trap
                # in CLAUDE.md). "SubType_Elf", "SubType_Warrior" -> "Elf Warrior".
                words = [s.replace("SubType_", "") for s in o.get("subtypes") or []]
                if not words:
                    words = [s.replace("CardType_", "") for s in o.get("cardTypes") or []]
                if words:
                    self.tokens[g] = " ".join(words)

    def _combat(self, o: dict):
        """Attackers and blockers, from the cards themselves. One event per
        card per turn, filled in when its target arrives in a later message."""
        i = o["instanceId"]
        g, seat = self._card_of(i)
        if o.get("attackState") in ("AttackState_Attacking", "AttackState_Declared"):
            e = self.attacks.get((self.turn, i))
            if e is None:
                self._event(self._who(seat), "attack", g, target_grp=None, target_who=None)
                e = self.attacks[(self.turn, i)] = self.events[-1]
            tgt = (o.get("attackInfo") or {}).get("targetId")
            if tgt is not None:
                e.update(self._aim(tgt))
        if o.get("blockState") == "BlockState_Blocking":
            e = self.blocks.get((self.turn, i))
            if e is None:
                self._event(self._who(seat), "block", g, target_grp=None, target_who=None)
                e = self.blocks[(self.turn, i)] = self.events[-1]
            ids = (o.get("blockInfo") or {}).get("attackerIds") or []
            if ids:
                e.update(self._aim(ids[0]))

    def _lands(self) -> list[dict]:
        out = []
        for i in self._ids("ZoneType_Battlefield"):
            o = self.objs.get(i)
            if o and o.get("controllerSeatId") == self.me and "CardType_Land" in (o.get("cardTypes") or []):
                out.append(o)
        return out

    def _board(self) -> list[dict]:
        """Every permanent on the battlefield, both sides', in the zone's own
        order (roughly the order they arrived). Format 3 (D30)."""
        out = []
        for i in self._ids("ZoneType_Battlefield"):
            o = self.objs.get(i)
            if not o or o.get("type") not in _PERMANENT:
                continue
            out.append({"who": self._who(o.get("controllerSeatId")), "grp_id": self._gid(i),
                        "types": _types(o), "power": _value(o.get("power")),
                        "toughness": _value(o.get("toughness")),
                        "loyalty": _value(o.get("loyalty")),
                        "tapped": bool(o.get("isTapped")),
                        "token": o.get("type") == "GameObjectType_Token"})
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
                self._note_object(o)
        for i in gsm.get("diffDeletedInstanceIds") or []:
            self.objs.pop(i, None)
        for p in gsm.get("players") or []:
            if isinstance(p, dict) and "lifeTotal" in p:
                self.life[p.get("systemSeatNumber")] = p["lifeTotal"]
                self.life0.setdefault(p.get("systemSeatNumber"), p["lifeTotal"])
        # Read ahead in this message: a death is traced through the re-numbering
        # that came with it, and a life change is "beyond damage" only once the
        # damage to that player in the same message is known.
        self._pool: Counter = Counter()
        for a in gsm.get("annotations") or []:
            if not isinstance(a, dict):
                continue
            types = a.get("type") or []
            if "AnnotationType_ObjectIdChanged" in types:
                d = _details(a)
                if d.get("new_id") is not None and d.get("orig_id") is not None:
                    self.renamed[d["new_id"]] = d["orig_id"]
            if "AnnotationType_DamageDealt" in types:
                amount = _details(a).get("damage") or 0
                for t in a.get("affectedIds") or []:
                    if t in _PLAYERS and t not in self.objs:
                        self._pool[(t, a.get("affectorId"))] += amount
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
        if self.turn:
            # Targets live ONLY in persistentAnnotations (P2: 19 of 19 TargetSpec
            # on 11/15), repeated in every message while the spell is on the
            # stack: each is read once, by its annotation id.
            for a in gsm.get("persistentAnnotations") or []:
                if (isinstance(a, dict) and "AnnotationType_TargetSpec" in (a.get("type") or [])
                        and a.get("id") not in self.specs):
                    self.specs.add(a.get("id"))
                    g, seat = self._card_of(a.get("affectorId"))
                    for t in a.get("affectedIds") or []:
                        self._event(self._who(seat), "target", g, **self._aim(t))
            for o in gsm.get("gameObjects") or []:
                if isinstance(o, dict) and "instanceId" in o:
                    self._combat(o)
        if rec is None:
            return
        rec["active"] = self.active
        rec["life"] = dict(self.life)
        # The board once a turn, both players' turns, at the moment `hand` is
        # read on yours: the first main phase, after untap, upkeep and draw.
        if self.phase == "Phase_Main1" and rec["board"] is None:
            rec["board"] = self._board()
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
                g = self._gid(i)
                if g is None and kind not in ("draw", None):
                    # A card dying to damage is often never sent again under its
                    # new id (a token just ceases), which format 1 recorded as
                    # "One of their cards died": name it by the id it had.
                    g, _ = self._card_of(i)
                    o = o or next((self._obj(x) for x in self._chain(i) if self._obj(x)), {})
                seat = o.get("ownerSeatId") or o.get("controllerSeatId") or dest.get("ownerSeatId")
                if kind == "draw":
                    rec["drew"] += seat == self.me
                if kind:
                    self._event(self._who(seat), kind, g,
                                zone=_short(dest.get("type"), "ZoneType_"),
                                cause_grp=None if kind in _NO_CAUSE else self._cause(a, cat, i, g))
        if "AnnotationType_DamageDealt" in types and self.turn:
            g, seat = self._card_of(a.get("affectorId"))
            amount = d.get("damage")
            kind = "combat_damage" if d.get("type") == 1 else "damage"
            for t in a.get("affectedIds") or []:
                aim = self._aim(t)
                self._event(self._who(seat), kind, g, amount=amount, **aim)
                if aim["target_grp"] is not None or t not in _PLAYERS:
                    # Most recent last, so "last on a tie" is the order of the dict.
                    h = self.hurt.setdefault((self.turn, t), {})
                    h[g] = h.pop(g, 0) + (amount or 0)
        if "AnnotationType_ModifiedLife" in types and self.turn:
            change = d.get("life") or 0
            src = a.get("affectorId")
            for t in a.get("affectedIds") or []:
                self.lifemods[(self.turn, t)] += change
                left = change
                if change < 0:
                    # Damage to this player in the same message is already its
                    # own event; only what is left is life lost some other way
                    # (Hopeless Nightmare's 2, a fetch land's 1, Invoke Despair).
                    keys = ([(t, src)] if src is not None else []) + \
                        [k for k in self._pool if k[0] == t]
                    for k in keys:
                        take = min(-left, self._pool.get(k, 0))
                        if take > 0:
                            self._pool[k] -= take
                            left += take
                        if not left:
                            break
                if left:
                    g = self._card_of(src)[0] if src is not None else None
                    self._event(self._who(t), "life", g, amount=left)
        if (("AnnotationType_CounterAdded" in types or "AnnotationType_CounterRemoved" in types)
                and d.get("counter_type") == _LOYALTY and self.turn):
            # An ACTIVATION is a loyalty change an ability made: entering with
            # loyalty is the walker's own, and loyalty lost to damage is the
            # damage's (both are events of their own).
            if self._obj(a.get("affectorId")).get("type") == "GameObjectType_Ability":
                sign = 1 if "AnnotationType_CounterAdded" in types else -1
                for t in a.get("affectedIds") or []:
                    g, seat = self._card_of(t)
                    self._event(self._who(seat), "activate", g,
                                amount=sign * (d.get("transaction_amount") or 0))
        if "AnnotationType_ManaPaid" in types and rec is not None:
            src = self.objs.get(a.get("affectorId")) or {}
            rec["spent"][src.get("controllerSeatId")] += 1

    def _cause(self, a: dict, cat, i, g):
        """What removed a card. A state-based death (lethal damage, deathtouch,
        zero loyalty) names nothing itself: its cause is whatever damaged that
        card this turn, the most damage, the latest on a tie. Zero toughness
        (a -X/-X, a lost pump) stays unnamed: the spell is in the turn's casts.
        Anything else names its own affector, the spell or the ability's card
        (Thoughtseize for a discard, Go for the Throat for a destroy). A card
        that is its own cause (a fetch land sacrificing itself) has none."""
        if cat in _SBA_DAMAGE:
            best = None
            for x in self._chain(i):
                for src, n in (self.hurt.get((self.turn, x)) or {}).items():
                    if best is None or n >= best[1]:
                        best = (src, n)
            return best[0] if best else None
        if a.get("affectorId") is None:
            return None
        c = self._card_of(a["affectorId"])[0]
        return None if c == g else c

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
        turns, unused, board = [], [], []
        for n in sorted(self.T):
            r = self.T[n]
            for k, row in enumerate(r["board"] or [], 1):
                board.append({"turn": n, "n": k, **row})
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
                "tokens": dict(self.tokens),
                "turn_rows": turns, "events": events, "board": board}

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
        # Format 2: every turn's change in life is the sum of the game's own
        # ModifiedLife for it. It is what says the life and damage events are
        # whole: P2 held it on all 7 games on disk (10/16 and 11/15).
        prev, off = dict(self.life0), []
        for n in sorted(self.T):
            for seat, now in self.T[n]["life"].items():
                if seat in prev and now - prev[seat] != self.lifemods.get((n, seat), 0):
                    off.append(n)
                prev[seat] = now
        out["life adds up"] = (not off, f"{len(self.T)} turns" + (f"; not turn {off[0]}" if off else ""))
        # Format 3: the board's own count of your lands at your first main phase
        # is the turn's `lands`. Both are read from the same message, through
        # different code, so this guards the board's who/types mapping.
        seen = [(n, r) for n, r in sorted(self.T.items())
                if r["active"] == self.me and r["board"] is not None and r["lands"] is not None]
        off = [n for n, r in seen
               if sum(1 for b in r["board"] if b["who"] == "you"
                      and "Land" in b["types"].split()) != r["lands"]]
        out["board lands match"] = (not off, f"{len(seen) - len(off)} of {len(seen)} of your turns"
                                    + (f"; not turn {off[0]}" if off else ""))
        out["no summarized states"] = (self.summarized == 0, f"{self.summarized} stand-ins")
        return out


# ===================================================================== store

def stored(conn) -> set[str]:
    """Matches whose record is of the current format. A format-1 match is not
    in it, so an upload of a log that still holds it re-reads it (D28)."""
    return {r[0] for r in conn.execute(
        "SELECT match_id FROM arena_game GROUP BY match_id HAVING MIN(record) >= ?", (RECORD,))}


def store(conn, match_id: str, games: list[dict]) -> int:
    """Write the records of one match's games; returns how many were written.

    A record of the CURRENT format is never replaced: the log it came from is
    gone, and a repeat of the same log says nothing new. An OLDER record is
    replaced by a newer reading of the same match (D28, Chris 2026-11-17: the
    games whose logs are on disk get combat), but only when the new reading
    covers every game the old one did, so a partial log never loses a game. A
    kept review (`arena_review`) stays: it was paid for, and it says what it
    was written from."""
    new = [g for g in games if g.get("record")]
    if not new:
        return 0
    have = {r[0]: r[1] for r in conn.execute(
        "SELECT game, record FROM arena_game WHERE match_id=?", (match_id,))}
    if have:
        fmt = min(g["record"]["record"] for g in new)
        if min(have.values()) >= fmt or not set(have) <= {g["n"] for g in new}:
            return 0
        for t in ("arena_board", "arena_event", "arena_turn", "arena_game"):
            conn.execute(f"DELETE FROM {t} WHERE match_id=?", (match_id,))
    n = 0
    for g in new:
        r = g["record"]
        conn.execute(
            """INSERT INTO arena_game (match_id, game, record, on_play, won, turns, mulligans,
                   ended, conceded, life_you, life_them, opening, keeps, complete, checks, tokens)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (match_id, g["n"], r["record"], None if r["on_play"] is None else int(r["on_play"]),
             None if g.get("won") is None else int(g["won"]), r["turns"], g.get("mulligans") or 0,
             r["ended"], r["conceded"], r["life_you"], r["life_them"],
             None if r["opening"] is None else json.dumps(r["opening"]), json.dumps(r["keeps"]),
             int(r["complete"]), json.dumps({k: list(v) for k, v in r["checks"].items()}),
             json.dumps({str(k): v for k, v in (r.get("tokens") or {}).items()})))
        conn.executemany(
            """INSERT INTO arena_turn (match_id, game, turn, whose, life_you, life_them, lands,
                   lands_left, spent_you, spent_them, hand) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            [(match_id, g["n"], t["turn"], t["whose"] or "?", t["life_you"], t["life_them"],
              t["lands"], t["lands_left"], t["spent_you"], t["spent_them"],
              None if t["hand"] is None else json.dumps(t["hand"])) for t in r["turn_rows"]])
        conn.executemany(
            """INSERT INTO arena_event (match_id, game, seq, turn, who, kind, grp_id, mana, phase,
                   zone, target_grp, target_who, amount, cause_grp)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            [(match_id, g["n"], e["seq"], e["turn"], e["who"] or "?", e["kind"], e["grp_id"],
              e.get("mana"), e.get("phase"), e.get("zone"), e.get("target_grp"),
              e.get("target_who"), e.get("amount"), e.get("cause_grp")) for e in r["events"]])
        conn.executemany(
            """INSERT INTO arena_board (match_id, game, turn, n, who, grp_id, types, power,
                   toughness, loyalty, tapped, token) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            [(match_id, g["n"], b["turn"], b["n"], b["who"] or "?", b["grp_id"], b["types"],
              b["power"], b["toughness"], b["loyalty"], int(b["tapped"]), int(b["token"]))
             for b in r.get("board") or []])
        n += 1
    return n


# ====================================================================== read
#
# The Match log's two reads (plans/game-memory.md B2). Names come at READ time,
# through the same resolver every other Arena read uses, so a card the corpus
# learns later is named the next time the page loads.

def _cards(conn, grp_ids, resolve=None, tokens: dict | None = None) -> dict[int, dict]:
    """grp_id -> {name, oracle_id, fast}. `fast` is instant or flash: True,
    False, or None when the corpus does not know the card. It is what splits
    an `unused` card into HELD (a choice: Bowmasters through game 2 on 11/15)
    and STUCK (sorcery speed, and you had the mana).

    `tokens` is a record's own {grp: "Elf Warrior"} (format 2): a token the
    corpus cannot name reads "Elf Warrior token", never "#75376"."""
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
        elif tokens and (tokens.get(g) or tokens.get(str(g))):
            out[g] = {"name": f"{tokens.get(g) or tokens.get(str(g))} token",
                      "oracle_id": None, "fast": None}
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
                        "group": group_key(r[6], r[5]),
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
    boards = conn.execute("SELECT * FROM arena_board WHERE match_id=? AND game=? ORDER BY turn, n",
                          (match_id, n)).fetchall()
    opening = json.loads(g["opening"]) if g["opening"] else None
    hands = {t["turn"]: json.loads(t["hand"]) for t in turns if t["hand"]}
    ids = set(opening or []) | {x for h in hands.values() for x in h} | {
        x for e in events for x in (e["grp_id"], e["target_grp"], e["cause_grp"])
        if x is not None} | {b["grp_id"] for b in boards if b["grp_id"] is not None}
    tokens = json.loads(g["tokens"]) if g["tokens"] else {}
    named = _cards(conn, ids, resolve, tokens)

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
        # Format 2 (B1b): what it hit, blocked or targeted, how much, and what
        # removed it. All None on a format-1 record.
        by_turn.setdefault(e["turn"], []).append(
            {"who": e["who"], "kind": kind, "card": card(e["grp_id"]), "zone": e["zone"],
             "mana": e["mana"], "target": card(e["target_grp"]),
             "target_who": e["target_who"], "amount": e["amount"],
             "cause": card(e["cause_grp"])})
    # Format 3 (D30): the board as each turn's first main phase began. None on
    # an older record, which never read it; [] when nothing was out (turn 1),
    # or on a last turn that ended before its main phase.
    on_board: dict[int, list] | None = None
    if g["record"] >= 3:
        on_board = {}
        for b in boards:
            on_board.setdefault(b["turn"], []).append(
                {"who": b["who"], "card": card(b["grp_id"]), "types": b["types"],
                 "power": b["power"], "toughness": b["toughness"], "loyalty": b["loyalty"],
                 "tapped": bool(b["tapped"]), "token": bool(b["token"])})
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
                           "board": None if on_board is None else on_board.get(t["turn"], []),
                           "events": by_turn.get(t["turn"], [])} for t in turns]}


# ===================================================================== stats
#
# "How you're playing", the top of the Match log (plans/game-memory.md B2b,
# D16-D21, Chris 2026-11-17). Everything here is a COUNT the engine makes;
# nothing is a model's word.

# A deck gets a button of its own from this many matches: D6's hunch floor.
# Fewer, and it is counted under "All decks" only. On 11/17 that left two
# decks (Mono Black Discard 14, Affinity 10) and three one- or two-match lists.
MIN_DECK_MATCHES = 3


def group_key(deck_id, deck_name) -> str:
    """Which deck a match counts for. NOT its MTGA name alone: on 11/04 a match
    named "Historic Azorius Affinity", like deck 217's ten, was a different 60
    that shared no card with 217's list and had no `deck_id` (`which_deck`
    found no saved list near it). By name, it would have joined Affinity's
    record. So a linked match is its deck; an unlinked one is its name."""
    return f"deck:{deck_id}" if deck_id else f"name:{deck_name or ''}"


def _pct(won: int, lost: int) -> int | None:
    # Shown at any count since D16 (Chris asked for "a w/l %" beside the
    # record). The rest of the app gives a rate only from MIN_GAMES (D57); here
    # the page always prints the n beside it, and says a difference becomes a
    # pattern only at MIN_GAMES a side.
    return round(100 * won / (won + lost)) if won + lost else None


def _wl(rows) -> dict:
    won = sum(1 for r in rows if r is True)
    lost = sum(1 for r in rows if r is False)
    return {"won": won, "lost": lost, "pct": _pct(won, lost)}


def _main(deck_cards: str | None) -> dict[int, int]:
    try:
        main = (json.loads(deck_cards or "{}") or {}).get("main") or {}
    except (TypeError, ValueError):
        return {}
    return {int(k): int(v) for k, v in main.items()}


def stats(conn, *, resolve=None) -> dict:
    """ArenaStats: the record per deck and for all decks together.

    Per deck (D18): record with a win % (D16), on the play and on the draw,
    mulligans, the last ten matches, a trend (D21: win % since the deck's
    first match, one point a match, and a `change` wherever the played 60
    differs from the match before -- Affinity's changed twice by 11/17), when
    games end (D20), and three counts from the turn-by-turn records (D17):
    could have cast, held, and the cards you took from their hand. Each count
    carries the games behind it (`match_id:n`), so the page can show them (D19).

    The record and trend count MATCHES; play/draw, mulligans and "when games
    end" count GAMES. Every game so far is best-of-one, where they agree.
    """
    from .arenalog import UNPLACED, MIN_GAMES
    matches = conn.execute(
        """SELECT m.match_id, m.played_at, m.won, m.games, m.deck_name, m.deck_id,
                  m.deck_cards, d.name, f.name
           FROM arena_match m
           LEFT JOIN deck d ON d.id = m.deck_id
           LEFT JOIN field_deck f ON f.id = m.field_ref
           ORDER BY m.played_at, m.match_id""").fetchall()
    rec = {(r[0], r[1]): r for r in conn.execute(
        "SELECT match_id, game, conceded FROM arena_game")}
    unused: dict[tuple, list[int]] = {}
    took: dict[tuple, list[tuple]] = {}
    for mid, g, turn, kind, grp in conn.execute(
            "SELECT match_id, game, turn, kind, grp_id FROM arena_event "
            "WHERE kind IN ('unused', 'took') ORDER BY match_id, game, seq"):
        if kind == "unused":
            unused.setdefault((mid, g), []).append(grp)
        else:
            took.setdefault((mid, g), []).append((turn, grp))
    ids = {g for v in unused.values() for g in v} | {g for v in took.values() for _, g in v}
    for m in matches:
        ids |= set(_main(m[6]))
    named = _cards(conn, ids, resolve)

    def card(g):
        c = named.get(g) or {"name": f"#{g}", "oracle_id": None}
        return {"name": c["name"], "oracle_id": c["oracle_id"]}

    groups: dict[str, list] = {}
    for m in matches:
        groups.setdefault(group_key(m[5], m[4]), []).append(m)

    def build(key: str, ms: list) -> dict:
        last = ms[-1]
        label = ("All decks" if key == "*" else last[7] if last[5] and last[7]
                 else last[4] or "a deck with no name")
        games, ends = [], []
        stuck = {"count": 0, "games": []}
        held = {"count": 0, "games": []}
        picks = {"count": 0, "games": [], "picks": []}
        for m in ms:
            opp = None if m[8] in (None, UNPLACED) else m[8]
            for g in json.loads(m[3] or "[]"):
                n = g.get("n")
                gid = f"{m[0]}:{n}"
                games.append(g)
                if g.get("turns") and g.get("won") is not None:
                    k = rec.get((m[0], n))
                    ends.append({"game": gid, "at": m[1], "turns": g["turns"], "won": g["won"],
                                 "conceded": k[2] if k else None, "opponent": opp,
                                 "recorded": k is not None})
                fast = [(named.get(x) or {}).get("fast") for x in unused.get((m[0], n), [])]
                s, h = sum(1 for f in fast if f is False), sum(1 for f in fast if f is True)
                if s:
                    stuck["count"] += s
                    stuck["games"].append(gid)
                if h:
                    held["count"] += h
                    held["games"].append(gid)
                t = took.get((m[0], n), [])
                if t:
                    picks["count"] += len(t)
                    picks["games"].append(gid)
                    picks["picks"] += [{"game": gid, "at": m[1], "turn": turn, "card": card(x),
                                        "opponent": opp} for turn, x in t]
        picks["picks"].sort(key=lambda p: (p["at"] or "", p["turn"]), reverse=True)
        trend, w, l, prev, carry = [], 0, 0, None, None
        for m in ms:
            main = _main(m[6])
            if key != "*" and prev is not None and main and main != prev:
                cs = sorted(set(main) | set(prev), key=lambda c: card(c)["name"])
                carry = ([f"+{main[c] - prev.get(c, 0)} {card(c)['name']}"
                          for c in cs if main.get(c, 0) > prev.get(c, 0)] +
                         [f"−{prev[c] - main.get(c, 0)} {card(c)['name']}"
                          for c in cs if main.get(c, 0) < prev.get(c, 0)])
            if main:
                prev = main
            if m[2] is None:
                # No result, no point; a list change on it marks the next one.
                continue
            w, l = w + bool(m[2]), l + (not m[2])
            first = (json.loads(m[3] or "[]") or [{}])[0].get("n", 1)
            trend.append({"game": f"{m[0]}:{first}", "at": m[1], "won": bool(m[2]),
                          "opponent": None if m[8] in (None, UNPLACED) else m[8],
                          "won_so_far": w, "lost_so_far": l, "pct": _pct(w, l),
                          "change": carry})
            carry = None
        mull = [g for g in games if (g.get("mulligans") or 0) > 0]
        return {"key": key, "label": label, "deck_id": None if key == "*" else last[5],
                "matches": len(ms), "games": len(games), "last_at": last[1],
                "recorded": sum(1 for m in ms for g in json.loads(m[3] or "[]")
                                if (m[0], g.get("n")) in rec),
                "record": _wl([None if m[2] is None else bool(m[2]) for m in ms]),
                "play": {**_wl([g.get("won") for g in games if g.get("on_play") is True]),
                         "games": sum(1 for g in games if g.get("on_play") is True)},
                "draw": {**_wl([g.get("won") for g in games if g.get("on_play") is False]),
                         "games": sum(1 for g in games if g.get("on_play") is False)},
                "mulligans": {**_wl([g.get("won") for g in mull]), "games": len(mull)},
                "last10": [{"game": f"{m[0]}:{(json.loads(m[3] or '[]') or [{}])[0].get('n', 1)}",
                            "at": m[1], "won": None if m[2] is None else bool(m[2]),
                            "opponent": None if m[8] in (None, UNPLACED) else m[8]}
                           for m in ms[-10:]],
                "trend": trend, "ends": ends,
                "counts": {"stuck": stuck, "held": held, "took": picks}}

    decks = sorted((build(k, ms) for k, ms in groups.items()),
                   key=lambda d: d["last_at"] or "", reverse=True)
    shown = [d for d in decks if d["matches"] >= MIN_DECK_MATCHES]
    return {"decks": decks, "all": build("*", matches) if matches else None,
            "pick": shown[0]["key"] if shown else "*",
            "min_deck_matches": MIN_DECK_MATCHES, "min_games": MIN_GAMES}

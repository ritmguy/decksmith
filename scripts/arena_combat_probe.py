#!/usr/bin/env python3
"""Is combat in the log? (the combat probe, plans/game-memory.md P2)

    .venv/bin/python scripts/arena_combat_probe.py data/raw/arena/2026-11-15/ \
        [data/raw/arena/] [--game N] [--json out.json]

Why. Chris's first live review of a loss (2026-11-17) "couldn't tell me what
killed my creatures and planeswalker. That's a big gap." The record (B1) keeps
hands, draws, casts, land drops and life at the end of each turn, and nothing
of combat: the review prompt has to say "damage shows only as life totals".
P1 had already counted what nothing read: "9 attack and 6 block declarations".
Before B1b puts combat in the record (D26-D29), this answers from real files
whether the log holds it ALL, and checks the reading against something the
record already trusts: life.

What it reads, beside everything B1 reads (it runs the real parser, with the
game recorder extended, so it sees exactly what an upload sees):
- **attacks**: a card with `attackState` Attacking/Declared, and its
  `attackInfo.targetId` (a seat: you or them; or a planeswalker's instance);
- **blocks**: `blockState` Blocking, and `blockInfo.attackerIds`;
- **damage**: `AnnotationType_DamageDealt`, affector (the source) -> affected
  (a seat or a card), `damage` the amount;
- **life**: `AnnotationType_ModifiedLife`, `life` the change, affector the cause;
- **targets**: `AnnotationType_TargetSpec`, the spell or ability -> its targets;
- **abilities**: `GameObjectType_Ability` on the stack: `objectSourceGrpId` is
  the card, `grpId` the ability (Liliana's +1 and -2 are different ids);
- **loyalty**: counter type 7 added / removed on a planeswalker;
- **deaths**: the SBA zone transfers (`SBA_Damage`, `SBA_ZeroToughness`,
  `SBA_ZeroLoyalty`, `SBA_Deathtouch`), traced back through
  `AnnotationType_ObjectIdChanged` (a card is re-numbered on every move) to the
  damage that card took that turn.

The checks, per game:
- **life adds up**: on every turn, each player's life change equals the sum of
  the `ModifiedLife` changes to them that turn;
- **damage is in the life**: every point of damage dealt to a player appears
  as a `ModifiedLife` loss (lifelink and drains are the rest of the life);
- **every attack has a target** and **every block names a known attacker**;
- **every death has a cause**: a creature that died to damage has the damage
  (and its source) that turn; a planeswalker that left at zero loyalty has the
  damage or the activation that took it there.

READ-ONLY, and like the other probes it never prints who anyone is: seats are
"you" and "them", and nothing from the log is printed but enum values, counts
and card names.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from decksmith import arenagame, arenalog, db  # noqa: E402

_DEATH = {"SBA_Damage", "SBA_ZeroToughness", "SBA_ZeroLoyalty", "SBA_Deathtouch"}
_LOYALTY = 7


def _d(a: dict) -> dict:
    return arenagame._details(a)


class Probe(arenagame.Recorder):
    """B1's recorder, plus everything combat. Pure: messages in, lists out."""

    def __init__(self, seat):
        super().__init__(seat)
        self.p_attacks: dict[tuple, dict] = {}       # (turn, instance) -> attack
        self.p_blocks: dict[tuple, dict] = {}
        self.damage: list[dict] = []
        self.lifemod: list[dict] = []
        self.targets: list[dict] = []
        self.abilities: dict[int, dict] = {}       # instance -> ability on the stack
        self.loyalty: list[dict] = []
        self.deaths: list[dict] = []
        self.renamed: dict[int, int] = {}          # new id -> original id
        self.known: dict[int, dict] = {}           # every object ever seen, by id
        self._spec_seen: set = set()

    def _orig(self, i):
        seen = set()
        while i in self.renamed and i not in seen:
            seen.add(i)
            i = self.renamed[i]
        return i

    def _card(self, i):
        o = self.objs.get(i) or self.known.get(i) or {}
        g = o.get("overlayGrpId") or o.get("grpId")
        return {"id": i, "grp": None if g in arenagame._NO_CARD else g,
                "who": self._who(o.get("controllerSeatId") or o.get("ownerSeatId")),
                "kind": o.get("type"), "types": o.get("cardTypes") or [],
                "source_grp": o.get("objectSourceGrpId")}

    def _target(self, t):
        # Seats are 1 and 2; anything else is an instance.
        if t in (1, 2) and t not in self.objs:
            return {"player": self._who(t)}
        return self._card(t)

    def state(self, gsm: dict):
        for o in gsm.get("gameObjects") or []:
            if isinstance(o, dict) and "instanceId" in o:
                self.known[o["instanceId"]] = o
        # Annotations first sit in super().state; the re-numbering must be known
        # before a death in the same message is traced, so it is read here too.
        for a in gsm.get("annotations") or []:
            if isinstance(a, dict) and "AnnotationType_ObjectIdChanged" in (a.get("type") or []):
                d = _d(a)
                if d.get("new_id") is not None and d.get("orig_id") is not None:
                    self.renamed[d["new_id"]] = d["orig_id"]
        super().state(gsm)
        # TargetSpec lives in persistentAnnotations ONLY (19 of 19 in the 11/15
        # Player-prev.log), repeated in every message while its spell is on the
        # stack: read each once, by its annotation id.
        for a in gsm.get("persistentAnnotations") or []:
            if (isinstance(a, dict) and "AnnotationType_TargetSpec" in (a.get("type") or [])
                    and a.get("id") not in self._spec_seen):
                self._spec_seen.add(a.get("id"))
                d = _d(a)
                self.targets.append({"turn": self.turn, "source": self._card(a.get("affectorId")),
                                     "targets": [self._target(t) for t in a.get("affectedIds") or []],
                                     "ability": d.get("abilityGrpId")})
        for o in gsm.get("gameObjects") or []:
            if not isinstance(o, dict) or "instanceId" not in o:
                continue
            i = o["instanceId"]
            if o.get("attackState") in ("AttackState_Attacking", "AttackState_Declared"):
                tgt = (o.get("attackInfo") or {}).get("targetId")
                a = self.p_attacks.setdefault((self.turn, i), {"turn": self.turn, "attacker": self._card(i),
                                                             "target": None})
                if tgt is not None:
                    a["target"] = self._target(tgt)
            if o.get("blockState") == "BlockState_Blocking":
                ids = (o.get("blockInfo") or {}).get("attackerIds") or []
                b = self.p_blocks.setdefault((self.turn, i), {"turn": self.turn, "blocker": self._card(i),
                                                            "attackers": []})
                if ids:
                    b["attackers"] = [self._card(x) for x in ids]
            if o.get("type") == "GameObjectType_Ability" and i not in self.abilities:
                parent = self.objs.get(o.get("parentId")) or self.known.get(o.get("parentId")) or {}
                self.abilities[i] = {"turn": self.turn, "ability": o.get("grpId"),
                                     "source_grp": o.get("objectSourceGrpId"),
                                     "source_types": parent.get("cardTypes") or [],
                                     "who": self._who(o.get("controllerSeatId"))}

    def _annotation(self, a: dict, rec):
        super()._annotation(a, rec)
        types = a.get("type") or []
        d = _d(a)
        src = a.get("affectorId")
        if "AnnotationType_DamageDealt" in types:
            for t in a.get("affectedIds") or []:
                self.damage.append({"turn": self.turn, "source": self._card(src),
                                    "target": self._target(t), "target_orig": self._orig(t),
                                    "amount": d.get("damage"), "dtype": d.get("type")})
        if "AnnotationType_ModifiedLife" in types:
            for t in a.get("affectedIds") or []:
                self.lifemod.append({"turn": self.turn, "who": self._who(t), "life": d.get("life"),
                                     "source": self._card(src) if src else None})
        if "AnnotationType_TargetSpec" in types:
            self.targets.append({"turn": self.turn, "source": self._card(src),
                                 "targets": [self._target(t) for t in a.get("affectedIds") or []],
                                 "ability": d.get("abilityGrpId")})
        if ("AnnotationType_CounterAdded" in types or "AnnotationType_CounterRemoved" in types) \
                and d.get("counter_type") == _LOYALTY:
            sign = 1 if "AnnotationType_CounterAdded" in types else -1
            for t in a.get("affectedIds") or []:
                self.loyalty.append({"turn": self.turn, "walker": self._card(t),
                                     "change": sign * (d.get("transaction_amount") or 0),
                                     "by": self._card(src) if src else None})
        if "AnnotationType_ZoneTransfer" in types and d.get("category") in _DEATH:
            for t in a.get("affectedIds") or []:
                c = self._card(t)
                if c["grp"] is None:
                    c = self._card(self._orig(t))
                self.deaths.append({"turn": self.turn, "how": d["category"], "card": c,
                                    "orig": self._orig(t)})

    def finish(self, deck_size):
        r = super().finish(deck_size)
        if r is None:
            return None
        r["combat"] = {"attacks": list(self.p_attacks.values()), "blocks": list(self.p_blocks.values()),
                       "damage": self.damage, "lifemod": self.lifemod, "targets": self.targets,
                       "abilities": list(self.abilities.values()), "loyalty": self.loyalty,
                       "deaths": self.deaths, "turn_rows": r["turn_rows"]}
        return r


def checks(c: dict) -> dict:
    out = {}
    # life adds up: per turn and player, the change in life = the ModifiedLife sum
    rows = c["turn_rows"]
    prev = {"you": 20, "them": 20}
    bad = []
    mods = defaultdict(int)
    for m in c["lifemod"]:
        if m["who"] and m["life"] is not None:
            mods[(m["turn"], m["who"])] += m["life"]
    for r in rows:
        for who in ("you", "them"):
            now = r[f"life_{who}"]
            if now is None:
                continue
            if now - prev[who] != mods[(r["turn"], who)]:
                bad.append((r["turn"], who, now - prev[who], mods[(r["turn"], who)]))
            prev[who] = now
    out["life adds up"] = (not bad, f"{len(rows)} turns" + (f"; off on {bad[:3]}" if bad else ""))
    # damage is in the life: damage to each player per turn <= the loss in ModifiedLife
    dmg = defaultdict(int)
    for x in c["damage"]:
        if "player" in x["target"]:
            dmg[(x["turn"], x["target"]["player"])] += x["amount"] or 0
    loss = defaultdict(int)
    for m in c["lifemod"]:
        if m["who"] and (m["life"] or 0) < 0:
            loss[(m["turn"], m["who"])] += -m["life"]
    over = [(k, v, loss[k]) for k, v in dmg.items() if v > loss[k]]
    total = sum(dmg.values())
    out["damage is in the life"] = (not over, f"{total} damage to players" +
                                    (f"; more than the life lost on {over[:3]}" if over else ""))
    untargeted = [a for a in c["attacks"] if not a["target"]]
    out["every attack has a target"] = (not untargeted,
                                        f"{len(c['attacks'])} attacks, {len(untargeted)} without")
    att = {(a["turn"], a["attacker"]["id"]) for a in c["attacks"]}
    orphan = [b for b in c["blocks"] if not b["attackers"] or
              any((b["turn"], x["id"]) not in att for x in b["attackers"])]
    out["every block names an attacker"] = (not orphan,
                                            f"{len(c['blocks'])} blocks, {len(orphan)} unmatched")
    # every death has a cause
    took = defaultdict(list)
    for x in c["damage"]:
        if "player" not in x["target"]:
            took[(x["turn"], x["target_orig"])].append(x)
    walker_drop = defaultdict(list)
    for l in c["loyalty"]:
        walker_drop[(l["turn"], l["walker"]["id"])].append(l)
    unexplained = []
    for dth in c["deaths"]:
        k = (dth["turn"], dth["orig"])
        if dth["how"] in ("SBA_Damage", "SBA_Deathtouch"):
            ok = bool(took.get(k))
        elif dth["how"] == "SBA_ZeroLoyalty":
            ok = bool(took.get(k)) or any(l["change"] < 0 for kk, ls in walker_drop.items()
                                          if kk[0] == dth["turn"] for l in ls)
        else:   # zero toughness: a -X/-X or a lost pump; the record has the spell cast
            ok = True
        if not ok:
            unexplained.append((dth["turn"], dth["how"], dth["card"]["grp"]))
    out["every death has a cause"] = (not unexplained, f"{len(c['deaths'])} deaths" +
                                      (f"; no cause for {unexplained}" if unexplained else ""))
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--game", type=int, help="print one game's combat in full (1-based)")
    ap.add_argument("--json")
    args = ap.parse_args(argv)
    files = []
    for p in map(Path, args.paths):
        for f in ([p] if p.is_file() else sorted(p.glob("Player*.log"))):
            files.append((str(f), f.read_text(errors="replace")))
    arenagame.Recorder = Probe          # the parser makes one per game
    parsed = arenalog.parse(files)
    games = [(m, g) for m in parsed["matches"] for g in m.get("records") or []
             if g.get("record") and "combat" in g["record"]]
    ids = set()
    for _, g in games:
        c = g["record"]["combat"]
        for x in c["damage"] + c["targets"]:
            ids |= {x["source"]["grp"]} | {x.get("target", {}).get("grp")} | \
                   {t.get("grp") for t in x.get("targets") or []}
        for a in c["attacks"]:
            ids |= {a["attacker"]["grp"], (a["target"] or {}).get("grp")}
        for b in c["blocks"]:
            ids |= {b["blocker"]["grp"]} | {x["grp"] for x in b["attackers"]}
        for d in c["deaths"]:
            ids.add(d["card"]["grp"])
        for ab in c["abilities"]:
            ids.add(ab["source_grp"])
        for l in c["loyalty"]:
            ids.add(l["walker"]["grp"])
    conn = db.connect_shared()
    names = {g: v["name"] for g, v in arenagame._cards(conn, {i for i in ids if i}).items()}
    nm = lambda g: names.get(g, f"#{g}") if g else "?"
    tg = lambda t: (t or {}).get("player") or f"{nm((t or {}).get('grp'))} ({(t or {}).get('who')})"

    report, held, total = [], 0, 0
    for k, (m, g) in enumerate(games, 1):
        c = g["record"]["combat"]
        ch = checks(c)
        held += sum(ok for ok, _ in ch.values())
        total += len(ch)
        nonland = [x for x in c["abilities"] if "CardType_Land" not in x["source_types"]]
        walkers = [x for x in c["abilities"] if "CardType_Planeswalker" in x["source_types"]]
        counts = {"attacks": len(c["attacks"]), "blocks": len(c["blocks"]),
                  "damage events": len(c["damage"]), "targets": len(c["targets"]),
                  "abilities (not lands)": len(nonland), "planeswalker abilities": len(walkers),
                  "loyalty changes": len(c["loyalty"]),
                  "deaths": len(c["deaths"])}
        print(f"\n== game {k}: {m.get('deck_name') or '?'}, {g['record']['turns']} turns, "
              f"{'won' if g.get('won') else 'lost'}")
        print("   " + ", ".join(f"{v} {n}" for n, v in counts.items()))
        for name, (ok, why) in ch.items():
            print(f"   [{'ok' if ok else 'NO'}] {name}: {why}")
        report.append({"game": k, "counts": counts,
                       "checks": {n: {"ok": ok, "why": why} for n, (ok, why) in ch.items()}})
        if args.game == k:
            print("\n   --- in full")
            byturn = defaultdict(list)
            for a in c["attacks"]:
                byturn[a["turn"]].append(f"{a['attacker']['who']} attack: {nm(a['attacker']['grp'])} -> {tg(a['target'])}")
            for b in c["blocks"]:
                byturn[b["turn"]].append(f"{b['blocker']['who']} block: {nm(b['blocker']['grp'])} blocks "
                                         + ", ".join(nm(x["grp"]) for x in b["attackers"]))
            for x in c["damage"]:
                byturn[x["turn"]].append(f"damage: {nm(x['source']['grp'])} ({x['source']['who']}) -> "
                                         f"{tg(x['target'])}: {x['amount']} (type {x['dtype']})")
            for ab in [x for x in c["abilities"] if "CardType_Land" not in x["source_types"]]:
                byturn[ab["turn"]].append(f"{ab['who']} ability: {nm(ab['source_grp'])} (ability {ab['ability']})")
            for t in c["targets"]:
                byturn[t["turn"]].append(f"target: {nm(t['source']['source_grp'] or t['source']['grp'])} -> "
                                         + ", ".join(tg(x) for x in t["targets"]))
            for l in c["loyalty"]:
                byturn[l["turn"]].append(f"loyalty: {nm(l['walker']['grp'])} {l['change']:+d}")
            for d in c["deaths"]:
                byturn[d["turn"]].append(f"died: {nm(d['card']['grp'])} ({d['card']['who']}) {d['how']}")
            for t in sorted(byturn):
                print(f"   T{t}")
                for line in byturn[t]:
                    print(f"      {line}")
    print(f"\n{held} of {total} checks hold across {len(games)} games")
    if args.json:
        Path(args.json).write_text(json.dumps(report, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Audit decks and render their findings."""
import sys, json
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from decksmith import db, audit as A

ICON = {"error": "\033[31m✗\033[0m", "warn": "\033[33m!\033[0m", "info": "\033[36mi\033[0m"}

conn = db.connect()
base = A.baselines(conn)
print(f"baselines from {base['n']} labelled bracket-2 precons: "
      f"lands {base['lands']:.0f} | ramp {base['ramp']:.0f} | "
      f"sources {base['sources']:.0f} | avgMV {base['avg_mv']:.2f} | salt {base['salt']:.1f}\n")

where = "d.source='manabox'" if len(sys.argv) < 2 else f"d.id={int(sys.argv[1])}"
for did, name in conn.execute(f"SELECT d.id, d.name FROM deck d WHERE {where} ORDER BY d.id"):
    s = A.deck_stats(conn, did)
    print(f"\033[1m{name}\033[0m  ({s['size']} cards)")
    print(f"  lands {s['lands']}  ramp {s['ramp']}  sources {s['sources']}  "
          f"avgMV {s['avg_mv']:.2f}  tutors {s['tutors']}  GC {s['gc']}  "
          f"salt {s['salt']:.1f}  combos {s['combos']}")
    findings = A.audit(conn, did, base)
    run = A.persist(conn, did, findings)
    for f in findings:
        print(f"  {ICON[f['severity']]} [{f['code']}] {f['claim']}")
        if f["code"] == "COMMANDER_AMBIGUOUS":
            print(f"      {', '.join(f['evidence']['candidates'][:6])} …")
        if f["code"] == "COMBO_PRESENT":
            for k in f["evidence"]["combos"]:
                print(f"      [{k['tag']}] {k['pieces']} → {(k['produces'] or '')[:60]}")
        if f["code"] == "MANA_UNCASTABLE":
            print(f"      sources: {f['evidence']['sources']}")
            for r in f["evidence"]["spells"][:5]:
                print(f"      {r['p']:>6.0%}  {r['name']:<28} {r['cost']:<16}"
                      f" {r['color']}x{r['pips']} have {r['have']} want {r['want']}")
        if f["code"] == "MANA_PLAN":
            ev = f["evidence"]
            for i, x in enumerate(ev["picks"]):
                tag = "owned" if x["owned"] else (f"${x['price']:.2f}" if x["price"] else "?")
                line = f"      + {x['name'][:32]:<32} {x['produces']:<3} {tag:>7}"
                if ev["cuts"] and i < len(ev["cuts"]):
                    line += f"  << cut {ev['cuts'][i]['name'][:22]} ({ev['cuts'][i]['p']:.0%})"
                print(line)
        if f["code"] == "COMBO_ONE_AWAY":
            for k in f["evidence"]["options"][:6]:
                tag = "owned" if k["owned"] else (f"${k['price']:.2f}" if k["price"] else "?")
                print(f"      + {k['add'][:26]:<26} {tag:>8}  [{k['tag']}] b{k['bracket']}+"
                      f" anchor={k['anchor']}")
                print(f"          {k['with'][:62]}")
                print(f"          → {k['produces']}")
        if f["code"] == "COMBO_OVER_BRACKET":
            for k in f["evidence"]["options"]:
                print(f"      x {k['add'][:26]:<26} needs bracket {k['bracket']} [{k['tag']}]")
    print(f"  \033[2mrun {run} · {len(findings)} findings persisted\033[0m\n")

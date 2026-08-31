"""decksmith command line.

    decksmith ingest [oracle|printings|precons|combos|all]
    decksmith import <manabox.csv>
    decksmith commander <deck_id> "<card name>"
    decksmith decks
    decksmith audit [deck_id]
    decksmith upgrade <deck_id> [budget] [--bracket N]
    decksmith annotate [estimate|decks|corpus|collect <id>|validate]
    decksmith meta [ingest YYYY MM [format] | staples [main|side] | archetypes
                    | classify | verify | status]
"""
from __future__ import annotations

import sys
from pathlib import Path

from . import db


def _ingest(args):
    from . import mtgjson, scryfall, spellbook
    what = args[0] if args else "all"
    conn = db.connect()
    db.init_schema(conn)
    for f in Path(__file__).resolve().parent.parent.joinpath("sql").glob("0*.sql"):
        try:
            conn.executescript(f.read_text())
        except Exception:
            pass                      # migrations are idempotent-by-intent
    conn.commit()
    if what in ("oracle", "all"):
        print("[oracle]");    p, u = scryfall.download("oracle_cards"); scryfall.ingest_oracle(conn, p)
    if what in ("printings", "all"):
        print("[printings]"); p, u = scryfall.download("default_cards"); scryfall.ingest_printings(conn, p)
    if what in ("precons", "all"):
        print("[precons]")
        conn.execute("DELETE FROM deck WHERE source='mtgjson_precon'"); conn.commit()
        mtgjson.ingest_precons(conn)
    if what in ("combos", "all"):
        print("[combos]");    spellbook.ingest(conn)
    return 0


def _import(args):
    from . import manabox
    if not args:
        print("usage: decksmith import <manabox.csv>"); return 1
    conn = db.connect()
    s = manabox.import_csv(conn, args[0])
    for k, v in s.items():
        if k != "unmatched_names":
            print(f"  {k:<14} {v}")
    if s.get("unmatched_names"):
        print(f"  unmatched: {s['unmatched_names']}")
    return 0


def _commander(args):
    conn = db.connect()
    row = conn.execute("""SELECT c.oracle_id, c.name, c.can_command FROM deck_card dc
        JOIN card c USING(oracle_id) WHERE dc.deck_id=? AND c.name=?""",
        (int(args[0]), args[1])).fetchone()
    if not row:
        print(f"{args[1]!r} not in deck {args[0]}"); return 1
    if not row[2]:
        print(f"{row[1]!r} cannot legally be a commander"); return 1
    conn.execute("UPDATE deck_card SET zone='main' WHERE deck_id=? AND zone='commander'", (args[0],))
    conn.execute("UPDATE deck_card SET zone='commander' WHERE deck_id=? AND oracle_id=?",
                 (args[0], row[0]))
    conn.commit()
    print(f"  deck {args[0]}: commander = {row[1]}")
    return 0


def _decks(args):
    conn = db.connect()
    print(f"{'id':>4}  {'format':<10} {'cards':>5}  {'source':<16} name")
    for r in conn.execute("""SELECT d.id, d.format, COALESCE(SUM(dc.quantity),0), d.source, d.name
            FROM deck d LEFT JOIN deck_card dc ON dc.deck_id=d.id
            WHERE d.source!='mtgjson_precon' GROUP BY d.id ORDER BY d.id"""):
        print(f"{r[0]:>4}  {r[1]:<10} {r[2]:>5}  {r[3] or '':<16} {r[4]}")
    return 0


def _audit(args):
    import subprocess
    root = Path(__file__).resolve().parent.parent
    return subprocess.call([sys.executable, str(root / "scripts" / "audit.py"), *args])


def _annotate(args):
    import subprocess
    root = Path(__file__).resolve().parent.parent
    return subprocess.call([sys.executable, str(root / "scripts" / "annotate.py"), *args])


def _upgrade(args):
    from . import budget
    if not args:
        print("usage: decksmith upgrade <deck_id> [budget] [--bracket N]")
        return 1
    did = int(args[0])
    cash = float(args[1]) if len(args) > 1 and not args[1].startswith("--") else None
    ceil = None
    if "--bracket" in args:
        ceil = int(args[args.index("--bracket") + 1])
    conn = db.connect()
    name = conn.execute("SELECT name FROM deck WHERE id=?", (did,)).fetchone()
    if not name:
        print(f"no deck {did}")
        return 1
    p = budget.upgrade_plan(conn, did, budget=cash, max_bracket=ceil)
    lab = f"${cash:.2f}" if cash is not None else "unlimited"
    print(f"{name[0]} — budget {lab}"
          + (f", bracket ceiling {ceil}" if ceil else ""))
    print(f"  {len(p['picks'])}/{p['slots']} slots used, ${p['spend']:.2f} spent, "
          f"impact {p['total_impact']}, {p['free_upgrades']} already owned\n")
    if p["swaps"]:
        for sw in p["swaps"]:
            tag = "OWNED" if sw["cost"] == 0 else f"${sw['cost']:.2f}"
            print(f"   + {sw['add'][:30]:<30} {tag:>8}  [{sw['impact']}] {sw['kind']}")
            print(f"     - {sw['cut'][:30]:<30} {sw['cut_reason']}")
    else:
        for x in p["picks"]:
            tag = "OWNED" if x["owned"] else f"${x['cost']:.2f}"
            print(f"   + {x['add'][:30]:<30} {tag:>8}  [{x['impact']}] {x['kind']}")
            print(f"     {x['why'][:74]}")
    if p["over_budget"]:
        # Distinguish the two constraints: a $0.40 card skipped by a $25 plan
        # was crowded out of a deck SLOT, not priced out.
        cheap = sum(1 for x in p["over_budget"] if cash is None or x["cost"] <= cash)
        why = ("no slots left" if cheap == len(p["over_budget"])
               else "no slots or budget left")
        print(f"\n   next best ({why}):")
        for x in p["over_budget"][:3]:
            note = "affordable" if (cash is None or x["cost"] <= cash) else "over budget"
            print(f"     {x['add'][:30]:<30} ${x['cost']:>7.2f}  [{x['impact']}]  {note}")
    return 0


def _meta(args):
    from . import metagame
    conn = db.connect()
    sub = args[0] if args else "status"

    if sub == "ingest":
        y, m = int(args[1]), int(args[2])
        fmt = args[3] if len(args) > 3 else "modern"
        print(f"[{fmt}, {y}-{m:02d}]")
        st = metagame.ingest_month(conn, y, m, fmt)
        print(f"  source {st['sha'][:8]} @ {st['sha_date']}   unmatched {st['unmatched']}")
        return 0

    if sub == "staples":
        zone = args[1] if len(args) > 1 else "side"
        fmt = args[2] if len(args) > 2 else "modern"
        s = metagame.summary(conn, fmt)
        print(f"{fmt}: {s['events']} events, {s['decks']:,} decks, "
              f"{s['from'][:10] if s['from'] else '?'} .. {s['to'][:10] if s['to'] else '?'}\n")
        rows = metagame.playrate(conn, fmt, zone, limit=20)
        win = {r["name"]: r["share"] for r in
               metagame.playrate(conn, fmt, zone, limit=200, winners_only=True)}
        print(f"  {'share':>6} {'winners':>8}  card                            copies")
        for r in rows:
            w = win.get(r["name"])
            delta = f"{w:7.1%}" if w is not None else "      -"
            print(f"  {r['share']:6.1%} {delta:>8}  {r['name'][:30]:<30}  {r['avg_copies']}x")
        return 0

    if sub == "classify":
        from . import archetypes as A
        fmt = args[1] if len(args) > 1 else "modern"
        defs, sha = A.fetch(fmt.capitalize())
        A.store(conn, defs, sha, fmt)
        st = A.classify_all(conn, fmt)
        tot = sum(st.values()) or 1
        print(f"  {len(defs)} definitions @ {sha[:8]}")
        for k in ("archetype", "fallback", "unmatched"):
            print(f"  {k:<11} {st[k]:>6,}  {st[k]/tot:6.1%}")
        return 0

    if sub == "archetypes":
        from . import archetypes as A
        fmt = args[1] if len(args) > 1 else "modern"
        print(f"  {'share':>6} {'decks':>6} {'win%':>6}  archetype")
        for r in A.breakdown(conn, fmt, limit=20):
            wr = r["winning"] / r["decks"] if r["decks"] else 0
            mark = {"archetype": " ", "fallback": "~", "unmatched": "?"}[r["kind"]]
            print(f"  {r['share']:6.1%} {r['decks']:>6} {wr:6.0%} {mark} {r['archetype'][:42]}")
        print("\n  ~ colour fallback (similarity bucket)   ? unclassified")
        return 0

    if sub == "verify":
        fmt = args[1] if len(args) > 1 else "modern"
        v = metagame.verify(conn, fmt)
        print(f"  {v['primary_reachable']}/{v['checked']} sampled events confirmed "
              f"against mtgo.com (the primary source)\n")
        for e in v["events"]:
            ok = "OK " if e["primary_status"] == 200 else f"{e['primary_status']}"
            print(f"   [{ok}] {e['event'][:44]:<44} {e['decks_held']} decks held")
        return 0

    st = metagame.staleness(conn)
    print(f"  events held   : {st['events']}")
    print(f"  newest event  : {st['newest_event']}")
    print(f"  last ingest   : {st['last_ingest']}")
    print(f"  upstream head : {st['upstream_sha'][:8] if st['upstream_sha'] else '?'}"
          f" @ {st['upstream_date']}")
    return 0


COMMANDS = {"ingest": _ingest, "import": _import, "commander": _commander,
            "decks": _decks, "audit": _audit, "annotate": _annotate,
            "upgrade": _upgrade, "meta": _meta}


def main(argv=None) -> int:
    argv = argv if argv is not None else sys.argv[1:]
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__); return 0
    fn = COMMANDS.get(argv[0])
    if not fn:
        print(f"unknown command {argv[0]!r}\n{__doc__}"); return 1
    return fn(argv[1:])

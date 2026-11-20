#!/usr/bin/env python3
"""Role-annotate cards with the LLM.

  annotate.py estimate                 cost for each scope/model
  annotate.py decks                    sync-annotate cards in imported decks
  annotate.py corpus --submit          submit whole corpus as a batch
  annotate.py collect <batch_id>       read a finished batch into the DB
  annotate.py eval [--run]             score the prompt on a stratified 119-card set
  annotate.py score [all|old|new]      re-score without re-running
                                       old = the archived 119-card pin,
                                       comparable to the v3/v4 series
  annotate.py compare <vA> <vB>        two runs against each other
  annotate.py audit <role>             re-audit baseline after a definition change
  annotate.py validate                 compare LLM output against rule baseline
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from decksmith import annotation_agreement as V, db, annotate, evaluate as E

DECK_WHERE = ("oracle_id IN (SELECT oracle_id FROM deck_card"
              " UNION SELECT oracle_id FROM corpus.deck_card)")
PRECON_WHERE = """oracle_id IN (
    SELECT dc.oracle_id FROM deck_card dc JOIN deck d ON d.id=dc.deck_id
    JOIN card cd USING(oracle_id)
    WHERE d.source='mtgjson_precon' AND cd.type_line NOT LIKE '%Land%')"""

def _member():
    """The member a command names, or None when there is none to name."""
    try:
        return db.resolve_user()
    except SystemExit:
        return None


def connect(cmd, argv):
    """A member's file when one is named or is the only one; else the corpus.

    A member's decks are the ONLY member data anything here reads: the
    `decks` scope (`annotate.SCOPES`, `DECK_WHERE`) is their `deck_card`
    beside the corpus's. Every other command reads and writes the corpus
    alone, and must not hang on how many member files exist: with a second
    one (pattrick, 2026-11-17) `db.connect()` refused every command here,
    `estimate` and a paid batch's `collect` included. A command that does
    read a member's decks still goes through `db.connect()`, whose refusal
    says how to name one -- an empty member would price nobody's decks.
    """
    scope = argv[3] if len(argv) > 3 else "precons"
    if _member() or cmd == "decks" or (cmd == "next" and scope == "decks"):
        return db.connect()
    return db.connect_shared(writable=True)


MEMBERLESS = ("\n{label}: a member's own decks -- name one to include them:"
              "\n   decksmith --user <name> annotate {cmd}")


def main(argv):
    cmd = argv[1] if len(argv) > 1 else "estimate"
    conn = connect(cmd, argv)
    member = _member()

    if cmd == "estimate":
        for label, where in [(k, v) for k, v in annotate.SCOPES.items()]:
            if label == "decks" and not member:
                print(MEMBERLESS.format(label=label, cmd=cmd))
                continue
            rows = annotate.fetch_cards(conn, where)
            print(f"\n{label}: {len(rows):,} cards")
            for m in ("claude-opus-5", "claude-sonnet-5", "claude-haiku-4-5"):
                e = annotate.estimate(rows, m)
                print(f"   {m:<18} {e['requests']:>5} reqs   ${e['usd']:>8}  (batch)")
        return 0

    if cmd == "decks":
        rows = annotate.fetch_cards(conn, DECK_WHERE)
        print(f"annotating {len(rows)} cards with {annotate.MODEL}")
        print(f"estimated ${annotate.estimate(rows, batch=False)['usd']} (sync pricing)")
        s = annotate.annotate_sync(conn, rows)
        print(f"  done: {s}")
        return 0

    if cmd in ("corpus", "precons"):
        scope = "precons" if cmd == "precons" else (
            argv[2] if len(argv) > 2 and not argv[2].startswith("--") else "playable")
        rows = annotate.fetch_cards(conn, annotate.SCOPES[scope])
        print(f"scope '{scope}': {len(rows):,} cards")
        if "--submit" not in argv:
            e = annotate.estimate(rows)
            print(f"would submit {e['requests']} requests, ~${e['usd']}. Add --submit.")
            return 0
        # A version that already holds annotations must not be re-run into.
        # `_store` is INSERT OR REPLACE and never DELETEs, so a second run at
        # the same version UNIONS its roles onto the first run's -- a card
        # keeps roles the new run did not give it. The eval versions each hold
        # the 301-card pin, and the corpus scope contains those same cards, so
        # submitting at an eval's version would quietly corrupt the yardstick
        # the run is measured against.
        held = conn.execute(
            "SELECT COUNT(DISTINCT oracle_id) FROM card_predicate WHERE version=?",
            (annotate.VERSION,)).fetchone()[0]
        if held and "--force" not in argv:
            print(f"REFUSING: version {annotate.VERSION} already holds {held:,} "
                  f"annotated cards.\n  A re-run UNIONS roles onto them rather "
                  f"than replacing them.\n  Use the next free version, or "
                  f"--force if you really mean to merge.")
            return 1
        bid = annotate.submit_batch(conn, rows)
        print(f"submitted batch {bid}\n  collect with: annotate.py collect {bid}")
        return 0

    if cmd == "collect":
        print(annotate.collect_batch(conn, argv[2]))
        return 0

    if cmd == "eval":
        ids = E.build_set(conn)
        rows = annotate.fetch_cards(
            conn, "oracle_id IN (%s)" % ",".join("?" * len(ids)), tuple(ids))
        est = annotate.estimate(rows, batch=False)
        print(f"eval set: {len(rows)} cards, {est['requests']} requests, "
              f"~${est['usd']} sync at {annotate.MODEL}")
        if "--run" not in argv:
            print("  add --run to actually call the API")
            return 0
        st = annotate.annotate_sync(conn, rows)
        print(f"  {st}")
        cmd = "score"          # fall through to scoring

    if cmd == "audit":
        # Changing a role definition silently invalidates every baseline entry
        # made under the old wording. That mistake has been made three times in
        # this project (God-Eternal Bontu, Aurelia Exemplar, and the threat set)
        # and each time it scored the MODEL wrong for following the new rule.
        # Re-audit the baseline for a role whenever its definition changes.
        from decksmith.roles import ROLES
        role = argv[2] if len(argv) > 2 else None
        if role not in ROLES:
            print(f"usage: annotate.py audit <role>\n  roles: {', '.join(sorted(ROLES))}")
            return 1
        print(f"DEFINITION: {ROLES[role]}\n")
        rows = conn.execute("""
            SELECT c.name, c.type_line, c.oracle_text FROM card_predicate p
            JOIN card c USING(oracle_id)
            WHERE p.version=? AND p.predicate=? ORDER BY c.name""",
            (annotate.BASELINE_VERSION, role)).fetchall()
        print(f"{len(rows)} baseline cards tagged '{role}' — check each against the above:\n")
        for n_, tl, tx in rows:
            print(f"  {n_}  [{tl[:34]}]")
            print(f"     {(tx or '').replace(chr(10),' / ')[:132]}")
        return 0

    if cmd == "compare":
        a, b = int(argv[2]), int(argv[3])
        ids = E.build_set(conn)
        r = E.compare_runs(conn, a, b, ids)
        print(f"  v{a} vs v{b} on {r['cards']} cards")
        print(f"  identical role sets : {r['identical']} ({r['agreement']:.1%})")
        print(f"  roles only in v{a}    : {r['roles_only_in_a']}")
        print(f"  roles only in v{b}    : {r['roles_only_in_b']}")
        print(f"  total roles          : v{a}={r['total_a']}  v{b}={r['total_b']}")
        return 0

    if cmd == "score":
        # The pin is a UNION of the archived 119-card set the v3/v4 series was
        # scored on and a fresh stratified draw. Scoring the whole thing mixes
        # two populations, so name which one you mean -- `old` is the only
        # number comparable to the 55.5 / 58.0 / 58.8 / 61.3 / 65.5% series.
        import json as _j
        ids = E.build_set(conn)
        # `eval --run` falls through to here with argv[2] == "--run", so a flag
        # must not be read as a population name.
        which = (argv[2] if len(argv) > 2 and not argv[2].startswith("--")
                 else "all")
        arch = E.PINNED.with_name("eval_set_119.json")
        if which in ("old", "new"):
            if not arch.exists():
                print(f"no archived pin at {arch.name}; only 'all' is available")
                return 1
            old_ids = set(_j.loads(arch.read_text())["oracle_ids"])
            ids = ([o for o in ids if o in old_ids] if which == "old"
                   else [o for o in ids if o not in old_ids])
        elif which != "all":
            print("usage: annotate.py score [all|old|new]")
            return 1
        print(f"  population: {which} ({len(ids)} cards of {len(E.build_set(conn))} pinned)")
        sc = E.score(conn, annotate.VERSION, ids)
        if sc.get("error"):
            print(f"  {sc['error']} — run: annotate.py eval --run")
            return 1
        print(f"\nscored {sc['scored']} cards, version {annotate.VERSION} "
              f"vs hand baseline {annotate.BASELINE_VERSION}")
        print(f"  exact match : {sc['exact_match']:.1%}  (whole role set identical)")
        print(f"  micro P/R/F1: {sc['micro_precision']:.2f} / "
              f"{sc['micro_recall']:.2f} / {sc['micro_f1']:.2f}\n")
        print(f"  {'role':<20} {'sup':>4} {'P':>6} {'R':>6} {'F1':>6}")
        for role, m in sorted(sc["per_role"].items(),
                              key=lambda x: -(x[1]["support"] or 0)):
            if not m["support"]:
                continue
            f = lambda v: f"{v:.2f}" if v is not None else "   -"
            print(f"  {role:<20} {m['support']:>4} {f(m['precision']):>6} "
                  f"{f(m['recall']):>6} {f(m['f1']):>6}")
        d = E.disagreements(conn, annotate.VERSION, ids, limit=12)
        if d:
            print(f"\n  review queue ({len(d)} disagreements):")
            for x in d:
                miss = f"missed {x['missed']}" if x["missed"] else ""
                extra = f"extra {x['extra']}" if x["extra"] else ""
                print(f"     {x['name'][:28]:<28} {miss} {extra}")
        return 0

    if cmd == "validate":
        V.report(conn)
        return 0

    if cmd == "next":
        import json as _j
        n = int(argv[2]) if len(argv) > 2 else 150
        scope = argv[3] if len(argv) > 3 else "precons"
        batch = annotate.next_batch(conn, n, scope)
        out = Path("data/raw/next_batch.json")
        out.write_text(_j.dumps({"scope": scope, "cards": batch}, indent=0))
        print(f"{len(batch)} cards -> {out}")
        for i, r in enumerate(batch):
            print(f"[{i}] {r['name']} | {r['cost'] or '-'} | {r['type']}\n    {r['text'][:110]}")
        return 0

    if cmd == "load":
        import json as _j
        payload = _j.loads(Path(argv[2]).read_text())
        print(annotate.load_annotations(conn, payload))
        return 0

    if cmd == "progress":
        for scope in ("decks", "precons", "corpus"):
            if scope == "decks" and not member:
                print(MEMBERLESS.format(label=scope, cmd=cmd).strip())
                continue
            p = annotate.progress(conn, scope)
            print(f"   {p['scope']:<9} {p['done']:>6,}/{p['total']:<7,} "
                  f"({p['pct']:5.1%})  {p['remaining']:,} remaining")
        return 0

    if cmd == "baselines":
        from decksmith import role_budget
        b = role_budget.empirical_baselines(conn)
        if not b:
            print("No precon deck reaches the "
                  f"{role_budget.COVERAGE_GATE:.0%} annotation coverage gate yet.")
            print("Run: annotate.py precons --submit   (needs ANTHROPIC_API_KEY)")
            return 0
        print(f"empirical role baselines from {b['n']}/{b['of']} fully-annotated precons\n")
        print(f"   {'role':<16} {'median':>6} {'mean':>6} {'range':>10}   heuristic")
        for role, (lo, hi, _) in role_budget.TARGETS.items():
            lo2, hi2 = b["range"][role]
            print(f"   {role:<16} {b['median'][role]:>6} {b['mean'][role]:>6}"
                  f" {f'{lo2}-{hi2}':>10}   {lo}-{hi}")
        return 0

    print(__doc__)
    return 1

if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

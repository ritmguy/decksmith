#!/usr/bin/env python3
"""Read mechanics for cards magic.db never saw (decksmith/mechanics_read.py).

  mechanics_read.py estimate              requests and cost: calibration and the real pass
  mechanics_read.py calibrate [--submit]  a sample magic.db DID read, to measure agreement
  mechanics_read.py run [--submit]        every playable card nothing has read yet
  mechanics_read.py collect <batch_id>    fetch a batch into a results file; a
                                          calibration also prints its report
  mechanics_read.py import [<batch_id>]   write a collected RUN into card_mechanic
                                          (no id: every run collected, not imported)

Without --submit nothing is sent: it prints the request count and the cost.
Calibration is never imported; there is no pass mark, Chris decides.
"""
import json
import sqlite3
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from decksmith import db, mechanics_read as R


def _readonly() -> sqlite3.Connection:
    """estimate, calibrate and run without --submit only READ the corpus."""
    return sqlite3.connect(f"file:{db.CORPUS_PATH}?mode=ro", uri=True)


def _show(label: str, rows: list[dict]) -> dict:
    e = R.estimate(rows)
    print(f"\n{label}: {e['cards']:,} cards, {e['requests']} requests at {e['model']}"
          f" (effort {e['effort']}, batch 50%)")
    print(f"   ~{e['in_tokens']:,} in + ~{e['out_tokens']:,} out tokens  ->  ~${e['usd']}")
    print(f"   (output assumed {e['out_per_card']}/card, thinking included; `collect`"
          f" prints the real figure)")
    return e


def _scope_breakdown(conn, rows) -> None:
    """Where the unread cards come from: the snapshot's end is 2026-09-11, and
    what is older than that is what the file never covered at all."""
    ids = [r["oracle_id"] for r in rows]
    if not ids:
        return
    first = {}
    for oid, rel, sc in conn.execute(
            "SELECT oracle_id, MIN(released_at), set_code FROM printing WHERE oracle_id IN"
            " (%s) GROUP BY oracle_id" % ",".join("?" * len(ids)), ids):
        first[oid] = (rel or "", sc or "?")
    after = Counter(sc for rel, sc in first.values() if rel > "2026-09-11")
    before = Counter(sc for rel, sc in first.values() if rel <= "2026-09-11")
    print(f"   first printed after 2026-09-11: {sum(after.values())}"
          f"  ({', '.join(f'{k} {v}' for k, v in after.most_common(6))})")
    print(f"   older, never in magic.db:       {sum(before.values())}"
          f"  ({', '.join(f'{k} {v}' for k, v in before.most_common(6))})")


def _print_report(rep: dict) -> None:
    print(f"\n{rep['cards_read']} of {rep['cards_sent']} cards came back "
          f"({rep['errored_requests']} requests failed); usage ${rep['usage']['usd']}, "
          f"{rep['usage']['out_per_card']} out tokens/card")
    print(f"dropped: {rep['dropped']}")
    for k, v in rep["dropped_detail"].items():
        if v:
            print(f"   {k}: {', '.join(f'{x} x{n}' for x, n in list(v.items())[:12])}")
    print(f"\n{rep['cards']} cards both read; identical (side, subject) sets on "
          f"{rep['exact']} ({rep['exact_share']:.0%})" if rep["cards"] else "\nno overlap")
    f = lambda v: "   -" if v is None else f"{v:.2f}"
    print(f"\n  {'':<16} {'both':>5} {'ours':>5} {'ref':>5} {'recall':>7} {'prec':>6} {'how=':>6}")
    for title, table in (("by side", rep["by_side"]), ("by subject", rep["by_subject"])):
        print(f"  {title}")
        for k, r in list(table.items())[:40]:
            print(f"  {k:<16} {r['both']:>5} {r['ours_only']:>5} {r['ref_only']:>5}"
                  f" {f(r['recall']):>7} {f(r['precision']):>6} {f(r['how_same']):>6}")
    print("\n  ours = only this pass says so; ref = only magic.db does.")
    print("  recall = share of magic.db's facts found; prec = share of ours magic.db has.")
    print(f"  {rep['note']}")


def main(argv):
    cmd = argv[1] if len(argv) > 1 else "estimate"
    submit = "--submit" in argv

    if cmd == "estimate":
        conn = _readonly()
        print("Sampling the calibration set (reads magic.db, ~15s)...")
        _show("calibration", R.calibration_sample(conn))
        rows = R.scope(conn)
        _show("real pass", rows)
        _scope_breakdown(conn, rows)
        return 0

    if cmd in ("calibrate", "run"):
        conn = _readonly()          # submitting writes files, never the corpus
        rows = R.calibration_sample(conn) if cmd == "calibrate" else R.scope(conn)
        e = _show(cmd, rows)
        if cmd == "run":
            _scope_breakdown(conn, rows)
        if not submit:
            print(f"\nwould submit {e['requests']} requests, ~${e['usd']}. Add --submit.")
            return 0
        if not rows:
            print("nothing to read")
            return 0
        pending = R.pending_runs() if cmd == "run" else []
        if pending and "--force" not in argv:
            print(f"REFUSING: {len(pending)} run batch(es) submitted and not imported "
                  f"({', '.join(p.name for p in pending)}).\n  Their cards are not "
                  f"marked read until the import, so this would pay for them twice.\n"
                  f"  collect and import those first, or --force.")
            return 1
        bid = R.submit(rows, "run" if cmd == "run" else "calibrate")
        print(f"submitted batch {bid}\n  mapping: {R.mapping_path(bid)}"
              f"\n  collect with: mechanics_read.py collect {bid}")
        return 0

    if cmd == "collect":
        if len(argv) < 3:
            print("usage: mechanics_read.py collect <batch_id>")
            return 1
        out = R.collect(_readonly(), argv[2])
        if out.get("report"):
            _print_report(out["report"])
            print(f"\nreport: {R.report_path(argv[2])}")
        else:
            print(f"{out['cards_read']} of {out['cards_sent']} cards read, "
                  f"{out['facts_kept']} facts kept, dropped {out['dropped']}, "
                  f"{out['errored_requests']} requests failed; usage ${out['usage']['usd']}")
            print(f"results: {R.results_path(argv[2])}\n  import with: "
                  f"mechanics_read.py import {argv[2]}")
        return 0

    if cmd == "import":
        ids = argv[2:3] or R.collected_runs()
        if not ids:
            print("no collected run waiting to be imported")
            return 0
        conn = db.connect_corpus()
        for bid in ids:
            print(f"{bid}: {json.dumps(R.import_results(conn, bid))}")
        return 0

    print(__doc__)
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))

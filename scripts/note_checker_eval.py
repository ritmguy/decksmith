#!/usr/bin/env python3
"""Pick and trust the note checker by test (plans/game-memory.md D7, D34). PAID.

Runs each checker model over `data/note_checker_set.json`: 16 notes on Chris's
Mono Black Discard games, 8 whose query counts what the sentence means and 8
that don't, each wrong in a way the plan names. A checker must catch the wrong
ones AND pass the right ones; a checker that rejects everything would score
8/8 on the first and is useless. The bar (D34): at least 7 of 8 wrong caught,
at most 1 of 8 right rejected.

Run it on a COPY whose logs were re-read to record format 3, so the board
notes have games to read (`arena add` on the copy, never on live data):

    DECKSMITH_DB_DIR=<copy> .venv/bin/python scripts/note_checker_eval.py \
        --models claude-opus-5,claude-sonnet-5 --out <file.json>

Each call is metered here, not in `llm_usage`: this is a test of the checker,
not a member's use. Cost is printed at the list prices below.
"""
import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from decksmith import advisor, arenagame as AG, db, gamenotes as GN, gamereview as GR  # noqa: E402

SET = Path(__file__).resolve().parent.parent / "data" / "note_checker_set.json"
# Per million tokens, in / out; cache reads at 0.1x and writes at 1.25x input.
PRICES = {"claude-opus-5": (5.0, 25.0), "claude-sonnet-5": (2.0, 10.0),
          "claude-haiku-4-5": (1.0, 5.0)}


def cost(rows: list[dict]) -> float:
    total = 0.0
    for r in rows:
        pin, pout = PRICES.get(r.get("model"), PRICES["claude-opus-5"])
        total += (r.get("input_tokens", 0) * pin + r.get("cache_read", 0) * pin * 0.1
                  + r.get("cache_write", 0) * pin * 1.25 + r.get("output_tokens", 0) * pout) / 1e6
    return total


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", default="claude-opus-5,claude-sonnet-5")
    ap.add_argument("--effort", default="high")
    ap.add_argument("--user", default="chris")
    ap.add_argument("--only", default="", help="comma-separated note ids, for a re-run")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    spec = json.loads(SET.read_text())
    deck, notes = spec["deck"], spec["notes"]
    if a.only:
        keep = set(a.only.split(","))
        notes = [n for n in notes if n["id"] in keep]
    conn = db.connect(a.user, corpus_readonly=True)
    q = GN.open_query(db.connect(a.user, corpus_readonly=True))

    # Inputs are the same for every model: count, rows and records once.
    prepared = []
    for n in notes:
        c = GN.count(q, n["query"], deck, None)
        rows = GN.run(q, n["query"], deck)
        recs = [GR.record_text(AG.game(conn, m, k)) for m, k in GN.evidence(c)]
        prepared.append((n, rows, recs))

    results = {}
    for model in [m.strip() for m in a.models.split(",") if m.strip()]:
        out, spent = [], 0.0
        for n, rows, recs in prepared:
            p = advisor.default_provider(effort=a.effort, model=model)
            t0 = time.monotonic()
            try:
                v = GN.check(p, claim=n["claim"], query=n["query"], rows=rows, records=recs)
            except Exception as e:                       # a failure is a result too
                v = {"accept": None, "reason": f"ERROR: {e}"}
            usage = list(getattr(p, "usage", []) or [])
            c = cost(usage)
            spent += c
            ok = v["accept"] is not None and v["accept"] == n["right"]
            out.append({"id": n["id"], "right": n["right"], "accept": v["accept"],
                        "correct": ok, "reason": v["reason"], "games": len(recs),
                        "seconds": round(time.monotonic() - t0, 1), "usd": round(c, 4),
                        "usage": usage})
            mark = "ok " if ok else "MISS"
            print(f"{model:16} {n['id']:3} {mark} {'accept' if v['accept'] else 'reject' if v['accept'] is False else 'error':6} "
                  f"${c:.3f}  {v['reason'][:110]}", flush=True)
        wrong = [r for r in out if not r["right"]]
        right = [r for r in out if r["right"]]
        caught = sum(1 for r in wrong if r["accept"] is False)
        false_rej = sum(1 for r in right if r["accept"] is False)
        errors = sum(1 for r in out if r["accept"] is None)
        passes = caught >= len(wrong) - 1 and false_rej <= 1 and not errors
        results[model] = {"caught": caught, "of_wrong": len(wrong), "false_rejects": false_rej,
                          "of_right": len(right), "errors": errors, "usd": round(spent, 3),
                          "passes_bar": passes, "notes": out}
        print(f"== {model}: caught {caught}/{len(wrong)} wrong, rejected {false_rej}/{len(right)} right, "
              f"{errors} errors, ${spent:.2f} -> {'PASSES' if passes else 'does not pass'} the D34 bar\n",
              flush=True)
    Path(a.out).write_text(json.dumps(results, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

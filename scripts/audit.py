#!/usr/bin/env python3
"""Audit decks and render their findings.

The renderer is four functions -- one per evidence shape -- not one branch per
finding code. `decksmith/findings.py` does the sorting, and the web view draws
the same four shapes from the same normaliser, so a new finding code appears in
both without either renderer changing.
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from decksmith import db, audit as A, findings as F

ICON = {"error": "\033[31m✗\033[0m", "warn": "\033[33m!\033[0m", "info": "\033[36mi\033[0m"}
DIM, OFF = "\033[2m", "\033[0m"
PAD = "      "
LIMIT = 6                      # a terminal is not a scrollback dump


def _money(item):
    if item["owned"]:
        return "owned"
    return f"${item['price']:.2f}" if item.get("price") else ""


def _card_list(p):
    for it in p["cards"][:LIMIT]:
        bits = [f"{PAD}+ {str(it['name'])[:34]:<34}", f"{_money(it):>8}"]
        if it.get("tag"):
            bits.append(f" [{it['tag']}]")
        print("".join(bits))
        if it.get("detail"):
            print(f"{PAD}    {DIM}{str(it['detail'])[:66]}{OFF}")
    if len(p["cards"]) > LIMIT:
        print(f"{PAD}{DIM}… and {len(p['cards']) - LIMIT} more{OFF}")


def _table(p):
    widths = [max(len(str(c)), *(len(str(r[i])) for r in p["rows"]) if p["rows"] else 0)
              for i, c in enumerate(p["columns"])]
    print(PAD + DIM + "  ".join(f"{c:<{w}}" for c, w in zip(p["columns"], widths)) + OFF)
    for row in p["rows"][:LIMIT]:
        print(PAD + "  ".join(f"{str(v):<{w}}" for v, w in zip(row, widths)))
    if len(p["rows"]) > LIMIT:
        print(f"{PAD}{DIM}… and {len(p['rows']) - LIMIT} more{OFF}")


def _bands(p):
    for b in p["rows"]:
        rng = (f"{b['low']}-{b['high']}" if b["high"] is not None
               else f"≥{b['low']}")
        mark = {"low": "below", "high": "above"}.get(b["status"], "")
        print(f"{PAD}{b['label']:<18} {b['value']:>4}   {DIM}want {rng}{OFF} {mark}")


def _prose(p):
    for b in p["bullets"][:LIMIT]:
        print(f"{PAD}{DIM}· {b}{OFF}")


DRAW = {F.CARD_LIST: _card_list, F.TABLE: _table, F.BANDS: _bands, F.PROSE: _prose}


def render(finding):
    n = F.normalise(finding)
    print(f"  {ICON[n['severity']]} [{n['code']}] {n['claim']}")
    DRAW[n["kind"]](n["payload"])
    if n["payload"].get("note"):
        print(f"{PAD}{DIM}{n['payload']['note']}{OFF}")


def stale() -> int:
    """`decksmith audit --stale`, hourly from cron: re-audit every member's
    decks whose findings came from another engine or predate the last ingest
    (plans/stale-findings.md). Quiet when nothing is stale, so the hourly log
    says only what moved. It writes no `ingest_log` row: one would make every
    run look older than the data, and the next hour would redo them all."""
    failed = 0
    for user in db.users():
        conn = db.connect(user, corpus_readonly=True)
        try:
            got = A.refresh_stale(conn)
        finally:
            conn.close()
        bad = {d: v for d, v in got.items() if v not in ("same", "new")}
        failed += len(bad)
        if got:
            new = sorted(d for d, v in got.items() if v == "new")
            print(f"{user}: {len(got)} stale, {len(new)} with new findings"
                  + (f" ({', '.join(map(str, new))})" if new else "")
                  + "".join(f"; deck {d} {v}" for d, v in bad.items()))
    return 1 if failed else 0


def main():
    if "--stale" in sys.argv[1:]:
        return stale()
    conn = db.connect()

    # PER FORMAT, and cached rather than hoisted. Hoisting one `baselines(conn)`
    # out of this loop is how a Modern deck came to be told its 22 lands were
    # "24 short" of 46: the default format is commander, and the 190 precons
    # are a 100-card singleton yardstick. `baselines()` fixed this internally
    # (see its docstring); passing it a precomputed Commander dict puts the bug
    # straight back, because `audit()` uses `base or baselines(conn, fmt)`.
    seen: dict[str, dict] = {}

    def baseline_for(fmt: str) -> dict:
        if fmt not in seen:
            b = seen[fmt] = A.baselines(conn, fmt)
            print(f"baselines from {b['label']}: "
                  f"lands {b['lands']:.0f} | ramp {b['ramp']:.0f} | "
                  f"sources {b['sources']:.0f} | avgMV {b['avg_mv']:.2f} | "
                  f"salt {b['salt']:.1f}\n")
        return seen[fmt]

    where = "1=1" if len(sys.argv) < 2 else f"d.id={int(sys.argv[1])}"
    for did, name, fmt in conn.execute(
            f"SELECT d.id, d.name, d.format FROM deck d WHERE {where} ORDER BY d.id"):
        base = baseline_for(fmt)
        s = A.deck_stats(conn, did, fmt=fmt)
        print(f"\033[1m{name}\033[0m  ({s['size']} cards)")
        print(f"  lands {s['lands']}  ramp {s['ramp']}  sources {s['sources']}  "
              f"avgMV {s['avg_mv']:.2f}  tutors {s['tutors']}  GC {s['gc']}  "
              f"salt {s['salt']:.1f}  combos {s['combos']}")
        findings = A.audit(conn, did, base)
        run = A.persist(conn, did, findings)
        for f in findings:
            render(f)
        print(f"  {DIM}run {run} · {len(findings)} findings persisted{OFF}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Prompt evaluation against the hand-annotated baseline.

Measures a model run BEFORE paying for 30,658 cards. The honest framing
matters: this scores **agreement with the hand pass**, not correctness. Where
the two disagree, either could be wrong -- disagreements are a review queue,
not an automatic verdict against the model.

The sample is stratified rather than convenient. The 164 cards from the two
imported decks are all Boros and Orzhov, so a run scored only on those would
say nothing about how the prompt handles ramp, mill, or counterspells.
"""
from __future__ import annotations

import json
import random
import sqlite3
from collections import defaultdict
from pathlib import Path

from .annotate import BASELINE_VERSION
from .roles import ROLES

# Cards whose FUNCTION is expressed in wording no pattern catches. These broke
# the rule-based pass, so they are the cases the model actually has to earn.
HARD_CASES = [
    "Justice Strike",          # "deals damage to itself equal to its power"
    "Condemn",                 # "put on the bottom of its owner's library"
    "Stroke of Midnight",      # "destroy target nonland permanent"
    "Fight to the Death",      # conditional mass removal
    "Swords to Plowshares",    # exile, not destroy
    "Enlightened Tutor",       # multi-type tutor
    "Cultivate",               # ramp+fixing, must NOT read as a tutor
    "Sol Ring",                # ramp only, no other role
    "Lightning Greaves",       # protection via shroud
    "Skullclamp",              # card advantage via a drawback
    "Beast Within",            # removal that gives the opponent a body
    "Aetherspouts",            # mass removal phrased as a library effect
]


def baseline_roles(conn: sqlite3.Connection, version: int = BASELINE_VERSION
                   ) -> dict[str, set[str]]:
    """oracle_id -> roles, for every card the hand pass covered."""
    out: dict[str, set[str]] = defaultdict(set)
    for oid, pred in conn.execute(
            "SELECT oracle_id, predicate FROM card_predicate WHERE version=?",
            (version,)):
        if pred != "_annotated":
            out[oid].add(pred)
        else:
            out.setdefault(oid, set())     # annotated with zero roles: a negative
    return dict(out)


PINNED = Path(__file__).resolve().parent.parent / "data" / "eval_set.json"


def build_set(conn: sqlite3.Connection, per_role: int = 5, negatives: int = 20,
              seed: int = 7, rebuild: bool = False) -> list[str]:
    """Stratified oracle_ids: every role represented, plus negatives and the
    known-hard cases.

    PINNED TO DISK on first build. The set is sampled from the baseline, so
    annotating more cards silently changes it -- and a score run would then
    compare against a different set than the one that was actually sent,
    quietly dropping cards and reporting a number for the wrong population.
    Growing the baseline must never invalidate an eval already in flight.
    Pass rebuild=True to deliberately re-draw.
    """
    if PINNED.exists() and not rebuild:
        return json.loads(PINNED.read_text())["oracle_ids"]
    rng = random.Random(seed)
    base = baseline_roles(conn)
    by_role: dict[str, list[str]] = defaultdict(list)
    empties = []
    for oid, roles in base.items():
        if roles:
            for r in roles:
                by_role[r].append(oid)
        else:
            empties.append(oid)

    chosen: set[str] = set()
    for name in HARD_CASES:
        row = conn.execute("SELECT oracle_id FROM card WHERE name=?", (name,)).fetchone()
        if row and row[0] in base:
            chosen.add(row[0])
    for role in ROLES:
        pool = [o for o in by_role.get(role, []) if o not in chosen]
        rng.shuffle(pool)
        chosen.update(pool[:per_role])
    rng.shuffle(empties)
    chosen.update(empties[:negatives])
    out = sorted(chosen)
    PINNED.parent.mkdir(parents=True, exist_ok=True)
    PINNED.write_text(json.dumps(
        {"seed": seed, "per_role": per_role, "negatives": negatives,
         "baseline_version": BASELINE_VERSION, "oracle_ids": out}, indent=0))
    return out


def score(conn: sqlite3.Connection, run_version: int,
          oracle_ids: list[str] | None = None,
          baseline_version: int = BASELINE_VERSION) -> dict:
    """Per-role precision/recall/F1 of `run_version` against the hand baseline."""
    base = baseline_roles(conn, baseline_version)
    run = baseline_roles(conn, run_version)
    ids = [o for o in (oracle_ids or base) if o in run]
    if not ids:
        return {"scored": 0, "error": "no overlap between run and baseline"}

    tp = defaultdict(int); fp = defaultdict(int); fn = defaultdict(int)
    exact = 0
    for oid in ids:
        b, r = base.get(oid, set()), run.get(oid, set())
        if b == r:
            exact += 1
        for role in b & r:
            tp[role] += 1
        for role in r - b:
            fp[role] += 1
        for role in b - r:
            fn[role] += 1

    per_role = {}
    for role in ROLES:
        t, f, m = tp[role], fp[role], fn[role]
        prec = t / (t + f) if t + f else None
        rec = t / (t + m) if t + m else None
        f1 = (2 * prec * rec / (prec + rec)) if prec and rec else None
        per_role[role] = {"tp": t, "fp": f, "fn": m,
                          "precision": prec, "recall": rec, "f1": f1,
                          "support": t + m}
    T, F, M = sum(tp.values()), sum(fp.values()), sum(fn.values())
    micro_p = T / (T + F) if T + F else 0.0
    micro_r = T / (T + M) if T + M else 0.0
    return {"scored": len(ids), "exact_match": exact / len(ids),
            "micro_precision": micro_p, "micro_recall": micro_r,
            "micro_f1": (2 * micro_p * micro_r / (micro_p + micro_r))
                        if micro_p + micro_r else 0.0,
            "per_role": per_role}


def disagreements(conn: sqlite3.Connection, run_version: int,
                  oracle_ids: list[str] | None = None, limit: int = 25) -> list[dict]:
    """Cards where the run and the baseline differ -- the review queue."""
    base = baseline_roles(conn)
    run = baseline_roles(conn, run_version)
    out = []
    for oid in (oracle_ids or base):
        if oid not in run:
            continue
        b, r = base.get(oid, set()), run.get(oid, set())
        if b == r:
            continue
        name = conn.execute("SELECT name FROM card WHERE oracle_id=?", (oid,)).fetchone()
        out.append({"name": name[0] if name else oid,
                    "baseline": sorted(b), "run": sorted(r),
                    "missed": sorted(b - r), "extra": sorted(r - b)})
    return out[:limit]


def compare_runs(conn: sqlite3.Connection, a: int, b: int,
                 oracle_ids: list[str] | None = None) -> dict:
    """Two runs against each other, on the same cards.

    Scoring only against the hand baseline conflates two questions: is the
    model wrong, or was the baseline under-annotated? Comparing runs isolates
    the effect of a single change (effort, prompt wording) from baseline noise.
    """
    ra, rb = baseline_roles(conn, a), baseline_roles(conn, b)
    ids = [o for o in (oracle_ids or set(ra) & set(rb)) if o in ra and o in rb]
    same = sum(1 for o in ids if ra[o] == rb[o])
    only_a = sum(len(ra[o] - rb[o]) for o in ids)
    only_b = sum(len(rb[o] - ra[o]) for o in ids)
    return {"cards": len(ids), "identical": same,
            "agreement": same / len(ids) if ids else 0,
            "roles_only_in_a": only_a, "roles_only_in_b": only_b,
            "total_a": sum(len(ra[o]) for o in ids),
            "total_b": sum(len(rb[o]) for o in ids)}

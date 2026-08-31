"""Role budgets.

A deck is a portfolio across functional roles. This compares a deck's actual
role distribution against a target band.

Targets come from two places and are labelled as such:
  * `empirical`  -- measured from the 190 labelled bracket-2 precons (lands,
    ramp, mana sources). These are facts about real WotC decks.
  * `heuristic`  -- widely-used Commander deckbuilding guidance for roles that
    need semantic annotation. These become empirical once the precon corpus is
    itself annotated, which needs a full LLM run.

Roles are read from LLM annotations (version 2). Any role with no annotation
coverage is reported as unknown rather than as zero -- absence of annotation is
not absence of the role.
"""
from __future__ import annotations

from .annotate import active_version

import sqlite3



# role -> (low, high, source)
TARGETS: dict[str, tuple[int, int, str]] = {
    "ramp":           (8, 12, "heuristic"),
    "card_advantage": (8, 12, "heuristic"),
    "removal_spot":   (6, 10, "heuristic"),
    "removal_mass":   (2, 4,  "heuristic"),
    "protection":     (2, 5,  "heuristic"),
    "recursion":      (2, 5,  "heuristic"),
    "tutor":          (0, 3,  "heuristic"),
}


# A deck only contributes to an empirical baseline if nearly all of its
# nonland cards are annotated. Partial coverage biases every role count DOWNWARD
# (unannotated cards contribute zero), and the bias is not correctable by
# scaling, because the cards you annotate first are staples -- disproportionately
# ramp and removal -- so scaling would overshoot exactly the roles you care about.
COVERAGE_GATE = 0.95


def deck_coverage(conn: sqlite3.Connection, deck_id: int) -> float:
    seen, total = coverage(conn, deck_id)
    return seen / total if total else 0.0


def empirical_baselines(conn: sqlite3.Connection,
                        source: str = "mtgjson_precon") -> dict | None:
    """Median role counts across fully-annotated decks of `source`.

    Returns None when no deck clears COVERAGE_GATE -- an empirical claim needs
    complete decks, not a partial sweep of many.
    """
    import statistics as st
    ids = [r[0] for r in conn.execute("SELECT id FROM deck WHERE source=?", (source,))]
    usable = [i for i in ids if deck_coverage(conn, i) >= COVERAGE_GATE]
    if not usable:
        return None
    per_role: dict[str, list[int]] = {}
    for did in usable:
        counts = role_counts(conn, did)
        for role in TARGETS:
            per_role.setdefault(role, []).append(counts.get(role, 0))
    return {"n": len(usable), "of": len(ids),
            "median": {r: st.median(v) for r, v in per_role.items()},
            "mean": {r: round(st.mean(v), 1) for r, v in per_role.items()},
            "range": {r: (min(v), max(v)) for r, v in per_role.items()}}


def coverage(conn: sqlite3.Connection, deck_id: int) -> tuple[int, int]:
    """(annotated, total) nonland cards -- how much of the deck we can judge."""
    total = conn.execute("""SELECT COUNT(*) FROM deck_card dc JOIN card c USING(oracle_id)
        WHERE dc.deck_id=? AND c.type_line NOT LIKE '%Land%'""", (deck_id,)).fetchone()[0]
    seen = conn.execute("""SELECT COUNT(DISTINCT dc.oracle_id) FROM deck_card dc
        JOIN card c USING(oracle_id)
        WHERE dc.deck_id=? AND c.type_line NOT LIKE '%Land%'
          AND EXISTS(SELECT 1 FROM card_predicate p
                     WHERE p.oracle_id=dc.oracle_id AND p.version=?)""",
        (deck_id, active_version(conn))).fetchone()[0]
    return seen, total


def role_counts(conn: sqlite3.Connection, deck_id: int) -> dict[str, int]:
    return dict(conn.execute("""SELECT p.predicate, COUNT(DISTINCT dc.oracle_id)
        FROM deck_card dc JOIN card_predicate p ON p.oracle_id=dc.oracle_id
        WHERE dc.deck_id=? AND p.version=? AND p.predicate!='_annotated'
        GROUP BY p.predicate""", (deck_id, active_version(conn))).fetchall())


# Minimum fully-annotated decks before empirical targets displace the heuristics.
MIN_N = 8
# Half-width of the acceptable band around the empirical median, as a fraction.
BAND = 0.40


def effective_targets(conn: sqlite3.Connection) -> dict[str, tuple[int, int, str]]:
    """Empirical targets when enough complete decks exist, else the heuristics."""
    emp = empirical_baselines(conn)
    if not emp or emp["n"] < MIN_N:
        return TARGETS
    out = {}
    for role, (lo, hi, _) in TARGETS.items():
        med = emp["median"][role]
        span = max(1.0, med * BAND)
        out[role] = (max(0, int(round(med - span))), int(round(med + span)),
                     f"empirical n={emp['n']}")
    return out


def evaluate(conn: sqlite3.Connection, deck_id: int) -> dict:
    seen, total = coverage(conn, deck_id)
    counts = role_counts(conn, deck_id)
    # Any annotated card contributes; a card annotated with no roles is a real
    # "this card fills no role" signal, not missing data.
    annotated_any = conn.execute("""SELECT COUNT(DISTINCT dc.oracle_id) FROM deck_card dc
        WHERE dc.deck_id=? AND EXISTS(SELECT 1 FROM card_predicate p
            WHERE p.oracle_id=dc.oracle_id AND p.version=?)""",
        (deck_id, active_version(conn))).fetchone()[0]
    rows = []
    for role, (lo, hi, src) in effective_targets(conn).items():
        n = counts.get(role, 0)
        status = "ok" if lo <= n <= hi else ("low" if n < lo else "high")
        rows.append({"role": role, "count": n, "low": lo, "high": hi,
                     "status": status, "source": src})
    return {"coverage": annotated_any, "nonland": total,
            "usable": annotated_any > 0, "rows": rows, "counts": counts}

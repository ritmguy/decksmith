"""Measure LLM annotations against the deterministic rule baseline.

The rule pass (version 1) is precise on syntax -- tutors, extra turns, mass land
denial. Where the two disagree on those, the rules are probably right and the
model needs prompt work. Where the model finds roles the rules cannot express at
all (removal, protection, card advantage), that is the pass earning its cost.
"""
from __future__ import annotations

import sqlite3

RULE_V = 1
BASELINE_V = 2      # the hand pass
# Compare whatever the newest run is against the hand baseline, so a paid API
# run is measured rather than silently trusted.

# Rule predicate -> the LLM role that should agree with it.
OVERLAP = {"tutor_broad": "tutor", "tutor_typed": "tutor"}


def llm_version(conn) -> int:
    from .annotate import active_version
    return active_version(conn)


def counts(conn: sqlite3.Connection, version: int) -> dict[str, int]:
    return dict(conn.execute(
        "SELECT predicate, COUNT(*) FROM card_predicate WHERE version=?"
        " AND predicate!='_annotated' GROUP BY predicate ORDER BY 2 DESC",
        (version,)).fetchall())


def annotated(conn: sqlite3.Connection) -> set[str]:
    """Cards the LLM pass actually covered. Comparing against the whole corpus
    would count rule hits on cards the model never saw."""
    return {r[0] for r in conn.execute(
        "SELECT DISTINCT oracle_id FROM card_predicate WHERE version=?", (llm_version(conn),))}


def agreement(conn: sqlite3.Connection) -> list[tuple]:
    """For each overlapping concept: rule hits, LLM hits, and both -- scoped to
    the cards the LLM pass covered."""
    scope = annotated(conn)
    out = []
    for rule_pred, llm_role in OVERLAP.items():
        r = {x[0] for x in conn.execute(
            "SELECT oracle_id FROM card_predicate WHERE predicate=? AND version=?",
            (rule_pred, RULE_V))} & scope
        l = {x[0] for x in conn.execute(
            "SELECT oracle_id FROM card_predicate WHERE predicate=? AND version=?",
            (llm_role, llm_version(conn)))} & scope
        if not r and not l:
            continue
        out.append((rule_pred, llm_role, len(r), len(l), len(r & l),
                    len(r - l), len(l - r)))
    return out


def report(conn: sqlite3.Connection) -> None:
    rule, llm = counts(conn, RULE_V), counts(conn, llm_version(conn))
    scope = annotated(conn)
    print(f"annotated scope: {len(scope)} cards")
    print(f"rule predicates (v{RULE_V}): {sum(rule.values()):,} corpus-wide, {len(rule)} kinds")
    print(f"llm  predicates (v{llm_version(conn)}): {sum(llm.values()):,} in scope, {len(llm)} kinds")
    if not llm:
        print("\n  No LLM annotations yet. Run: annotate.py decks")
        return

    print("\n-- roles only the LLM can express (the reason for the pass) --")
    for k, v in sorted(llm.items(), key=lambda x: -x[1]):
        if k not in OVERLAP.values():
            print(f"   {k:<20} {v:>6,}")

    print("\n-- agreement on overlapping concepts --")
    print(f"   {'rule':<14} {'llm':<12} {'rule':>6} {'llm':>6} {'both':>6} "
          f"{'rule only':>10} {'llm only':>9}")
    for row in agreement(conn):
        print(f"   {row[0]:<14} {row[1]:<12} {row[2]:>6} {row[3]:>6} {row[4]:>6} "
              f"{row[5]:>10} {row[6]:>9}")

    scope = annotated(conn)
    print(f"\n-- disagreements within the {len(scope)} annotated cards --")
    qs = ",".join("?" * len(scope))
    for (n,) in conn.execute(f"""
        SELECT DISTINCT c.name FROM card c JOIN card_predicate p USING(oracle_id)
        WHERE p.version=? AND p.predicate IN ('tutor_broad','tutor_typed')
          AND c.oracle_id IN ({qs})
          AND NOT EXISTS(SELECT 1 FROM card_predicate q WHERE q.oracle_id=c.oracle_id
                         AND q.version=? AND q.predicate='tutor')""",
        (RULE_V, *scope, llm_version(conn))):
        print(f"     rules say tutor, model does not: {n}")

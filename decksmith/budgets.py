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


def deck_coverage(conn: sqlite3.Connection, deck_id: int, src: str = "") -> float:
    seen, total = coverage(conn, deck_id, src)
    return seen / total if total else 0.0


# Scanning 190 precons costs ~2s, and `evaluate()` needs it for every deck --
# so `audit` paid it once per deck and a single-deck audit spent most of its
# time deriving a corpus-wide constant. Keyed on the annotation version AND the
# predicate row count, so a run that writes annotations invalidates it rather
# than reading a stale baseline (the test suite does exactly that).
_BASELINE_CACHE: dict = {}


def empirical_baselines(conn: sqlite3.Connection,
                        source: str = "mtgjson_precon") -> dict | None:
    """Median role counts across fully-annotated decks of `source`.

    Returns None when no deck clears COVERAGE_GATE -- an empirical claim needs
    complete decks, not a partial sweep of many.
    """
    import statistics as st
    ver = active_version(conn)
    key = (source, ver, conn.execute(
        "SELECT COUNT(*) FROM card_predicate WHERE version=?", (ver,)).fetchone()[0])
    if key in _BASELINE_CACHE:
        return _BASELINE_CACHE[key]
    # corpus.deck -- the precon population, not the user's decks. See db.py.
    ids = [r[0] for r in conn.execute(
        "SELECT id FROM corpus.deck WHERE source=?", (source,))]
    if not ids:
        return None
    # Two grouped queries over the whole precon population, not two queries per
    # deck. At 190 decks against a 85k-row card_predicate the per-deck loop cost
    # ~20s on a cold cache -- which is what every fresh process and every
    # service restart paid before rendering anything.
    marks = ",".join("?" * len(ids))
    cov = {r[0]: (r[1], r[2]) for r in conn.execute(f"""
        SELECT dc.deck_id, COUNT(*),
               COUNT(DISTINCT CASE WHEN EXISTS(
                   SELECT 1 FROM card_predicate p
                   WHERE p.oracle_id=dc.oracle_id AND p.version=?)
                 THEN dc.oracle_id END)
        FROM corpus.deck_card dc JOIN card c USING(oracle_id)
        WHERE dc.deck_id IN ({marks}) AND c.type_line NOT LIKE '%Land%'
        GROUP BY dc.deck_id""", (ver, *ids))}
    usable = [i for i in ids
              if cov.get(i, (0, 0))[0] and cov[i][1] / cov[i][0] >= COVERAGE_GATE]
    if not usable:
        return None
    umarks = ",".join("?" * len(usable))
    tally: dict[int, dict[str, int]] = {i: {} for i in usable}
    for did, role, n in conn.execute(f"""
            SELECT dc.deck_id, p.predicate, COUNT(DISTINCT dc.oracle_id)
            FROM corpus.deck_card dc
            JOIN card_predicate p ON p.oracle_id=dc.oracle_id
            WHERE dc.deck_id IN ({umarks}) AND p.version=? AND p.predicate!='_annotated'
            GROUP BY dc.deck_id, p.predicate""", (*usable, ver)):
        tally[did][role] = n
    per_role: dict[str, list[int]] = {}
    for did in usable:
        for role in TARGETS:
            per_role.setdefault(role, []).append(tally[did].get(role, 0))
    out = {"n": len(usable), "of": len(ids),
           "median": {r: st.median(v) for r, v in per_role.items()},
            "mean": {r: round(st.mean(v), 1) for r, v in per_role.items()},
            "range": {r: (min(v), max(v)) for r, v in per_role.items()},
            # kept so bands can be percentiles of the real shape rather than a
            # fraction of the median, which says nothing about spread
            "dist": {r: sorted(v) for r, v in per_role.items()}}
    _BASELINE_CACHE[key] = out
    return out


def coverage(conn: sqlite3.Connection, deck_id: int, src: str = "") -> tuple[int, int]:
    """(annotated, total) nonland cards -- how much of the deck we can judge.

    `src` selects the database: "" for the user's decks, "corpus." for precons.
    """
    total = conn.execute(f"""SELECT COUNT(*) FROM {src}deck_card dc JOIN card c USING(oracle_id)
        WHERE dc.deck_id=? AND c.type_line NOT LIKE '%Land%'""", (deck_id,)).fetchone()[0]
    seen = conn.execute(f"""SELECT COUNT(DISTINCT dc.oracle_id) FROM {src}deck_card dc
        JOIN card c USING(oracle_id)
        WHERE dc.deck_id=? AND c.type_line NOT LIKE '%Land%'
          AND EXISTS(SELECT 1 FROM card_predicate p
                     WHERE p.oracle_id=dc.oracle_id AND p.version=?)""",
        (deck_id, active_version(conn))).fetchone()[0]
    return seen, total


def role_counts(conn: sqlite3.Connection, deck_id: int, src: str = "") -> dict[str, int]:
    return dict(conn.execute(f"""SELECT p.predicate, COUNT(DISTINCT dc.oracle_id)
        FROM {src}deck_card dc JOIN card_predicate p ON p.oracle_id=dc.oracle_id
        WHERE dc.deck_id=? AND p.version=? AND p.predicate!='_annotated'
        GROUP BY p.predicate""", (deck_id, active_version(conn))).fetchall())


# Minimum fully-annotated decks before empirical targets displace the heuristics.
MIN_N = 8

# Bands are PERCENTILES of the observed distribution, not a fixed fraction of
# the median.
#
# The old rule was `median * 0.40`, which is proportional to the median and so
# says nothing about spread. It was absurdly narrow for low-median,
# high-variance roles and generous for high-median ones -- measured against the
# very 190 decks it was derived from, `protection` (median 3, range 0-14) got a
# 2-4 band that excluded 56% of them, while `removal_spot` passed 86%. A band
# centred on a population's own median that rejects half of it is not measuring
# anything. Percentiles follow the actual shape: every role now brackets a
# consistent 64-88%.
BAND_LO, BAND_HI = 0.20, 0.80


def percentile(values: list[float], p: float) -> float:
    """Linear-interpolated percentile. `statistics.quantiles` needs n>=2 and
    returns fixed cut points; this has to work on any n and any p."""
    if not values:
        return 0.0
    v = sorted(values)
    if len(v) == 1:
        return float(v[0])
    k = (len(v) - 1) * p
    f = int(k)
    c = min(f + 1, len(v) - 1)
    return v[f] + (v[c] - v[f]) * (k - f)


def effective_targets(conn: sqlite3.Connection) -> dict[str, tuple[int, int, str]]:
    """Empirical bands when enough complete decks exist, else the heuristics.

    These are DESCRIPTIVE: they say where a deck sits against 190 WotC precons,
    which are bracket 2 by definition. They are not a specification for a good
    deck, and `audit` words them that way deliberately -- `tutor` p20-p80 is
    0-1 because precons avoid tutors, not because running three is a fault.
    """
    emp = empirical_baselines(conn)
    if not emp or emp["n"] < MIN_N:
        return TARGETS
    dist = emp.get("dist") or {}
    out = {}
    for role in TARGETS:
        v = dist.get(role)
        if not v:                      # no distribution kept: fall back
            out[role] = TARGETS[role]
            continue
        out[role] = (max(0, int(round(percentile(v, BAND_LO)))),
                     int(round(percentile(v, BAND_HI))),
                     f"precon p{BAND_LO*100:.0f}-p{BAND_HI*100:.0f}, n={emp['n']}")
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

"""Role budget BANDS -- how the acceptable range is derived from the corpus.

The band rule was `median * 0.40`, which is proportional to the median and so
encodes nothing about spread. Measured against the 190 decks it came from it
rejected 56% of them for `protection` and 14% for `removal_spot`. These tests
pin the property that failure violated: a band derived from a population must
describe that population.
"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from decksmith import db, role_budget

# This file now contains a test that WRITES a card_predicate row and deletes it
# again; refuse to do that to the real corpus if conftest ever stops isolating.
assert "decksmith-test-" in str(db.CORPUS_PATH), (
    f"refusing to run against {db.CORPUS_PATH} -- conftest did not isolate the DB")


def _dist(conn):
    """The distribution the bands are ACTUALLY derived from.

    This read the precons unconditionally, which silently became the wrong
    population when the Commander bands moved to the 812-deck player sample:
    every property here compares a band against its own population, so reading
    a different one turns "does this band describe its population" into a
    question about two unrelated things.
    """
    emp = role_budget.empirical_baselines(conn, role_budget.ROLE_SOURCE)
    if not emp or emp["n"] < role_budget.MIN_N:
        emp = role_budget.empirical_baselines(conn)
    assert emp, "no deck in either population clears the coverage gate"
    return emp


def test_percentile_interpolates_and_survives_degenerate_input():
    assert role_budget.percentile([], 0.5) == 0.0
    assert role_budget.percentile([7], 0.2) == 7.0
    assert role_budget.percentile([0, 10], 0.5) == 5.0
    assert role_budget.percentile([0, 1, 2, 3, 4], 0.0) == 0
    assert role_budget.percentile([0, 1, 2, 3, 4], 1.0) == 4
    assert role_budget.percentile([5, 5, 5], 0.8) == 5


def test_percentile_is_monotonic():
    v = [0, 1, 1, 2, 3, 5, 8, 13, 21]
    got = [role_budget.percentile(v, p / 10) for p in range(11)]
    assert got == sorted(got)


def test_every_band_brackets_most_of_the_population_it_came_from():
    """THE regression. `protection` passed 44% under the old rule -- a band
    centred on a population's own median that rejects over half of it is not
    measuring anything."""
    conn = db.connect()
    dist = _dist(conn)["dist"]
    for role, (lo, hi, _) in role_budget.effective_targets(conn).items():
        v = dist[role]
        inside = sum(1 for x in v if lo <= x <= hi) / len(v)
        assert inside >= 0.60, f"{role}: band {lo}-{hi} holds only {inside:.0%}"


def test_bands_are_consistent_across_roles():
    """The old rule ranged from 44% to 86% coverage depending only on how big
    the median happened to be. Percentiles should not vary by that much."""
    conn = db.connect()
    dist = _dist(conn)["dist"]
    cov = []
    for role, (lo, hi, _) in role_budget.effective_targets(conn).items():
        v = dist[role]
        cov.append(sum(1 for x in v if lo <= x <= hi) / len(v))
    assert max(cov) - min(cov) <= 0.30, f"coverage spread {min(cov):.0%}-{max(cov):.0%}"


def test_band_brackets_the_median():
    conn = db.connect()
    emp = _dist(conn)
    for role, (lo, hi, _) in role_budget.effective_targets(conn).items():
        assert lo <= emp["median"][role] <= hi, role


def test_bands_are_labelled_as_a_share_of_a_named_population():
    """The source string is load-bearing: `audit` prints it verbatim, and the
    whole point is that this is where some population SITS, not what a good
    deck needs. It must name which one -- the bands moved from 190 precons to
    812 player decks, and a claim that still said "precon" would be a lie of
    exactly the kind this file exists to catch.

    And it must say so in the reader's language. "player decks p20-p80,
    n=812" was the literal string on the deck page; the readers are Magic
    players, and "p20" is statistics notation, "n=" a lab notebook."""
    import re
    conn = db.connect()
    for role, (lo, hi, src) in role_budget.effective_targets(conn).items():
        assert src.startswith("the middle 60% of "), (role, src)
        assert ("player decks" in src) or ("precons" in src), (role, src)
        assert re.search(r"\d", src), (role, src)
        for notation in ("p20", "p80", "n="):
            assert notation not in src, (role, src)


def test_low_median_roles_get_a_band_wider_than_the_old_fixed_fraction():
    """`protection` has median 3 and range 0-14. Median*0.40 gave 2-4."""
    conn = db.connect()
    lo, hi, _ = role_budget.effective_targets(conn)["protection"]
    assert (hi - lo) > 2, f"protection band {lo}-{hi} is still median-proportional"


def test_heuristics_are_the_fallback_when_the_corpus_is_too_small():
    conn = db.connect()
    assert role_budget.MIN_N > 0
    for role, (lo, hi, src) in role_budget.TARGETS.items():
        assert src == "heuristic" and lo <= hi


def test_an_annotated_land_never_reaches_a_role_count():
    """The trigger `role_counts`' own docstring predicted.

    Its two branches were separate statements and only the `copies` one
    excluded lands, so the `copies=False` numerator counted them while
    `coverage()` -- its own denominator -- did not. Nothing showed, because the
    annotation pipeline never annotates a land, so there was no land to count.
    This manufactures one: annotate a land the deck actually plays, and both
    branches must still ignore it. Without the fix the distinct-count branch
    gains a role the copies branch does not, from the same deck.
    """
    conn = db.connect()
    ver = role_budget.active_version(conn)
    land = conn.execute(
        """SELECT c.oracle_id, c.name FROM deck_card dc
           JOIN card c ON c.oracle_id = dc.oracle_id
           WHERE dc.deck_id = 196 AND c.type_line LIKE '%Land%'
             AND NOT EXISTS(SELECT 1 FROM card_predicate p
                            WHERE p.oracle_id = c.oracle_id AND p.version = ?)
           LIMIT 1""", (ver,)).fetchone()
    if not land:
        import pytest
        pytest.skip("no un-annotated land in deck 196 to borrow")
    oid, name = land

    before_distinct = role_budget.role_counts(conn, 196)
    before_copies = role_budget.role_counts(conn, 196, copies=True, zone="main")
    try:
        conn.execute("""INSERT INTO card_predicate
                        (oracle_id, predicate, role, source, version)
                        VALUES (?,?,?,?,?)""",
                     (oid, "ramp", "is", "manual", ver))
        conn.commit()
        assert role_budget.role_counts(conn, 196) == before_distinct, (
            f"{name} is a land and moved the distinct-card role count")
        assert role_budget.role_counts(conn, 196, copies=True, zone="main") == before_copies, (
            f"{name} is a land and moved the copies role count")
    finally:
        conn.execute("DELETE FROM card_predicate WHERE oracle_id=? AND version=? "
                     "AND predicate='ramp' AND source='manual'", (oid, ver))
        conn.commit()

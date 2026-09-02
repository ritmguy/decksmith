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
from decksmith import budgets, db


def _dist(conn):
    """The distribution the bands are ACTUALLY derived from.

    This read the precons unconditionally, which silently became the wrong
    population when the Commander bands moved to the 812-deck player sample:
    every property here compares a band against its own population, so reading
    a different one turns "does this band describe its population" into a
    question about two unrelated things.
    """
    emp = budgets.empirical_baselines(conn, budgets.ROLE_SOURCE)
    if not emp or emp["n"] < budgets.MIN_N:
        emp = budgets.empirical_baselines(conn)
    assert emp, "no deck in either population clears the coverage gate"
    return emp


def test_percentile_interpolates_and_survives_degenerate_input():
    assert budgets.percentile([], 0.5) == 0.0
    assert budgets.percentile([7], 0.2) == 7.0
    assert budgets.percentile([0, 10], 0.5) == 5.0
    assert budgets.percentile([0, 1, 2, 3, 4], 0.0) == 0
    assert budgets.percentile([0, 1, 2, 3, 4], 1.0) == 4
    assert budgets.percentile([5, 5, 5], 0.8) == 5


def test_percentile_is_monotonic():
    v = [0, 1, 1, 2, 3, 5, 8, 13, 21]
    got = [budgets.percentile(v, p / 10) for p in range(11)]
    assert got == sorted(got)


def test_every_band_brackets_most_of_the_population_it_came_from():
    """THE regression. `protection` passed 44% under the old rule -- a band
    centred on a population's own median that rejects over half of it is not
    measuring anything."""
    conn = db.connect()
    dist = _dist(conn)["dist"]
    for role, (lo, hi, _) in budgets.effective_targets(conn).items():
        v = dist[role]
        inside = sum(1 for x in v if lo <= x <= hi) / len(v)
        assert inside >= 0.60, f"{role}: band {lo}-{hi} holds only {inside:.0%}"


def test_bands_are_consistent_across_roles():
    """The old rule ranged from 44% to 86% coverage depending only on how big
    the median happened to be. Percentiles should not vary by that much."""
    conn = db.connect()
    dist = _dist(conn)["dist"]
    cov = []
    for role, (lo, hi, _) in budgets.effective_targets(conn).items():
        v = dist[role]
        cov.append(sum(1 for x in v if lo <= x <= hi) / len(v))
    assert max(cov) - min(cov) <= 0.30, f"coverage spread {min(cov):.0%}-{max(cov):.0%}"


def test_band_brackets_the_median():
    conn = db.connect()
    emp = _dist(conn)
    for role, (lo, hi, _) in budgets.effective_targets(conn).items():
        assert lo <= emp["median"][role] <= hi, role


def test_bands_are_labelled_as_percentiles_of_a_named_population():
    """The source string is load-bearing: `audit` prints it verbatim, and the
    whole point is that this is where some population SITS, not what a good
    deck needs. It must name which one -- the bands moved from 190 precons to
    812 player decks, and a claim that still said "precon" would be a lie of
    exactly the kind this file exists to catch."""
    conn = db.connect()
    for role, (lo, hi, src) in budgets.effective_targets(conn).items():
        assert "p20-p80" in src, (role, src)
        assert ("player decks" in src) or ("precon" in src), (role, src)
        assert "n=" in src, (role, src)


def test_low_median_roles_get_a_band_wider_than_the_old_fixed_fraction():
    """`protection` has median 3 and range 0-14. Median*0.40 gave 2-4."""
    conn = db.connect()
    lo, hi, _ = budgets.effective_targets(conn)["protection"]
    assert (hi - lo) > 2, f"protection band {lo}-{hi} is still median-proportional"


def test_heuristics_are_the_fallback_when_the_corpus_is_too_small():
    conn = db.connect()
    assert budgets.MIN_N > 0
    for role, (lo, hi, src) in budgets.TARGETS.items():
        assert src == "heuristic" and lo <= hi

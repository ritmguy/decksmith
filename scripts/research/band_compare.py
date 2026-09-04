"""Precon bands vs player bands, with confidence intervals. RESEARCH.

The handoff's n=56 pilot showed every role band widening, and said the honest
thing: "some of the widening is certainly sampling error". This answers that
directly -- bootstrap p20/p80 on both populations and report which differences
survive.

Both distributions come from `role_budget.empirical_baselines(source=...)`, the
same function the app uses, so nothing here can measure a band the app would
not produce.
"""
import random, statistics as st, sys
sys.path.insert(0, "/home/chris/Projects/decksmith")
from decksmith import db, role_budget

B = 2000
random.seed(20260902)          # a bootstrap you cannot reproduce is an anecdote


def ci(vals, p, b=B):
    """95% CI for a percentile, by resampling with replacement."""
    n = len(vals)
    draws = sorted(role_budget.percentile([vals[random.randrange(n)] for _ in range(n)], p)
                   for _ in range(b))
    return draws[int(.025 * b)], draws[int(.975 * b)]


def main():
    conn = db.connect()
    pre = role_budget.empirical_baselines(conn, "mtgjson_precon")
    ply = role_budget.empirical_baselines(conn, "archidekt")
    if not ply:
        print("no archidekt decks clear the coverage gate yet"); return 1
    print(f"  precons n={pre['n']} of {pre['of']}   players n={ply['n']} of {ply['of']}")
    print()
    print("  %-16s %-18s %-18s %s" % ("role", "precon p20-p80", "player p20-p80", "verdict"))
    verdicts = {}
    for role in role_budget.TARGETS:
        a, b = pre["dist"][role], ply["dist"][role]
        alo, ahi = role_budget.percentile(a, .20), role_budget.percentile(a, .80)
        blo, bhi = role_budget.percentile(b, .20), role_budget.percentile(b, .80)
        blo_ci, bhi_ci = ci(b, .20), ci(b, .80)
        # A difference is real when the precon edge sits OUTSIDE the player
        # edge's 95% interval. Two edges, so a role can differ at one end only.
        lo_real = not (blo_ci[0] <= alo <= blo_ci[1])
        hi_real = not (bhi_ci[0] <= ahi <= bhi_ci[1])
        v = ("both edges" if lo_real and hi_real else
             "upper only" if hi_real else "lower only" if lo_real else "NOT distinguishable")
        verdicts[role] = v
        print("  %-16s %-18s %-18s %s" % (
            role, "%g-%g" % (alo, ahi),
            "%g-%g  [%g-%g / %g-%g]" % (blo, bhi, *blo_ci, *bhi_ci), v))
    print()
    print("  medians, both populations:")
    print("  %-16s %10s %10s %8s" % ("role", "precon", "player", "delta"))
    for role in role_budget.TARGETS:
        ma, mb = st.median(pre["dist"][role]), st.median(ply["dist"][role])
        print("  %-16s %10.1f %10.1f %+8.1f" % (role, ma, mb, mb - ma))
    return 0


raise SystemExit(main())

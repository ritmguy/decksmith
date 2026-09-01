"""The eval harness decides whether to spend $28.61, so its arithmetic is
verified against synthetic runs with known answers."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from decksmith import db, evaluate

FAKE = 99          # a scratch version, never a real run


def _seed(conn, answers: dict[str, list[str]]):
    conn.execute("DELETE FROM card_predicate WHERE version=?", (FAKE,))
    rows = []
    for oid, roles in answers.items():
        rows.append((oid, "_annotated", "meta", None, 1.0, "test", FAKE))
        for r in roles:
            rows.append((oid, r, "is", None, 1.0, "test", FAKE))
    conn.executemany("""INSERT OR REPLACE INTO card_predicate
        (oracle_id, predicate, role, value, confidence, source, version)
        VALUES (?,?,?,?,?,?,?)""", rows)
    conn.commit()


def test_perfect_run_scores_one():
    conn = db.connect()
    base = evaluate.baseline_roles(conn)
    ids = evaluate.build_set(conn)[:40]
    _seed(conn, {o: sorted(base.get(o, set())) for o in ids})
    sc = evaluate.score(conn, FAKE, ids)
    assert sc["exact_match"] == 1.0
    assert sc["micro_precision"] == 1.0 and sc["micro_recall"] == 1.0
    assert not evaluate.disagreements(conn, FAKE, ids)


def test_missing_a_role_costs_recall_not_precision():
    conn = db.connect()
    base = evaluate.baseline_roles(conn)
    ids = [o for o in evaluate.build_set(conn) if base.get(o)][:20]
    # drop exactly one role from each card
    _seed(conn, {o: sorted(base[o])[1:] for o in ids})
    sc = evaluate.score(conn, FAKE, ids)
    assert sc["micro_precision"] == 1.0, "no false positives were introduced"
    assert sc["micro_recall"] < 1.0
    assert sc["exact_match"] == 0.0


def test_inventing_a_role_costs_precision_not_recall():
    conn = db.connect()
    base = evaluate.baseline_roles(conn)
    ids = [o for o in evaluate.build_set(conn) if base.get(o)][:20]
    _seed(conn, {o: sorted(base[o] | {"stax"}) for o in ids})
    sc = evaluate.score(conn, FAKE, ids)
    assert sc["micro_recall"] == 1.0, "nothing was dropped"
    assert sc["micro_precision"] < 1.0


def test_negatives_are_scored():
    """A card the baseline gave zero roles must count as an exact match when
    the run also gives it zero -- otherwise negatives are invisible."""
    conn = db.connect()
    base = evaluate.baseline_roles(conn)
    empties = [o for o, r in base.items() if not r][:10]
    assert empties, "baseline has no negatives"
    _seed(conn, {o: [] for o in empties})
    sc = evaluate.score(conn, FAKE, empties)
    assert sc["exact_match"] == 1.0


# Roles added AFTER the set was pinned cannot appear in it -- the pin is drawn
# once and deliberately never re-drawn (see evaluate.build_set). `neutralise`
# was added in the 2026-09-01 taxonomy extension and none of its 35 cards fell
# in the 301. That is a property of pinning, not a defect: the alternative is
# re-drawing, which would break comparability with every prior run.
#
# The consequence is real and worth stating: THE EVAL CANNOT SCORE THESE ROLES.
# They are measured only by the corpus run, or by a future re-draw.
# NOT the same set as `roles.ADDED_AFTER_BASELINE`, and merging them broke this
# test. Two populations, two exemptions: this one is about the 301-card PIN
# (neutralise has no cards in the draw), while ADDED_AFTER_BASELINE is about the
# 5,889-card hand baseline (which never ruled on theft either, though theft does
# have 2 cards in the pin).
ROLES_ADDED_AFTER_THE_PIN = {"neutralise"}


def test_eval_set_is_stratified_and_stable():
    conn = db.connect()
    a, b = evaluate.build_set(conn), evaluate.build_set(conn)
    assert a == b, "same seed must give the same set"
    base = evaluate.baseline_roles(conn)
    covered = {r for o in a for r in base.get(o, set())}
    from decksmith.roles import ROLES
    missing = set(ROLES) - covered - ROLES_ADDED_AFTER_THE_PIN
    assert not missing, f"roles absent from eval set: {missing}"
    assert sum(1 for o in a if not base.get(o)) >= 10, "too few negatives"


def test_roles_added_after_the_pin_are_declared_not_silently_unscored():
    """If a post-pin role later turns up in the set, stop excusing it -- and if a
    NEW role is added without being declared, this fails loudly rather than
    letting it go unmeasured."""
    conn = db.connect()
    base = evaluate.baseline_roles(conn)
    covered = {r for o in evaluate.build_set(conn) for r in base.get(o, set())}
    from decksmith.roles import ROLES
    stale = ROLES_ADDED_AFTER_THE_PIN & covered
    assert not stale, f"now covered by the pin; remove from the exemption: {stale}"
    assert ROLES_ADDED_AFTER_THE_PIN <= set(ROLES), "exemption names an unknown role"


def test_hard_cases_are_included():
    """The cards that defeated the regex pass are the ones the prompt must earn."""
    conn = db.connect()
    ids = set(evaluate.build_set(conn))
    for name in ("Justice Strike", "Condemn", "Swords to Plowshares", "Sol Ring"):
        row = conn.execute("SELECT oracle_id FROM card WHERE name=?", (name,)).fetchone()
        if row:
            assert row[0] in ids, f"{name} missing from eval set"


def teardown_module(module):
    conn = db.connect()
    conn.execute("DELETE FROM card_predicate WHERE version=?", (FAKE,))
    conn.commit()


def test_eval_set_survives_baseline_growth():
    """Annotating more cards must not silently re-draw a set that is already
    in flight -- scoring would then report a number for a different population."""
    conn = db.connect()
    before = evaluate.build_set(conn)
    _seed(conn, {o: ["ramp"] for o in list(evaluate.baseline_roles(conn))[:5]})
    assert evaluate.build_set(conn) == before
    conn.execute("DELETE FROM card_predicate WHERE version=?", (FAKE,))
    conn.commit()

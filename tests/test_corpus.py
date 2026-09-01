"""The corpus QA view.

This is the page that judges the annotations, so the thing that must not break
is its honesty: a score that is not a fact has to be reported as not-a-fact.
`theft` reads P 0.17 against the baseline and that number means "unmeasured",
not "wrong" -- showing it as a failing role would send someone off to fix a
role that is fine.
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from decksmith import corpus as C, db  # noqa: E402
from decksmith.roles import ADDED_AFTER_BASELINE, ROLES  # noqa: E402

assert "decksmith-test-" in str(db.CORPUS_PATH), (
    f"refusing to run against {db.CORPUS_PATH} -- conftest did not isolate the DB")


def test_summary_covers_every_role():
    s = C.role_summary(db.connect())
    assert {r["role"] for r in s["roles"]} == set(ROLES)
    assert s["cards"] > 0


def test_roles_the_baseline_predates_are_reported_unscored():
    """Not as failing. Every card such a role tags is a false positive by
    construction, so its precision is an artifact of when the role was added."""
    rows = {r["role"]: r for r in C.role_summary(db.connect())["roles"]}
    for role in ADDED_AFTER_BASELINE:
        assert rows[role]["post_baseline"] is True, role
        assert rows[role]["scored"] is False, (
            f"{role} predates the baseline; its score is not a fact")


def test_a_thin_support_is_not_reported_as_a_score():
    for r in C.role_summary(db.connect())["roles"]:
        if r["scored"]:
            assert r["support"] >= 25, r


def test_disputed_view_only_shows_cards_the_baseline_actually_judged():
    """A false positive means the hand pass SAW the card and said no. Counting
    cards it never looked at would make every role look terrible."""
    conn = db.connect()
    from decksmith.annotate import BASELINE_VERSION, SEEN
    judged = {r[0] for r in conn.execute(
        "SELECT oracle_id FROM card_predicate WHERE version=? AND predicate=?",
        (BASELINE_VERSION, SEEN))}
    d = C.cards(conn, "sac_outlet", view="fp", limit=40)
    assert d["cards"], "no disputed cards to check"
    for c in d["cards"]:
        assert c["oracle_id"] in judged, f"{c['name']} was never judged by hand"


def test_missed_view_is_the_other_direction():
    conn = db.connect()
    fp = {c["oracle_id"] for c in C.cards(conn, "sac_outlet", view="fp", limit=200)["cards"]}
    fn = {c["oracle_id"] for c in C.cards(conn, "sac_outlet", view="fn", limit=200)["cards"]}
    assert not (fp & fn), "a card cannot be both disputed and missed"


def test_disputed_count_matches_the_summary():
    """The role list and the drill-down must not disagree about the same number."""
    conn = db.connect()
    row = next(r for r in C.role_summary(conn)["roles"] if r["role"] == "sac_outlet")
    assert C.cards(conn, "sac_outlet", view="fp", limit=1)["total"] == row["fp"]
    assert C.cards(conn, "sac_outlet", view="fn", limit=1)["total"] == row["fn"]


def test_text_filter_narrows_and_still_matches_the_role():
    conn = db.connect()
    wide = C.cards(conn, "sac_outlet", limit=1)["total"]
    narrow = C.cards(conn, "sac_outlet", q="sacrifice this creature", limit=1)["total"]
    assert 0 < narrow < wide


def test_unknown_role_is_refused():
    with pytest.raises(ValueError):
        C.cards(db.connect(), "not_a_role")


def test_paging_does_not_repeat_or_skip():
    conn = db.connect()
    a = C.cards(conn, "counterspell", limit=10, offset=0)["cards"]
    b = C.cards(conn, "counterspell", limit=10, offset=10)["cards"]
    assert len(a) == 10 and len(b) == 10
    assert not ({c["oracle_id"] for c in a} & {c["oracle_id"] for c in b})

"""Verify the annotation pipeline without touching the network.

Everything except the HTTP call is exercised: request construction, schema
validity, response parsing, and the card_predicate write. When a real key is
added, only auth and the model response remain unproven.
"""
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from decksmith import annotate, db

# conftest.py redirects DECKSMITH_DB to a throwaway copy; this test deletes
# rows, so assert the redirect actually took before touching anything.
assert "decksmith-test-" in str(db.DB_PATH), (
    f"refusing to run against {db.DB_PATH} -- conftest did not isolate the DB")
from decksmith.roles import ROLES, SCHEMA


def test_request_shape():
    conn = db.connect()
    rows = annotate.fetch_cards(conn, "name IN ('Swords to Plowshares','Sol Ring')")
    assert len(rows) == 2
    p = annotate._params(rows)
    assert p["model"] == annotate.MODEL
    assert p["output_config"]["format"]["type"] == "json_schema"
    assert p["output_config"]["format"]["schema"] == SCHEMA
    assert p["output_config"]["effort"] == "low"
    assert "Swords to Plowshares" in p["messages"][0]["content"]
    json.dumps(p)                      # must be wire-serialisable
    print("  request shape OK")


def test_schema_enum_matches_roles():
    enum = SCHEMA["properties"]["cards"]["items"]["properties"]["roles"]["items"]["enum"]
    assert set(enum) == set(ROLES), "schema enum drifted from ROLES"
    print(f"  schema enum matches {len(ROLES)} roles")


def test_store_roundtrip():
    conn = db.connect()
    rows = annotate.fetch_cards(conn, "name = 'Swords to Plowshares'")
    fake = {"cards": [{"index": 0, "roles": ["removal_spot", "removal_flexible"],
                       "note": "exiles a creature"}]}
    n = annotate._store(conn, rows, fake)
    assert n == 2, n                    # the _annotated marker is not a role
    got = {r[0] for r in conn.execute(
        "SELECT predicate FROM card_predicate WHERE oracle_id=? AND version=?",
        (rows[0]["oracle_id"], annotate.VERSION))}
    assert got == {"removal_spot", "removal_flexible", annotate.SEEN}, got
    conn.execute("DELETE FROM card_predicate WHERE version=?", (annotate.VERSION,))
    conn.commit()
    print("  store roundtrip OK")


def test_no_role_card_is_still_marked_seen():
    """A card that fills no role must be distinguishable from an unseen card,
    or coverage silently undercounts and the baseline gate never opens."""
    conn = db.connect()
    rows = annotate.fetch_cards(conn, "name = 'Mountain'")
    assert annotate._store(conn, rows, {"cards": [{"index": 0, "roles": [], "note": "land"}]}) == 0
    got = {r[0] for r in conn.execute(
        "SELECT predicate FROM card_predicate WHERE oracle_id=? AND version=?",
        (rows[0]["oracle_id"], annotate.VERSION))}
    assert got == {annotate.SEEN}, got
    print("  no-role card still marked seen")


def test_out_of_range_index_ignored():
    conn = db.connect()
    rows = annotate.fetch_cards(conn, "name = 'Sol Ring'")
    assert annotate._store(conn, rows, {"cards": [{"index": 99, "roles": ["ramp"], "note": "x"}]}) == 0
    print("  malformed index rejected")


if __name__ == "__main__":
    for fn in (test_request_shape, test_schema_enum_matches_roles,
               test_store_roundtrip, test_no_role_card_is_still_marked_seen,
               test_out_of_range_index_ignored):
        fn()
    print("\nannotation pipeline verified — only the API call itself is unproven")


def test_missing_card_does_not_shift_later_indices():
    """A dropped entry must not slide every later index onto the wrong card.
    Filtering the batch list is how that happens, so None is the placeholder."""
    conn = db.connect()
    rows = annotate.fetch_cards(conn, "name IN ('Sol Ring','Lightning Bolt')")
    assert len(rows) == 2
    batch = [None, rows[1]]                    # index 0 no longer in the corpus
    n = annotate._store(conn, batch, {"cards": [
        {"index": 0, "roles": ["ramp"], "note": "should be discarded"},
        {"index": 1, "roles": ["removal_spot"], "note": "belongs to index 1"},
    ]})
    assert n == 1, n
    got = {r[0] for r in conn.execute(
        "SELECT predicate FROM card_predicate WHERE oracle_id=? AND version=?",
        (rows[1]["oracle_id"], annotate.VERSION))}
    assert "removal_spot" in got and "ramp" not in got, got
    conn.execute("DELETE FROM card_predicate WHERE version=?", (annotate.VERSION,))
    conn.commit()
    print("  index alignment survives a missing card")


def test_new_runs_do_not_collide_with_the_baseline():
    """card_predicate's PK includes version. A paid API run sharing version 2
    would silently overwrite the hand baseline it must be measured against."""
    assert annotate.VERSION > annotate.BASELINE_VERSION
    assert annotate.BASELINE_VERSION > annotate.RULE_VERSION


def test_consumers_follow_the_active_version():
    conn = db.connect()
    assert annotate.active_version(conn) >= annotate.BASELINE_VERSION

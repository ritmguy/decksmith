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
assert "decksmith-test-" in str(db.CORPUS_PATH), (
    f"refusing to run against {db.CORPUS_PATH} -- conftest did not isolate the DB")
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


def test_rerunning_a_version_unions_roles_rather_than_replacing():
    """Why the corpus submit refuses an occupied version.

    `_store` is INSERT OR REPLACE on (oracle_id, predicate, role, version) and
    never DELETEs, so a second run at the same version cannot take a role away
    -- the card ends up with the union of both runs. Submitting a corpus run at
    an eval's version would silently corrupt the 301-card pin it is measured
    against, so `annotate.py corpus --submit` refuses unless forced.
    """
    conn = db.connect()
    rows = annotate.fetch_cards(conn, "name = 'Sol Ring'")
    annotate._store(conn, rows, {"cards": [{"index": 0, "roles": ["ramp"], "note": ""}]})
    annotate._store(conn, rows, {"cards": [{"index": 0, "roles": ["fixing"], "note": ""}]})
    got = {r[0] for r in conn.execute(
        "SELECT predicate FROM card_predicate WHERE oracle_id=? AND version=?",
        (rows[0]["oracle_id"], annotate.VERSION))}
    assert got == {"ramp", "fixing", annotate.SEEN}, got   # NOT {"fixing", SEEN}
    conn.execute("DELETE FROM card_predicate WHERE version=?", (annotate.VERSION,))
    conn.commit()
    print("  re-running a version unions, as documented")


def test_consumers_follow_the_active_version():
    conn = db.connect()
    assert annotate.active_version(conn) >= annotate.BASELINE_VERSION


def test_double_faced_cards_are_sent_with_their_rules_text():
    """`card.oracle_text` is empty for DFC, split, adventure and Room cards.
    The v5 eval sent four of them blank; three came back `[]`, which is the
    model correctly refusing to classify a name and a type line, and all four
    were scored as model error. The faces are in `card_face` -- render them."""
    conn = db.connect()
    rows = annotate.fetch_cards(
        conn, "name = 'Smitten Swordmaster // Curry Favor'")
    assert rows, "fixture card missing from the corpus"
    txt = rows[0]["oracle_text"]
    assert "Lifelink" in txt and "each opponent loses" in txt
    assert "(no rules text)" not in annotate.card_block(0, rows[0])


def test_no_card_with_face_text_is_sent_blank():
    """The guard the hand pass used: grep the rendered batch for '(no rules
    text)' and it should only ever hit genuinely textless cards."""
    conn = db.connect()
    blank = [r for r in annotate.fetch_cards(conn, "1=1")
             if not (r["oracle_text"] or "").strip()]
    recoverable = [r for r in blank if conn.execute(
        """SELECT 1 FROM card_face WHERE oracle_id=?
           AND COALESCE(TRIM(oracle_text),'') != ''""", (r["oracle_id"],)).fetchone()]
    assert not recoverable, f"{len(recoverable)} cards sent blind with text available"


def test_genuinely_textless_cards_stay_blank():
    """Vanilla creatures and art-series `Card // Card` entries have no rules
    text anywhere. Inventing one would be worse than sending none."""
    conn = db.connect()
    rows = annotate.fetch_cards(conn, "name = 'Grizzly Bears'")
    if rows:
        assert not (rows[0]["oracle_text"] or "").strip()

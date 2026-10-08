"""Compare two decks, or two versions of one (plans/brew.md D26).

One function behind the AI lookup and the compare page. These pin what makes
it trustworthy: refs resolve only inside this member's database; the cards
moved are counted in copies per zone; and every `measures` path is a path
`measure.metric` answers, so a risk recorded against a metric (D13) reads the
same number here as anywhere else.
"""
import pytest

from decksmith import compare as C, db, edit as E, measure as M, tools, versions as V

assert "decksmith-test-" in str(db.CORPUS_PATH), (
    f"refusing to run against {db.CORPUS_PATH} -- conftest did not isolate the DB")

LIST = "4 Counterspell\n4 Consider\n4 Memory Deluge\n20 Island"


@pytest.fixture
def deck():
    conn = db.connect()
    did = E.import_text(conn, "compare probe", "historic", LIST)["deck_id"]
    yield conn, did
    conn.execute("DELETE FROM deck WHERE id=?", (did,))
    conn.commit()


def _oid(conn, name):
    return conn.execute("SELECT oracle_id FROM card WHERE name=?", (name,)).fetchone()[0]


@pytest.mark.parametrize("ref,want", [
    ("deck:12", ("deck", 12)), ("version:5", ("version", 5)),
    (" Deck: 7 ", ("deck", 7))])
def test_parse_ref_reads_the_two_kinds(ref, want):
    assert C.parse_ref(ref) == want


@pytest.mark.parametrize("ref", ["draft", "deck", "deck:", "deck:abc", "brew:3",
                                 "12", "", None, "version:-1"])
def test_parse_ref_refuses_everything_else(ref):
    with pytest.raises(ValueError):
        C.parse_ref(ref)


def test_a_version_against_the_deck_names_what_moved(deck):
    conn, did = deck
    vid = V.save(conn, did, "checkpoint", "core")
    E.swap_card(conn, did, _oid(conn, "Consider"), _oid(conn, "Opt"), quantity=2)
    E.add_card(conn, did, _oid(conn, "Negate"), 2, zone="side")
    out = C.compare(conn, f"version:{vid}", f"deck:{did}")
    assert out["a"]["ref"] == f"version:{vid}" and out["a"]["label"] == "core"
    assert out["b"]["ref"] == f"deck:{did}" and out["b"]["reason"] is None
    assert out["cards"] == {
        "in": [{"name": "Opt", "qty": 2, "zone": "main"},
               {"name": "Negate", "qty": 2, "zone": "side"}],
        "out": [{"name": "Consider", "qty": 2, "zone": "main"}]}
    moved = {m["metric"]: m for m in out["measures"]}
    assert moved["size.side"]["delta"] == 2
    assert moved["size.main"]["delta"] == 0
    # Opt is new: absent on one side is None, not "0% castable".
    assert moved["castability.Opt.p"]["a"] is None
    assert moved["castability.Opt.p"]["delta"] is None


def test_every_measure_path_is_one_metric_reads(deck):
    """The D13 promise: the path a risk stores and the path this page shows
    are the same path, read the same way."""
    conn, did = deck
    vid = V.save(conn, did, "manual")
    E.swap_card(conn, did, _oid(conn, "Consider"), _oid(conn, "Opt"), quantity=4)
    a, b = M.measure_cards(conn, did, V.cards(conn, vid)), M.measure(conn, did)
    out = C.compare(conn, f"version:{vid}", f"deck:{did}")
    assert out["measures"]
    for m in out["measures"]:
        assert M.metric(a, m["metric"]) == m["a"], m
        assert M.metric(b, m["metric"]) == m["b"], m
        if m["a"] is not None and m["b"] is not None:
            assert m["delta"] == pytest.approx(m["b"] - m["a"], abs=1e-3)
    sections = [m["metric"].split(".", 1)[0] for m in out["measures"]]
    assert sections == sorted(sections, key=C._SECTIONS.index), "not in reading order"
    assert not any(m["metric"].endswith((".band", ".target", ".turn"))
                   for m in out["measures"])


def test_a_deck_against_itself_moves_nothing(deck):
    conn, did = deck
    out = C.compare(conn, f"deck:{did}", f"deck:{did}")
    assert out["cards"] == {"in": [], "out": []}
    assert all(m["delta"] == 0 for m in out["measures"]), \
        [m for m in out["measures"] if m["delta"]]


def test_draft_means_the_builds_own_deck(deck):
    conn, did = deck
    vid = V.save(conn, did, "manual")
    assert C.compare(conn, "draft", f"version:{vid}", draft=did)["a"]["ref"] == f"deck:{did}"
    with pytest.raises(ValueError):
        C.compare(conn, "draft", f"version:{vid}")


def test_an_id_this_member_does_not_hold_is_not_found(deck):
    conn, did = deck
    with pytest.raises(ValueError):
        C.compare(conn, "deck:987654", f"deck:{did}")
    with pytest.raises(ValueError):
        C.compare(conn, f"deck:{did}", "version:987654")


def test_the_model_gets_a_bad_ref_back_as_an_answer(deck):
    """`tools.call` hands a ToolError back for the model to correct; any other
    exception would crash the turn. NotFound is both."""
    conn, did = deck
    ctx = tools.Ctx(conn=conn, deck_id=did, fmt="historic")
    out = tools.call(ctx, "compare", {"a": "draft", "b": "deck:987654"})
    assert "no deck 987654" in out["error"]
    out = tools.call(ctx, "compare", {"a": "draft", "b": "the old one"})
    assert "not a deck or version reference" in out["error"]

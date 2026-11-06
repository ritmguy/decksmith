"""A real list behind a field archetype (plans/field-lists.md).

The pick is "most typical", and the reason is a measurement (see
`fieldlist`'s docstring): the newest list is luck. So the synthetic tests pin
the RULES -- closest beats newest, ties are fixed, flex is per zone -- and the
live ones check that the corpus's own archetypes come back as real lists.
Nothing here hard-codes a deck id: the field is re-ingested daily.
"""
from collections import Counter

import pytest

from decksmith import db, edit as E, fieldlist as FL, sideboard as S

assert "decksmith-test-" in str(db.CORPUS_PATH), (
    f"refusing to run against {db.CORPUS_PATH} -- conftest did not isolate the DB")

from test_web import client  # noqa: E402

CORE = {("main", "a"): 4, ("main", "b"): 4, ("main", "c"): 4, ("side", "h"): 2}


def _with(**extra) -> dict:
    out = dict(CORE)
    for k, q in extra.items():
        zone, card = k.split("_", 1)
        out[(zone, card)] = q
    return out


# --------------------------------------------------------------- the rules

def test_the_closest_list_wins_over_the_newest():
    """The newest list here is another build of the archetype entirely --
    Eldrazi's Through the Breach lists are this, in the live corpus."""
    lists = {1: _with(main_d=1), 2: dict(CORE), 3: _with(side_x=1),
             4: {("main", "breach"): 4, ("main", "emrakul"): 4}}
    dates = {1: "2026-10-01", 2: "2026-10-02", 3: "2026-10-03", 4: "2026-11-04"}
    assert FL.pick(lists, dates) == 2


def test_a_tie_goes_to_the_newer_list_then_the_higher_id():
    same = dict(CORE)
    assert FL.pick({1: same, 2: same}, {1: "2026-10-02", 2: "2026-10-01"}) == 1
    assert FL.pick({1: same, 2: same}, {1: "2026-10-01", 2: "2026-10-01"}) == 2


def test_the_main_deck_counts_more_than_the_sideboard():
    """Two lists one copy off the core: the one off in the MAIN deck is the
    less typical, because the main deck is what makes it the archetype."""
    pool = {1: _with(main_z=2), 2: _with(side_z=2), 3: dict(CORE), 4: dict(CORE)}
    sims = FL.typicality(pool)
    assert sims[2] > sims[1]


def test_flex_is_fewer_than_half_the_pool_in_the_same_zone():
    chosen = _with(main_d=1, side_e=1, main_h=1)
    pool = {1: chosen, 2: _with(main_d=1), 3: dict(CORE), 4: dict(CORE)}
    marked = FL.flex(chosen, pool)
    # `d` is in 2 of 4 main decks: half is core, not flex.
    assert ("main", "d") not in marked
    # `e` is in 1 of 4 sideboards.
    assert ("side", "e") in marked
    # `h` is core in the SIDEBOARD (4 of 4) but in 1 of 4 main decks: a
    # sideboard card moved main is this player's choice.
    assert ("main", "h") in marked and ("side", "h") not in marked


def test_results_read_as_a_person_says_them():
    """MTGO's own pages print "23th Place" and "31th Place"."""
    assert FL.result_label("23th Place") == "23rd place"
    assert FL.result_label("31th Place") == "31st place"
    assert [FL.result_label(f"{n}th Place") for n in (1, 2, 3, 11, 12, 13, 22, 112)] == [
        "1st place", "2nd place", "3rd place", "11th place", "12th place",
        "13th place", "22nd place", "112th place"]
    assert FL.result_label("5-0") == "5-0"
    assert FL.result_label(None) is None


# ------------------------------------------------------- the live corpus

def _listed(conn, fmt):
    """{archetype: lists}, for the names a field bar can open."""
    return dict(conn.execute(
        """SELECT d.archetype, COUNT(*) FROM meta_deck d
           JOIN meta_event e ON e.id = d.event_id
           WHERE e.format = ? AND d.archetype_kind IN ('archetype', 'fallback')
           GROUP BY d.archetype""", (fmt,)))


def test_the_top_archetype_is_a_real_75_from_its_window():
    conn = db.connect()
    top = next(r["archetype"] for r in S.field_weights(conn, "modern", 15)
               if r["kind"] != "unmatched")
    got = FL.representative(conn, "modern", top)
    assert got and got["archetype"] == top and got["typical"]
    assert got["pool"] >= S.MIN_DECKS or got["window_days"] is None
    main = sum(g["n"] for g in got["groups"] if g["label"] != "Sideboard")
    side = sum(g["n"] for g in got["groups"] if g["label"] == "Sideboard")
    assert main >= 60 and side <= 15
    row = conn.execute(
        """SELECT d.archetype, e.date FROM meta_deck d JOIN meta_event e
           ON e.id = d.event_id WHERE d.id = ?""", (got["deck"]["id"],)).fetchone()
    assert row[0] == top and row[1][:10] >= got["since"]
    assert got["deck"]["url"].startswith("https://")


def test_the_pick_is_the_most_typical_list_of_its_pool():
    conn = db.connect()
    top = next(iter(sorted(_listed(conn, "modern").items(), key=lambda kv: -kv[1])))[0]
    got = FL.representative(conn, "modern", top)
    since = (None if got["window_days"] is None else conn.execute(
        "SELECT date(MAX(date), ?) FROM meta_event WHERE format='modern'",
        (f"-{got['window_days']} days",)).fetchone()[0])
    pool = FL._pool(conn, "modern", top, since)
    assert len(pool) == got["pool"]
    sims = FL.typicality(pool)
    assert sims[got["deck"]["id"]] >= max(sims.values()) - 1e-9


def test_every_archetype_with_enough_lists_is_read_as_typical():
    """`typical` is a population claim; with MIN_DECKS lists in the format
    the widening must always reach one."""
    conn = db.connect()
    big = [a for a, n in _listed(conn, "modern").items() if n >= S.MIN_DECKS]
    assert big
    for a in big:
        got = FL.representative(conn, "modern", a)
        assert got["typical"], a
        assert got["pool"] >= S.MIN_DECKS or got["window_days"] is None, a


def test_a_small_pool_marks_nothing_flex():
    """Under MIN_CARD_DECKS, "fewer than half of 3 lists play it" is not a
    claim, so no card is marked and the list is not called typical."""
    conn = db.connect()
    small = [a for a, n in _listed(conn, "historic").items() if n < S.MIN_CARD_DECKS]
    if not small:
        pytest.skip("every Historic archetype has MIN_CARD_DECKS lists")
    got = FL.representative(conn, "historic", small[0])
    assert not got["typical"] and got["flex"] == {"main": 0, "side": 0}
    assert not any(c["flex"] for g in got["groups"] for c in g["cards"])


def test_unknown_piles_have_no_list_and_fallbacks_do():
    """"Golgari Unknown" is a mixture; Affinity is filed as a `fallback` and
    is the third-biggest deck in Modern (D6, as the build found it)."""
    conn = db.connect()
    kinds = dict(conn.execute(
        """SELECT d.archetype_kind, MIN(d.archetype) FROM meta_deck d
           JOIN meta_event e ON e.id = d.event_id WHERE e.format = 'modern'
             AND d.archetype NOT IN (SELECT archetype FROM meta_deck
                                     WHERE archetype_kind = 'archetype')
           GROUP BY d.archetype_kind"""))
    assert FL.representative(conn, "modern", kinds["unmatched"]) is None
    assert FL.representative(conn, "modern", kinds["fallback"]) is not None
    assert FL.representative(conn, "modern", "No Such Deck") is None


def test_the_import_text_round_trips_through_the_paste_parser():
    conn = db.connect()
    top = next(iter(sorted(_listed(conn, "modern").items(), key=lambda kv: -kv[1])))[0]
    did = FL.representative(conn, "modern", top)["deck"]["id"]
    fmt, arch, text = FL.decklist(conn, did)
    assert (fmt, arch) == ("modern", top)
    parsed = Counter()
    for q, _name, zone in E.parse_decklist(text, fmt):
        parsed[zone] += q
    stored = Counter()
    for zone, q in conn.execute(
            "SELECT zone, count FROM meta_deck_card WHERE deck_id = ?", (did,)):
        stored[zone] += q
    assert parsed == stored
    assert FL.decklist(conn, -1) is None


# --------------------------------------------------------------- the web

def _types_keys(block: str) -> set[str]:
    import re
    from pathlib import Path
    src = (Path(__file__).resolve().parent.parent
           / "webapp" / "src" / "lib" / "types.ts").read_text()
    m = re.search(rf"export type {block} = \{{(.*?)\n\}}", src, re.S)
    assert m, f"{block} not found in types.ts"
    return set(re.findall(r"^  (\w+)\??:", m.group(1), re.M))


def _top_modern():
    return next(r["archetype"] for r in
                client.get("/api/sideboard?format=modern").json()["field"]
                if r["kind"] != "unmatched")


def test_the_route_sends_what_types_ts_declares():
    r = client.get("/api/field/list", params={"format": "modern", "archetype": _top_modern()})
    assert r.status_code == 200
    assert not _types_keys("FieldList") - set(r.json())


def test_the_route_refuses_a_pile_and_an_unknown_format():
    assert client.get("/api/field/list", params={
        "format": "modern", "archetype": "No Such Deck"}).status_code == 404
    assert client.get("/api/field/list", params={
        "format": "nope", "archetype": "Eldrazi"}).status_code == 400


def test_import_lands_the_list_as_a_deck_in_its_own_format():
    top = _top_modern()
    got = client.get("/api/field/list", params={"format": "modern", "archetype": top}).json()
    want = sum(g["n"] for g in got["groups"])
    first = client.post(f"/api/field/list/{got['deck']['id']}/import",
                        json={"name": "Field Test Deck"})
    assert first.status_code == 200
    b = first.json()
    assert b["unresolved"] == [] and b["cards"] == want
    conn = db.connect()
    assert conn.execute("SELECT format FROM deck WHERE id=?",
                        (b["deck_id"],)).fetchone()[0] == "modern"
    assert b["name"] == "Field Test Deck" and b["findings"]["total"] >= 0
    # The second of one archetype is the expected case: numbered, not refused.
    second = client.post(f"/api/field/list/{got['deck']['id']}/import",
                         json={"name": "Field Test Deck"}).json()
    assert second["name"] == "Field Test Deck (2)"
    assert client.post("/api/field/list/-1/import", json={}).status_code == 404


def test_sideboard_card_rows_carry_their_oracle_id():
    """So the page can open the card (D7)."""
    b = client.get("/api/sideboard?format=modern").json()
    assert b["staples"] and all(s["oracle_id"] for s in b["staples"])
    cards = [c for g in b["plan"]["groups"] for c in g["cards"]]
    assert cards and all(c["oracle_id"] for c in cards)

"""One deck, measured as one dict (plans/brew.md): the Brew model's `measure`,
`my_decks` and `deck` tools, and the measurement `compare` diffs.

What matters, in order: the top-level keys are a contract (D13 stores paths
into them); every number is the one the deck page shows, read through the same
function; a read never writes; and a list that is not a saved deck measures
exactly as the deck would. Deck 194 is the member's Modern Boros Energy deck,
60 + 15, the one finished constructed deck in the live copy.
"""
import pytest

from decksmith import audit as A, db, edit as E, mana, measure as M, tools, versions as V

assert "decksmith-test-" in str(db.CORPUS_PATH), (
    f"refusing to run against {db.CORPUS_PATH} -- conftest did not isolate the DB")

MODERN = 194
CONTRACT = {"size", "curve", "sources", "castability", "roles", "themes",
            "wildcards", "findings", "population", "reliable"}


@pytest.fixture(scope="module")
def conn():
    c = db.connect()
    row = c.execute("SELECT format FROM deck WHERE id=?", (MODERN,)).fetchone()
    assert row and row[0] == "modern", "deck 194 is no longer the Modern deck"
    return c


@pytest.fixture(scope="module")
def m194(conn):
    return M.measure(conn, MODERN)


@pytest.fixture
def made(conn):
    ids = []

    def make(fmt, text, status=None):
        did = E.import_text(conn, f"measure probe {len(ids)}", fmt, text)["deck_id"]
        ids.append(did)
        if status:
            conn.execute("INSERT INTO brew (deck_id, status, created_at, updated_at)"
                         " VALUES (?, ?, 'now', 'now')", (did, status))
            conn.commit()
        return did

    yield make
    for did in ids:
        conn.execute("DELETE FROM deck WHERE id=?", (did,))
    conn.commit()


def test_the_contract_keys_are_all_there(m194):
    assert CONTRACT <= set(m194), CONTRACT - set(m194)
    assert set(m194["size"]) >= {"main", "side", "target"}
    assert set(m194["curve"]) >= {"buckets", "avg"}
    assert set(m194["sources"]) == set(mana.COLORS)
    for r in m194["castability"]:
        assert {"card", "pips", "p"} <= set(r)
    for role, r in m194["roles"].items():
        assert set(r) == {"n", "band"}, role
    for f in m194["findings"]:
        assert set(f) == {"code", "severity", "claim"}


def test_every_number_is_the_deck_pages_own(conn, m194):
    """Read through the functions the page reads, so the model and the page
    cannot disagree about deck 194."""
    s = A.deck_stats(conn, MODERN, fmt="modern")
    assert m194["size"] == {"main": 60, "side": 15, "target": 60}
    assert m194["lands"]["n"] == s["lands"]
    assert m194["curve"]["avg"] == round(s["avg_mv"], 2)
    assert m194["sources"] == mana.source_counts(conn, MODERN)
    # A full deck: castability is mana.py's, unchanged.
    page = {r["name"]: round(r["p"], 3) for r in mana.castability(conn, MODERN)}
    assert {r["card"]: r["p"] for r in m194["castability"]} == page
    # Fresh, not the last persisted run: the audit as it would run now.
    assert sorted((f["code"], f["claim"]) for f in m194["findings"]) == sorted(
        (f["code"], f["claim"]) for f in A.audit(conn, MODERN))


def test_a_known_archetype_is_a_reliable_population(m194):
    """Boros Energy is the Modern field's biggest archetype: hundreds of decks,
    so its bands are real and say so."""
    assert m194["archetype"] == {"archetype": "Boros Energy", "kind": "archetype"}
    assert m194["reliable"] is True
    assert m194["population"] >= 30
    assert "Boros Energy" in m194["population_label"]
    assert m194["roles"]["removal_spot"]["band"] is not None


def test_measuring_writes_nothing(conn):
    """A read tool must never write (tools.py): that is what makes a failed
    turn safe to retry. The audit runs in memory; no run is persisted."""
    before = conn.total_changes
    runs = conn.execute("SELECT COUNT(*) FROM deck_run").fetchone()[0]
    M.measure(conn, MODERN)
    M.deck(conn, MODERN)
    M.my_decks(conn)
    assert conn.total_changes == before
    assert conn.execute("SELECT COUNT(*) FROM deck_run").fetchone()[0] == runs


def test_a_list_measures_exactly_as_the_deck_would(conn, m194):
    """The scratch-database design's whole claim: deck 194's own cards,
    measured as a list, give the identical dict -- findings, bands and all."""
    assert M.measure_cards(conn, MODERN, V._list(conn, MODERN)) == m194


def test_a_list_measures_as_itself_not_as_the_deck(conn, m194):
    cards = [c for c in V._list(conn, MODERN) if c["zone"] == "main"]
    m = M.measure_cards(conn, MODERN, cards)
    assert m["size"]["side"] == 0 and m["size"]["main"] == 60
    assert M.measure(conn, MODERN) == m194, "measuring a list touched the deck"


def test_a_draft_reads_castability_at_the_size_it_is_built_to(conn, made):
    """A 12-card core with 4 Islands is a 12-card library to the
    hypergeometric, which describes a deck nobody will play. At 60 the same 4
    sources give the number that only rises as sources are added (D13)."""
    did = made("historic", "4 Counterspell\n4 Consider\n4 Island", status="draft")
    m = M.measure(conn, did)
    cs = next(r for r in m["castability"] if r["card"] == "Counterspell")
    seen = mana.cards_seen(2)
    assert cs["have"] == 4 and cs["pips"] == "UU"
    assert cs["p"] == round(mana.p_have(2, seen, 4, 60), 3)
    assert cs["need"] == mana.sources_needed(2, seen, 60)
    assert m["draft"] is True
    assert m["size"]["main"] == 12 and m["size"]["target"] == 60
    assert "BREW_DRAFT" in {f["code"] for f in m["findings"]}


def test_a_theorist_core_reads_the_plans_own_numbers(conn, made):
    """plans/brew.md, measured 2026-10-08: UU by turn 4 on 13 blue sources is
    70%, and 20 sources are needed for the 90% bar. A 17-card core holding
    those 13 Islands has to read the same, or the draft is being judged as
    the 17-card deck it will never be."""
    did = made("historic", "4 The Theorist, Jace Beleren\n13 Island", status="draft")
    th = next(r for r in M.measure(conn, did)["castability"]
              if r["card"] == "The Theorist, Jace Beleren")
    assert (th["pips"], th["turn"], th["have"]) == ("UU", 4, 13)
    assert th["p"] == pytest.approx(0.70, abs=0.005)
    assert th["need"] == 20


def test_a_format_with_no_field_says_so_rather_than_borrowing_one(conn, made, monkeypatch):
    """A FIELD format with nothing ingested has nothing to band a deck against;
    the honest answer is 0 and unreliable, never Modern's 18,000 decks.

    This was Historic's test until magic.gg's field landed (2026-10-08): AC12's
    109 decks clear `audit.MIN_POPULATION` (30), so Historic has a population
    now and the test skipped on every run since. Pioneer, Legacy, Vintage and
    Pauper have no field today, but any of them could get one. A probe format,
    registered for this test alone, has no rows anywhere, so every path here
    (the field's baselines, the archetype matcher, the role bands) runs for
    real against an empty field, whatever the corpus holds."""
    import dataclasses
    from decksmith import formats
    monkeypatch.setitem(formats.FORMATS, "probe",
                        dataclasses.replace(formats.FORMATS["pioneer"], name="Probe"))
    assert formats.get("probe").population == formats.FIELD
    m = M.measure(conn, made("probe", "4 Counterspell\n20 Island"))
    assert m["population"] == 0 and m["reliable"] is False
    assert m["population_label"] == "no Probe tournament field is loaded"
    assert m["lands"]["band"] is None and m["curve"]["band"] is None
    assert all(r["band"] is None for r in m["roles"].values())


def test_wildcards_are_none_until_they_exist_and_passed_through_after(conn, monkeypatch):
    from decksmith import wildcards as W

    def missing(conn, deck_id):
        raise NotImplementedError("P1: wildcards.deck_cost")
    monkeypatch.setattr(W, "deck_cost", missing)
    assert M.measure(conn, MODERN)["wildcards"] is None
    cost = {"mythic": 4, "rare": 16, "uncommon": 6, "common": 0, "unknown": 2}
    monkeypatch.setattr(W, "deck_cost", lambda conn, deck_id: cost)
    m = M.measure(conn, MODERN)
    assert m["wildcards"] == cost
    assert M.metric(m, "wildcards.rare") == 16.0


# ------------------------------------------------------------------ metric

def test_metric_reads_the_paths_a_risk_stores(m194):
    assert M.metric(m194, "sources.W") == m194["sources"]["W"]
    assert M.metric(m194, "roles.removal_spot.n") == m194["roles"]["removal_spot"]["n"]
    assert M.metric(m194, "curve.avg") == m194["curve"]["avg"]
    assert M.metric(m194, "curve.buckets.1") == m194["curve"]["buckets"][1]
    worst = m194["castability"][0]
    assert M.metric(m194, f"castability.{worst['card']}.p") == worst["p"]
    # Written by a model: case does not matter.
    assert M.metric(m194, f"Castability.{worst['card'].upper()}.P") == worst["p"]


def test_metric_finds_a_card_whose_name_has_dots_and_commas():
    r = {"castability": [{"card": "Dr. Julius Jumblemorph", "p": 0.5},
                         {"card": "Jace, the Mind Sculptor", "p": 0.9}],
         "themes": [{"subject": "tokens", "payoffs": 8}]}
    assert M.metric(r, "castability.Dr. Julius Jumblemorph.p") == 0.5
    assert M.metric(r, "castability.Jace, the Mind Sculptor.p") == 0.9
    assert M.metric(r, "themes.tokens.payoffs") == 8.0


def test_metric_answers_none_rather_than_guessing(m194):
    assert M.metric(m194, "sources.X") is None
    assert M.metric(m194, "nope") is None
    assert M.metric(m194, "castability.Not A Card.p") is None
    assert M.metric(m194, "curve.buckets.99") is None
    assert M.metric(m194, "reliable") is None, "a bool is not a measurement"
    assert M.metric(m194, "size") is None, "a section is not a number"


def test_metric_on_a_counted_section_reads_its_n(m194):
    """Brew 218's turn 7 recorded a risk on `lands` and was told measure had
    no number there (2026-10-13). A dict whose number is `n` IS that number;
    one without an `n` (`size`) is still a section."""
    assert M.metric(m194, "lands") == m194["lands"]["n"]
    assert M.metric(m194, "roles.removal_spot") == m194["roles"]["removal_spot"]["n"]
    assert M.metric({"lands": {"n": True}}, "lands") is None, "a bool is still not one"


def test_measure_carries_the_pairings_and_skips_its_themes(m194):
    themes = {t["subject"] for t in m194["themes"]}
    assert isinstance(m194["pairings"], list)
    for p in m194["pairings"]:
        assert p["subject"] not in themes
        assert p["wanted_by"] and p["fed_by"] and p["wants"] >= 1 and p["fed"] >= 1


# ------------------------------------------------------------ my_decks / deck

def test_my_decks_is_the_library_of_main_decks_with_the_brew_flag(conn, made):
    """Every deck but a brew OF one (brew-apply D43): on this copy, 218 is
    a brew of 217 and is the one left out."""
    from decksmith import brew as B
    did = made("historic", "4 Counterspell\n20 Island", status="draft")
    lib = M.my_decks(conn)["decks"]
    ids = {d["id"] for d in lib}
    assert ids == {r[0] for r in conn.execute("SELECT id FROM deck")} - set(B.originals(conn))
    mine = next(d for d in lib if d["id"] == did)
    assert mine["brew"] is True and mine["cards"] == 24 and mine["format"] == "historic"
    boros = next(d for d in lib if d["id"] == MODERN)
    assert boros["brew"] is False
    assert boros["archetype"] == "Boros Energy"
    assert (boros["cards"], boros["side"]) == (60, 15)
    assert set(boros) == {"id", "name", "format", "archetype", "commander",
                          "cards", "side", "updated_at", "brew"}


def test_deck_is_the_measurement_plus_the_list(conn, m194):
    d = M.deck(conn, MODERN)
    assert {k: v for k, v in d.items() if k not in ("deck", "cards")} == \
        {k: v for k, v in m194.items() if k != "deck"}
    assert sum(c["qty"] for c in d["cards"] if c["zone"] == "main") == 60
    assert {"name", "qty", "zone", "cost", "type"} == set(d["cards"][0])
    assert d["deck"]["brew"] is False and d["deck"]["updated_at"]


def test_an_unknown_deck_is_a_not_found_the_model_can_read(conn):
    with pytest.raises(ValueError):
        M.measure(conn, 987654)
    ctx = tools.Ctx(conn=conn, deck_id=MODERN, fmt="modern")
    out = tools.call(ctx, "deck", {"id": 987654})
    assert "no deck 987654" in out["error"]

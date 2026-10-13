"""Seams between Brew's parallel packages, found and fixed at integration
(plans/brew.md, 2026-10-08). Each package's own tests passed alone; these pin
the places where one package's output is another's input.
"""
import pytest

from decksmith import audit as A, db, edit as E, metagame

assert "decksmith-test-" in str(db.CORPUS_PATH), (
    f"refusing to run against {db.CORPUS_PATH} -- conftest did not isolate the DB")

EVENT = "magicgg-probe/integration"


@pytest.fixture
def historic_field():
    """One magic.gg-shaped Historic event in the throwaway corpus: WotC's
    label as an `archetype`, no wins or losses (magic.gg publishes none)."""
    conn = db.connect()
    conn.execute("INSERT INTO corpus.meta_event (id, source, format, name, date, deck_count)"
                 " VALUES (?, 'magic.gg', 'historic', 'Probe Championship', '2026-09-01', 1)",
                 (EVENT,))
    cur = conn.execute("INSERT INTO corpus.meta_deck (event_id, player, archetype, archetype_kind)"
                       " VALUES (?, 'probe', 'Azorius Probe', 'archetype')", (EVENT,))
    conn.execute("INSERT INTO corpus.meta_deck_card (deck_id, card_name, oracle_id, zone, count)"
                 " SELECT ?, name, oracle_id, 'main', 4 FROM corpus.card WHERE name = 'Opt'",
                 (cur.lastrowid,))
    conn.commit()
    made = []
    yield conn, made
    for did in made:
        conn.execute("DELETE FROM deck WHERE id=?", (did,))
    conn.execute("DELETE FROM corpus.meta_deck_card WHERE deck_id IN "
                 "(SELECT id FROM corpus.meta_deck WHERE event_id=?)", (EVENT,))
    conn.execute("DELETE FROM corpus.meta_deck WHERE event_id=?", (EVENT,))
    conn.execute("DELETE FROM corpus.meta_event WHERE id=?", (EVENT,))
    conn.commit()


def test_a_historic_deck_is_not_told_no_field_exists_when_one_does(historic_field):
    """MTGOFormatData has no Historic definitions, so `classify_deck` answers
    "unavailable" even with magic.gg's named decks in the field. The audit
    used to read that as "No Historic tournament field has been ingested" --
    false, and its fix hint pointed at an ingest that had already run."""
    conn, made = historic_field
    did = E.import_text(conn, "historic probe", "historic", "4 Opt\n56 Island")["deck_id"]
    made.append(did)
    claims = [f["claim"] for f in A.audit(conn, did)
              if f["code"] == "ROLE_BUDGET_UNAVAILABLE"]
    assert claims, "expected the role-budget finding to say something"
    assert not any("has been ingested" in c for c in claims), claims
    assert any("say which one it is" in c for c in claims), claims


def test_a_field_with_no_published_results_has_no_winner_count(historic_field):
    """magic.gg publishes no records; "0 winning decks" would read as a field
    that lost every match."""
    conn, _ = historic_field
    assert metagame.summary(conn, "historic")["winning_decks"] is None
    assert metagame.summary(conn, "modern")["winning_decks"] > 0


@pytest.mark.parametrize("name,counts", [
    ("Tamiyo, Inquisitive Student // Tamiyo, Seasoned Scholar", False),
    ("Esper Origins // Summon: Esper Maduin", False),
    ("Birgi, God of Storytelling // Harnfel, Horn of Bounty", True),
    ("Llanowar Elves", True),
    ("Utopia Sprawl", True),
    ("Sol Ring", False),            # colourless: a source of no COLOUR
    ("Watery Grave", True),
])
def test_a_nonland_card_is_a_colour_source_only_if_the_face_you_cast_makes_mana(name, counts):
    """Found on the first live Brew turn: Scryfall lists Tamiyo as producing
    all five colours because her FLIPPED side's -3 can add mana, so a Dimir
    draft read 27 blue and 5 white sources against 23 and 0 in its lands. The
    check reads the front face, because a double-faced card's `oracle_text`
    is empty and Birgi does make mana from hers."""
    from decksmith import mana
    conn = db.connect()
    row = conn.execute(
        f"""SELECT 1, c.produced_mana, c.subtypes, c.type_line, {mana.FRONT_TEXT_SQL}
            FROM card c WHERE c.name = ?""", (name,)).fetchone()
    assert row, name
    got = mana.count_sources([tuple(row)])
    assert (sum(got.values()) > 0) == counts, (name, got)


def test_the_deck_page_and_reach_count_the_same_sources():
    """`source_counts` (deck page, measure, manabase) and reach's card cache
    reach `count_sources` by two queries; both must pass the face you cast."""
    from decksmith import mana, reach
    conn = db.connect()
    cards = reach._cards(conn)
    oid = conn.execute("SELECT oracle_id FROM card WHERE name LIKE 'Tamiyo, Inquisitive Student%'"
                       ).fetchone()[0]
    c = cards[oid]
    assert sum(mana.count_sources([(4, c[6], c[7], c[4], c[8])]).values()) == 0


# --- conditional producers (brew-polish 10a) ----------------------------------------

@pytest.fixture
def mana_deck():
    """A throwaway member deck from a pasted list, deleted afterwards."""
    conn = db.connect()
    made = []

    def make(text: str, fmt: str = "historic") -> int:
        did = E.import_text(conn, "mana probe", fmt, text)["deck_id"]
        made.append(did)
        return did
    yield conn, make
    for did in made:
        conn.execute("DELETE FROM deck WHERE id=?", (did,))
    conn.commit()


NONE5 = {"W": 0, "U": 0, "B": 0, "R": 0, "G": 0}


@pytest.mark.parametrize("legends,want", [
    ("", NONE5),                                            # no legend: no colour
    ("4 Emry, Lurker of the Loch\n", {**NONE5, "U": 4}),
    ("4 Mendicant Core, Guidelight\n", {**NONE5, "W": 4, "U": 4}),
])
def test_mox_amber_makes_only_its_legends_colours(mana_deck, legends, want):
    """Scryfall lists Mox Amber as producing all five colours, so brew 218 --
    Azorius, every spell white or blue -- read 3 black, red and green sources
    (2026-10-13). It makes the colours of the legendary creatures and
    planeswalkers you control, and nothing without one."""
    from decksmith import mana
    conn, make = mana_deck
    did = make(f"4 Mox Amber\n{legends}4 Esper Sentinel\n4 Opt\n")
    assert dict(mana.source_counts(conn, did)) == want


def test_exotic_orchard_counts_only_the_colours_the_deck_casts(mana_deck):
    """"Any color that a land an opponent controls could produce": what the
    opponent plays is unknown, and the colours the deck casts are the only
    ones that matter to it."""
    from decksmith import mana
    conn, make = mana_deck
    did = make("4 Exotic Orchard\n4 Lightning Bolt\n", "modern")
    src = mana.source_counts(conn, did)
    assert dict(src) == {**NONE5, "R": 4}
    assert src.conditional == {**NONE5, "R": 4}


def test_a_conditional_producer_is_no_source_for_a_turn_one_cast(mana_deck):
    """A Mox Amber with nothing in play makes nothing, and on turn 1 nothing
    is in play: brew 218's Esper Sentinel read 18 white sources where its
    lands are 15. From turn 2 the Mox counts."""
    from decksmith import mana
    conn, make = mana_deck
    did = make("4 Mox Amber\n4 Mendicant Core, Guidelight\n4 Esper Sentinel\n"
               "4 Adanto Vanguard\n12 Plains\n")
    rows = {r["name"]: r for r in mana.castability(conn, did)}
    assert (rows["Esper Sentinel"]["turn"], rows["Esper Sentinel"]["have"]) == (1, 12)
    assert (rows["Adanto Vanguard"]["turn"], rows["Adanto Vanguard"]["have"]) == (2, 16)


@pytest.mark.parametrize("name,cls", [
    ("Mox Amber", "legendary"),
    ("Plaza of Heroes", "legendary"),
    ("Reflecting Pool", "deck"),
    ("Exotic Orchard", "deck"),
    ("Star Compass", "deck"),
    ("Eye of Ojer Taq // Apex Observatory", None),   # "from among" is in its craft cost
    ("Meeting of the Five", None),                   # "among" is about what it casts
    ("Birds of Paradise", None),
])
def test_which_producers_are_conditional(name, cls):
    from decksmith import mana
    conn = db.connect()
    text = conn.execute(f"SELECT {mana.FRONT_TEXT_SQL} FROM card c WHERE c.name = ?",
                        (name,)).fetchone()[0]
    assert mana.conditional(text) == cls, (name, text)


def test_card_cast_colours_matches_the_deck_rule():
    """`mana.card_cast_colours` is `cards.cast_colours` card by card, for
    reach's field pass, which reads tournament decks that are not
    `deck_card` decks. Checked over every deck the member file holds."""
    from decksmith import cards as C, mana, reach
    conn = db.connect()
    cache = reach._cards(conn)
    from decksmith.formats import SIZE_ZONES
    marks = ",".join("?" * len(SIZE_ZONES))
    for (did,) in conn.execute("SELECT id FROM deck").fetchall():
        want = C.cast_colours(conn, did)
        assert mana.deck_colours(conn, did)[0] == want, did
        oids = [o for (o,) in conn.execute(
            f"SELECT oracle_id FROM deck_card WHERE deck_id=? AND zone IN ({marks})",
            (did, *SIZE_ZONES)) if o in cache]
        assert set().union(*(cache[o][11] for o in oids)) == want, did


def test_the_field_and_the_deck_page_read_a_conditional_producer_alike(historic_field):
    """Reach's field pass counts each tournament deck's sources with the
    deck's own colours and legends, as the deck page does: the same list,
    as a member deck and as a field deck, must read the same."""
    from decksmith import mana, reach
    conn, made = historic_field
    text = ("4 Mox Amber\n4 Emry, Lurker of the Loch\n4 Esper Sentinel\n"
            "4 Hallowed Fountain\n4 Plains\n")
    did = E.import_text(conn, "mox probe", "historic", text)["deck_id"]
    made.append(did)
    (mid,) = conn.execute("SELECT id FROM corpus.meta_deck WHERE event_id=?", (EVENT,)).fetchone()
    conn.execute("DELETE FROM corpus.meta_deck_card WHERE deck_id=?", (mid,))
    conn.execute("INSERT INTO corpus.meta_deck_card (deck_id, card_name, oracle_id, zone, count)"
                 " SELECT ?, dc_name, oracle_id, 'main', quantity FROM (SELECT c.name AS dc_name,"
                 " dc.oracle_id, dc.quantity FROM deck_card dc JOIN card c USING(oracle_id)"
                 " WHERE dc.deck_id = ?)", (mid, did))
    conn.commit()
    page = mana.source_counts(conn, did)
    field = reach._field(conn, "historic").deck[mid]
    assert field[3] == tuple(page[k] for k in mana.COLORS)
    assert field[5] == tuple(page.conditional[k] for k in mana.COLORS)
    assert (page["W"], page["U"], page["B"]) == (8, 8, 0)    # Mox: U from Emry

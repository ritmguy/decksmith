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

"""The land base a draft's spells ask for (plans/brew.md, phase 4: "a mana base
the engine computes; it is maths, so the model should not guess it").

Anchored on numbers measured by hand: The Theorist, Jace Beleren costs
{2}{U}{U}, and UU by turn 4 at the engine's 0.9 bar needs 20 blue sources
(plans/brew.md, 2026-10-08). Deck 194 is the member's Modern Boros Energy
deck, whose archetype has hundreds of field decks behind its median.
"""
import pytest

from decksmith import audit as A, db, edit as E, formats, mana, tools
from decksmith import manabase as MB

assert "decksmith-test-" in str(db.CORPUS_PATH), (
    f"refusing to run against {db.CORPUS_PATH} -- conftest did not isolate the DB")

MODERN = 194


@pytest.fixture(scope="module")
def conn():
    return db.connect()


@pytest.fixture
def made(conn):
    ids = []

    def make(fmt, text):
        did = E.import_text(conn, f"manabase probe {len(ids)}", fmt, text)["deck_id"]
        ids.append(did)
        return did

    yield make
    for did in ids:
        conn.execute("DELETE FROM deck WHERE id=?", (did,))
    conn.commit()


def _legal(conn, name, fmt):
    return conn.execute(
        """SELECT l.status FROM card c JOIN legality l ON l.oracle_id = c.oracle_id
           WHERE c.name = ? AND l.format = ?""", (name, fmt)).fetchone()[0] == "legal"


def test_theorist_needs_twenty_blue_sources(conn, made):
    """The plan's own measurement, reproduced by the tool."""
    out = MB.manabase(conn, made("historic", "4 The Theorist, Jace Beleren"))
    assert out["sources"] == {"U": 20}
    assert out["driven_by"]["U"] == {"card": "The Theorist, Jace Beleren",
                                     "pips": "UU", "turn": 4}
    assert out["library"] == 60, "a draft is measured at the size it is built to"


def test_the_hardest_spell_sets_the_number_not_the_average(conn, made):
    """Twelve one-pip spells and one UU two-drop: the mana has to cast the
    Counterspell, so the Counterspell's number is the deck's."""
    out = MB.manabase(conn, made(
        "historic", "4 Consider\n4 Opt\n4 Fading Hope\n1 Counterspell"))
    uu = mana.sources_needed(2, mana.cards_seen(2), 60)
    assert out["sources"]["U"] == uu > mana.sources_needed(1, mana.cards_seen(1), 60)
    assert out["driven_by"]["U"]["card"] == "Counterspell"


def test_a_uu_heavy_historic_draft_gets_real_historic_lands(conn, made):
    out = MB.manabase(conn, made(
        "historic", "4 Counterspell\n4 Memory Deluge\n4 Consider\n4 The Theorist, Jace Beleren"))
    lo, hi = MB.LAND_RANGE
    assert lo <= out["lands"] <= hi
    assert out["candidates"], out["note"]
    names = [c["name"] for c in out["candidates"]]
    assert "Island" in names
    for c in out["candidates"]:
        assert "U" in c["produces"], c
        assert _legal(conn, c["name"], "historic"), f"{c['name']} is not Historic-legal"
    # Blue only: no off-colour dual sneaks in as a "blue source".
    for c in out["candidates"]:
        produced = conn.execute("SELECT produced_mana FROM card WHERE name=?",
                                (c["name"],)).fetchone()[0] or "[]"
        extra = set(__import__("json").loads(produced)) - {"U", "C"}
        assert not extra or len(extra) >= 4 or c["fetch"], (c["name"], produced)
    rates = [c["play_rate"] for c in out["candidates"] if c["play_rate"] is not None]
    assert rates == sorted(rates, reverse=True)
    assert out["ranking"] and out["ranking"] in out["note"]
    if not conn.execute("SELECT 1 FROM meta_event WHERE format='historic'").fetchone():
        # No magic.gg field yet: the ranking borrows, and says so.
        assert "Historic has no field" in out["ranking"]
        assert out["reliable"] is False


def test_a_known_archetype_sets_the_land_count(conn):
    """Deck 194 is Boros Energy; its archetype's median is the count, and the
    curve estimate rides beside it."""
    out = MB.manabase(conn, MODERN)
    ab = A.archetype_baselines(conn, "modern", "Boros Energy")
    assert out["basis"] == "archetype" and out["reliable"] is True
    assert out["lands"] == int(round(ab["lands"]))
    assert out["estimates"]["curve"] is not None
    assert set(out["sources"]) == {"W", "R"}
    assert out["have"] == {c: mana.source_counts(conn, MODERN)[c] for c in out["sources"]}
    top = [c["name"] for c in out["candidates"][:5]]
    assert "Sacred Foundry" in top, top
    assert "Modern" in out["ranking"] and "white and red" in out["ranking"]


def test_lands_overrides_the_count_and_is_checked(conn):
    out = MB.manabase(conn, MODERN, lands=20)
    assert out["lands"] == 20 and out["basis"] == "asked"
    assert "you asked" in out["note"]
    assert out["multicolour"] == max(0, sum(out["sources"].values()) - 20)
    with pytest.raises(tools.ToolError):
        MB.manabase(conn, MODERN, lands=200)
    ctx = tools.Ctx(conn=conn, deck_id=MODERN, fmt="modern")
    assert "lands must be between" in tools.call(ctx, "manabase", {"lands": -1})["error"]


def test_a_deck_with_no_coloured_spells_asks_for_no_colours(conn, made):
    out = MB.manabase(conn, made("historic", "4 Island"))
    assert out["sources"] == {} and out["candidates"] == []
    assert out["basis"] == "format"
    assert MB.LAND_RANGE[0] <= out["lands"] <= MB.LAND_RANGE[1]


def test_more_than_two_colours_per_land_is_said_not_hidden(conn, made):
    """Deck 211, Standard Jeskai Control, asked 64 coloured sources of 26 lands
    (2026-10-08): more than two colours each can give. The note must not
    claim "at least N of the lands must make two colours" with N above the
    land count. Four double-pip two-drops reproduce it on purpose."""
    did = made("modern", "4 Counterspell\n4 Lightning Helix\n4 Kitchen Finks\n"
                         "4 Death's Shadow\n4 Snapcaster Mage")
    four = MB.manabase(conn, did, lands=22)
    # U 24 (UU on 2) + B 16 + R 15 + W 15 = 70 sources from 22 lands.
    assert four["sources"] == {"W": 15, "U": 24, "B": 16, "R": 15}
    assert four["multicolour"] == 70 - 22
    assert "three or more" in four["note"]
    assert "of the lands must make two" not in four["note"]
    # Lightning Helix alone: 15 + 15 from 24 lands is 6 duals' worth.
    two = MB.manabase(conn, made("modern", "4 Lightning Helix\n20 Mountain"), lands=24)
    assert two["multicolour"] == 6
    assert "at least 6 of the lands must make two of these colours" in two["note"].lower()


def test_the_curve_estimate_comes_from_the_field_where_there_is_one(conn):
    """Modern's neighbour medians sit at 21-23 all the way from an average
    cost of 1.75 to 4.0 (measured 2026-10-08): a deck on that curve reads the
    field, not a line."""
    lands, n, why, own = MB._curve_estimate(conn, "modern", 2.4)
    assert own is True and n >= 30 and "Modern" in why
    assert 20 <= lands <= 24


# --- the nearest field archetype (brew-polish 10b) ----------------------------------

PROBE_EVENT = "manabase-probe/nearest"


@pytest.fixture
def bear_field(conn):
    """Two Historic lists of a made-up archetype, 'Probe Bears': 4 Grizzly
    Bears, 4 Runeclaw Bear, 17 Islands. Nothing real plays either bear."""
    conn.execute("INSERT INTO corpus.meta_event (id, source, format, name, date, deck_count)"
                 " VALUES (?, 'magic.gg', 'historic', 'Probe Open', '2026-09-01', 2)",
                 (PROBE_EVENT,))
    for player in ("a", "b"):
        cur = conn.execute("INSERT INTO corpus.meta_deck (event_id, player, archetype,"
                           " archetype_kind) VALUES (?, ?, 'Probe Bears', 'archetype')",
                           (PROBE_EVENT, player))
        for name, n in (("Grizzly Bears", 4), ("Runeclaw Bear", 4), ("Island", 17)):
            conn.execute("INSERT INTO corpus.meta_deck_card (deck_id, card_name, oracle_id,"
                         " zone, count) SELECT ?, name, oracle_id, 'main', ? FROM corpus.card"
                         " WHERE name = ?", (cur.lastrowid, n, name))
    conn.commit()
    yield
    conn.execute("DELETE FROM corpus.meta_deck_card WHERE deck_id IN "
                 "(SELECT id FROM corpus.meta_deck WHERE event_id=?)", (PROBE_EVENT,))
    conn.execute("DELETE FROM corpus.meta_deck WHERE event_id=?", (PROBE_EVENT,))
    conn.execute("DELETE FROM corpus.meta_event WHERE id=?", (PROBE_EVENT,))
    conn.commit()


def test_the_nearest_field_archetype_is_named_beside_the_estimate(conn, made, bear_field):
    """Brew 218 got 21 lands from 3,158 Modern and Standard decks while
    Historic's own Izzet Affinity, the deck it came from, runs 18. Two lists
    are no population, so the estimate stands and the archetype is said."""
    did = made("historic", "4 Grizzly Bears\n4 Runeclaw Bear\n4 Savannah Lions")
    out = MB.land_count(conn, did)
    near = out["estimates"]["nearest"]
    assert near == {"name": "Probe Bears", "decks": 2, "lands": 17,
                    "overlap": 0.67, "reliable": False}
    assert out["basis"] != "archetype" and out["estimates"]["archetype"] is None  # shown, not used
    assert "the nearest field archetype, Probe Bears (2 decks, 67% overlap), runs 17" in out["why"]


def test_no_nearest_archetype_under_a_quarter_overlap(conn, made, bear_field):
    did = made("historic", "4 Grizzly Bears\n4 Savannah Lions\n4 Balduvian Bears\n"
                           "4 Elite Vanguard\n4 Llanowar Elves")
    out = MB.land_count(conn, did)
    assert out["estimates"]["nearest"] is None      # 4 of 20 copies: 20%
    assert "nearest field archetype" not in out["why"]


def test_a_deck_in_its_own_archetype_is_not_told_it_twice(conn):
    """Deck 194 classifies as Boros Energy; its nearest is the same, and the
    estimate already says so. Overlap alone would have named Mardu Energy,
    whose core holds every Boros card and its black ones too. Since 2026-11-05
    the two cores are identical and this is a tie (the test below)."""
    out = MB.land_count(conn, MODERN)
    assert out["estimates"]["nearest"]["name"] == "Boros Energy"
    assert "nearest field archetype" not in out["why"]


TIE_EVENT = "manabase-probe/tie"
BEARS = (("Grizzly Bears", 4), ("Runeclaw Bear", 4), ("Island", 17))


@pytest.fixture
def tied_bear_field(conn, bear_field):
    """`bear_field` (two 'Probe Bears' lists) plus three 'Probe Big Bears'
    lists card for card the same, so the two cores are identical and any deck
    scores exactly the same against both; and one 'Probe Elves' list sharing
    nothing with either, to be an archetype a deck can be that is not tied."""
    conn.execute("INSERT INTO corpus.meta_event (id, source, format, name, date, deck_count)"
                 " VALUES (?, 'magic.gg', 'historic', 'Probe Tie Open', '2026-09-01', 4)",
                 (TIE_EVENT,))
    lists = [("c", "Probe Big Bears", BEARS), ("d", "Probe Big Bears", BEARS),
             ("e", "Probe Big Bears", BEARS),
             ("f", "Probe Elves", (("Elvish Mystic", 4), ("Forest", 17)))]
    for player, arch, cards in lists:
        cur = conn.execute("INSERT INTO corpus.meta_deck (event_id, player, archetype,"
                           " archetype_kind) VALUES (?, ?, ?, 'archetype')",
                           (TIE_EVENT, player, arch))
        for name, n in cards:
            conn.execute("INSERT INTO corpus.meta_deck_card (deck_id, card_name, oracle_id,"
                         " zone, count) SELECT ?, name, oracle_id, 'main', ? FROM corpus.card"
                         " WHERE name = ?", (cur.lastrowid, n, name))
    conn.commit()
    yield
    conn.execute("DELETE FROM corpus.meta_deck_card WHERE deck_id IN "
                 "(SELECT id FROM corpus.meta_deck WHERE event_id=?)", (TIE_EVENT,))
    conn.execute("DELETE FROM corpus.meta_deck WHERE event_id=?", (TIE_EVENT,))
    conn.execute("DELETE FROM corpus.meta_event WHERE id=?", (TIE_EVENT,))
    conn.commit()


def test_a_tie_in_score_goes_to_the_decks_own_archetype_then_the_bigger(conn, made,
                                                                        tied_bear_field):
    """Measured 2026-11-05: deck 194 classifies as Boros Energy, whose 11-card
    core is now identical to Mardu Energy's, so it scored 0.974 against both
    and `max()` fell through to deck count -- Mardu, 985 decks to Boros's 521,
    which runs 22 lands to Boros's 23. A tie in score goes to the deck's own
    archetype when that is one of the tied; otherwise to the bigger, as before.
    Own is not a bonus: it never beats a better score."""
    from decksmith import archetypes as AR
    text = "4 Grizzly Bears\n4 Runeclaw Bear\n4 Savannah Lions"
    plain, mine, elsewhere = (made("historic", text) for _ in range(3))
    AR.declare(conn, mine, "Probe Bears", "historic")
    AR.declare(conn, elsewhere, "Probe Elves", "historic")

    def nearest(did):
        n = MB.land_count(conn, did)["estimates"]["nearest"]
        return n["name"], n["decks"], n["overlap"]

    # 8 of 12 copies inside each core, which each deck holds whole: 0.67 x 1.0.
    assert nearest(mine) == ("Probe Bears", 2, 0.67)           # its own, of the tied
    assert nearest(plain) == ("Probe Big Bears", 3, 0.67)      # no own: the bigger
    assert nearest(elsewhere) == ("Probe Big Bears", 3, 0.67)  # own not tied: the bigger

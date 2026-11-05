"""Archetype classification and the format-filter bug."""
import json

import pytest

from decksmith import archetypes as A, db, edit as E
from decksmith.names import _NOT_PLAYABLE, _NP_Q

# A playable card by its name or its front face; art cards share the name.
PLAYABLE = (f"(name = ? OR name LIKE ? || ' // %') AND retired_at IS NULL"
            f" AND layout NOT IN ({_NP_Q})")


def test_format_filter_must_not_substring_match():
    """"modern" is contained in "premodern". A substring filter pulled 42
    Premodern events -- 599 decks, 16% of the pool -- into Modern analysis."""
    names = ["modern-league-2026-08-01.json", "premodern-league-2026-08-01.json",
             "modern-challenge-64-x.json", "premodern-challenge-32-x.json"]
    keep = [n for n in names if n.lower().startswith("modern-")]
    assert keep == ["modern-league-2026-08-01.json", "modern-challenge-64-x.json"]


def test_no_premodern_events_remain():
    conn = db.connect()
    n = conn.execute("SELECT COUNT(*) FROM meta_event WHERE id LIKE '%/premodern-%'").fetchone()[0]
    assert n == 0


def test_condition_dsl():
    m, s = {"ad nauseam", "angel's grace"}, {"leyline of sanctity"}
    assert A._check({"Type": "InMainboard", "Cards": ["Ad Nauseam"]}, m, s)
    assert not A._check({"Type": "InMainboard", "Cards": ["Ad Nauseam", "Nope"]}, m, s)
    assert A._check({"Type": "OneOrMoreInMainboard", "Cards": ["Ad Nauseam", "Nope"]}, m, s)
    assert A._check({"Type": "TwoOrMoreInMainboard", "Cards": ["Ad Nauseam", "Angel's Grace"]}, m, s)
    assert not A._check({"Type": "TwoOrMoreInMainboard", "Cards": ["Ad Nauseam", "Nope"]}, m, s)
    assert A._check({"Type": "InSideboard", "Cards": ["Leyline of Sanctity"]}, m, s)
    assert A._check({"Type": "InMainOrSideboard", "Cards": ["Leyline of Sanctity"]}, m, s)
    assert A._check({"Type": "DoesNotContain", "Cards": ["Nope"]}, m, s)
    assert not A._check({"Type": "DoesNotContain", "Cards": ["Leyline of Sanctity"]}, m, s)
    assert A._check({"Type": "DoesNotContainMainboard", "Cards": ["Leyline of Sanctity"]}, m, s)


def test_unknown_condition_type_fails_closed():
    """Never guess at a DSL keyword we do not implement."""
    assert not A._check({"Type": "SomethingNew", "Cards": ["Ad Nauseam"]},
                        {"ad nauseam"}, set())


def test_definition_without_conditions_does_not_match():
    """Fallbacks carry CommonCards, not Conditions. Treating them as
    rule-based archetypes made all nine fail silently."""
    assert not A.matches({"Name": "Affinity", "CommonCards": ["Mox Opal"]},
                         {"mox opal"}, set())
    assert A.fallback_score({"CommonCards": ["Mox Opal", "Memnite", "Ornithopter"]},
                            {"mox opal", "memnite"}, set()) == 2


def test_guild_naming():
    assert A.colour_name({"W", "R"}) == "Boros"
    assert A.colour_name({"W", "B"}) == "Orzhov"
    assert A.colour_name({"U"}) == "Mono-Blue"
    assert A.colour_name(set()) == "Colorless"


# ------------------------------------------------- which colours name a deck
#
# Measured 2026-11-05 on a copy of the live corpus: 870 of Modern's 985
# "Mardu Energy" decks cast no black main-deck spell and carried a sideboard
# Surgical Extraction, and 892 Izzet decks were "Temur Aggro" for a main-deck
# Mutagenic Growth paid with life. Both rules are pinned here on decks built
# for the purpose, so they hold whether or not the live corpus has been
# re-classified yet.

BOROS_ENERGY = ("4 Ajani, Nacatl Pariah\n4 Guide of Souls\n4 Ocelot Pride\n"
                "4 Galvanic Discharge\n4 Thraben Charm\n4 Sacred Foundry\n"
                "4 Arid Mesa\n2 Elegant Parlor\n3 Mountain\n3 Plains\n")


def _colours(conn, name):
    row = conn.execute(
        f"SELECT color_identity, mana_cost, oracle_text FROM card WHERE {PLAYABLE}",
        (name, name, *_NOT_PLAYABLE)).fetchone()
    assert row, f"{name} is not in the corpus"
    return A.card_colours(*row)


def test_a_colour_paid_only_with_life_is_not_the_decks():
    """Read off the corpus's own rows, because the trap is in their text:
    Scryfall prints "({B/P} can be paid with either {B} or 2 life.)" on every
    Phyrexian card, and that reminder {B} must not read as a real symbol."""
    conn = db.connect()
    for name in ("Surgical Extraction", "Dismember", "Mutagenic Growth"):
        assert _colours(conn, name) == set(), name
    # Spellskite costs {2}: its only blue is the {U/P} in its rules text.
    assert _colours(conn, "Spellskite") == set()
    # A real symbol beside the Phyrexian one keeps the colour.
    assert _colours(conn, "Jace, the Perfected Mind") == {"U"}
    # Nothing else moves: plain, hybrid, a land, and a DFC (cost on its faces).
    assert _colours(conn, "Thoughtseize") == {"B"}
    assert _colours(conn, "Kitchen Finks") == {"G", "W"}
    assert _colours(conn, "Blood Crypt") == {"B", "R"}
    assert _colours(conn, "Ajani, Nacatl Pariah") == {"R", "W"}


def test_card_colours_reads_symbols_not_reminder_text():
    assert A.card_colours('["B"]', "{1}{B/P}{B/P}",
                          "({B/P} can be paid with either {B} or 2 life.)\nTarget"
                          " creature gets -5/-5 until end of turn.") == set()
    assert A.card_colours('["G", "U"]', "{G/U/P}", None) == set()
    assert A.card_colours('["U"]', "{2}{U}{U/P}", None) == {"U"}
    assert A.card_colours('["R", "W"]', None, None) == {"R", "W"}
    assert A.card_colours(None, "{B/P}", None) == set()


@pytest.fixture
def made():
    conn = db.connect()
    ids = []

    def make(main, side=""):
        text = main + (f"\nSideboard\n{side}" if side else "")
        did = E.import_text(conn, f"colour probe {len(ids)}", "modern", text)["deck_id"]
        ids.append(did)
        return did

    yield conn, make
    for did in ids:
        conn.execute("DELETE FROM deck WHERE id=?", (did,))
    conn.commit()


def test_a_sideboard_surgical_does_not_make_boros_energy_mardu(made):
    """The measured case. Surgical Extraction ({B/P}) gives the 75 a black
    identity; the main deck has no black card at all."""
    conn, make = made
    did = make(BOROS_ENERGY, "2 Surgical Extraction\n2 Wear // Tear\n")
    assert A.classify_deck(conn, did, "modern") == {
        "archetype": "Boros Energy", "kind": "archetype"}


def test_a_main_deck_dismember_with_no_black_land_is_still_boros(made):
    conn, make = made
    did = make(BOROS_ENERGY + "1 Dismember\n", "2 Surgical Extraction\n")
    assert A.classify_deck(conn, did, "modern")["archetype"] == "Boros Energy"


def test_black_lands_in_the_main_deck_are_a_mardu_mana_base(made):
    """The 8 of the 870 that stay Mardu: a main-deck Blood Crypt and Godless
    Shrine built for a black sideboard (Thoughtseize in 7 of them). The mana
    base is what a deck plays, so lands count where the sideboard does not."""
    conn, make = made
    did = make(BOROS_ENERGY + "1 Blood Crypt\n1 Godless Shrine\n",
               "2 Thoughtseize\n2 Surgical Extraction\n")
    assert A.classify_deck(conn, did, "modern")["archetype"] == "Mardu Energy"


PROBE_FMT = "probe-colours"
PROBE_EVENT = "probe-colours/event"


@pytest.fixture
def probe_field():
    """A throwaway format with its own definitions and three field decks, so
    `classify_all` runs for real without rewriting a single Modern label."""
    conn = db.connect()
    defs = [{"Name": "Energy", "IncludeColorInName": True, "Conditions": [
                {"Type": "InMainboard", "Cards": ["Ajani, Nacatl Pariah"]}]},
            {"Name": "Prowess", "IncludeColorInName": True, "Conditions": [
                {"Type": "InMainboard", "Cards": ["Monastery Swiftspear"]}]}]
    conn.executemany(
        "INSERT INTO corpus.archetype (format, name, kind, include_color, definition)"
        " VALUES (?, ?, 'archetype', 1, ?)",
        [(PROBE_FMT, d["Name"], json.dumps(d)) for d in defs])
    conn.execute("INSERT INTO corpus.meta_event (id, source, format, name, date, deck_count)"
                 " VALUES (?, 'probe', ?, 'Probe Colours', '2026-11-05', 3)",
                 (PROBE_EVENT, PROBE_FMT))
    boros = [("Ajani, Nacatl Pariah", "main"), ("Guide of Souls", "main"),
             ("Galvanic Discharge", "main"), ("Sacred Foundry", "main"),
             ("Mountain", "main"), ("Plains", "main")]
    decks = {
        "boros": boros + [("Surgical Extraction", "side")],
        "izzet": [("Monastery Swiftspear", "main"), ("Dragon's Rage Channeler", "main"),
                  ("Lightning Bolt", "main"), ("Mutagenic Growth", "main"),
                  ("Steam Vents", "main"), ("Island", "main"), ("Mountain", "main")],
        "mardu": boros + [("Blood Crypt", "main"), ("Godless Shrine", "main"),
                          ("Thoughtseize", "side")],
    }
    ids = {}
    for player, cards in decks.items():
        ids[player] = conn.execute("INSERT INTO corpus.meta_deck (event_id, player)"
                                   " VALUES (?, ?)", (PROBE_EVENT, player)).lastrowid
        for name, zone in cards:
            # The raw MTGO spelling, as the ingest stores it: a DFC by its front.
            conn.execute(
                "INSERT INTO corpus.meta_deck_card (deck_id, card_name, oracle_id, zone, count)"
                f" SELECT ?, ?, oracle_id, ?, 4 FROM corpus.card WHERE {PLAYABLE}",
                (ids[player], name, zone, name, name, *_NOT_PLAYABLE))
    conn.commit()
    yield conn, ids
    conn.execute("DELETE FROM corpus.meta_deck_card WHERE deck_id IN "
                 "(SELECT id FROM corpus.meta_deck WHERE event_id=?)", (PROBE_EVENT,))
    conn.execute("DELETE FROM corpus.meta_deck WHERE event_id=?", (PROBE_EVENT,))
    conn.execute("DELETE FROM corpus.meta_event WHERE id=?", (PROBE_EVENT,))
    conn.execute("DELETE FROM corpus.archetype WHERE format=?", (PROBE_FMT,))
    conn.commit()


def test_the_field_names_colours_from_the_main_deck_too(probe_field):
    """`classify_all` and `classify_deck` must read colours by one rule, or a
    member's Boros list is measured against a bucket its field twin is not in."""
    conn, ids = probe_field
    assert A.classify_all(conn, PROBE_FMT) == {"archetype": 3, "fallback": 0,
                                               "unmatched": 0}
    got = dict(conn.execute("SELECT player, archetype FROM corpus.meta_deck"
                            " WHERE event_id=?", (PROBE_EVENT,)).fetchall())
    assert got == {"boros": "Boros Energy", "izzet": "Izzet Prowess",
                   "mardu": "Mardu Energy"}


def test_classification_coverage_is_high():
    """A rising unmatched share means the definitions have gone stale."""
    conn = db.connect()
    rows = A.breakdown(conn, "modern", limit=500)
    unmatched = sum(r["decks"] for r in rows if r["kind"] == "unmatched")
    total = sum(r["decks"] for r in rows)
    assert total and unmatched / total < 0.15, f"unmatched {unmatched}/{total}"


def test_no_RECENT_ingested_deck_runs_a_banned_card():
    """Cross-validates the metagame ingest against Scryfall's ban list.

    Scoped to the most recent month on purpose. The original assertion was a
    flat zero, which only held while the ingest window happened to sit after
    the last ban announcement: ingesting May-August 2026 turned up 524 rows,
    all of them `Phlage, Titan of Fire's Fury` and `Lotus Field` in events
    dated 2026-05-01 to 05-18 -- decks that were legal on the day they were
    played, against a legality table that is necessarily current.

    The invariant that actually catches the bug this guards against (pulling
    the wrong format's events, or joining legality wrong) is that the NEWEST
    events run no banned cards, because those postdate every known ban.
    """
    conn = db.connect()
    latest = conn.execute(
        "SELECT MAX(date) FROM meta_event WHERE format='modern'").fetchone()[0]
    assert latest, "no modern events ingested"
    cutoff = latest[:8] + "01"                     # the first of the latest month
    rows = conn.execute("""SELECT m.card_name, COUNT(*) FROM meta_deck_card m
        JOIN legality l ON l.oracle_id=m.oracle_id
        JOIN meta_deck d ON d.id=m.deck_id JOIN meta_event e ON e.id=d.event_id
        WHERE e.format='modern' AND l.format='modern' AND l.status='banned'
          AND e.date >= ? GROUP BY m.card_name""", (cutoff,)).fetchall()
    assert not rows, f"banned cards in events since {cutoff}: {[tuple(r) for r in rows]}"

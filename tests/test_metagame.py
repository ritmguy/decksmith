"""Metagame ingest. The name-resolution cases are the ones that actually broke."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from decksmith import db, metagame


def test_mdfc_front_face_names_resolve():
    """MTGO publishes the front face; Scryfall stores 'Front // Back'.
    Indexing only the joined form left 3,718 cards unresolved in one month."""
    idx = metagame._name_index(db.connect())
    for name in ("Agadeem's Awakening", "Blightstep Pathway", "Beyeen Veil",
                 "Ajani, Nacatl Pariah"):
        assert metagame._resolve(idx, name), name


def test_slash_split_cards_resolve():
    idx = metagame._name_index(db.connect())
    assert metagame._resolve(idx, "Assault/Battery")
    assert metagame._resolve(idx, "Wear/Tear")


def test_plain_names_still_resolve():
    idx = metagame._name_index(db.connect())
    assert metagame._resolve(idx, "Lightning Bolt")
    assert metagame._resolve(idx, "lightning bolt")
    assert metagame._resolve(idx, "  Lightning Bolt  ")


def test_unknown_name_returns_none():
    idx = metagame._name_index(db.connect())
    assert metagame._resolve(idx, "Not A Real Card At All") is None


def test_result_parsing():
    assert metagame._parse_result("5-0") == (5, 0)
    assert metagame._parse_result("3-1") == (3, 1)
    assert metagame._parse_result("1st Place") == (None, None)
    assert metagame._parse_result(None) == (None, None)


def test_playrate_excludes_lands_from_mainboard():
    """Every deck runs lands; without the filter the mainboard list is a
    basic-land census rather than a metagame read."""
    conn = db.connect()
    rows = metagame.playrate(conn, "modern", "main", limit=10)
    names = {r["name"] for r in rows}
    assert not (names & {"Island", "Plains", "Mountain", "Forest", "Swamp"})


def test_shares_are_fractions_and_ordered():
    conn = db.connect()
    rows = metagame.playrate(conn, "modern", "side", limit=10)
    assert rows, "no metagame data ingested"
    assert all(0 < r["share"] <= 1 for r in rows)
    assert [r["share"] for r in rows] == sorted((r["share"] for r in rows), reverse=True)


# ------------------------------------------------------------------- trend

def test_trend_shares_sum_to_one_within_each_month():
    """Each month is its own denominator. Without that a share would be of the
    whole ingest, and a month with 900 decks would dwarf one with 40 for
    reasons that have nothing to do with the format."""
    conn = db.connect()
    t = metagame.trend(conn, "modern", limit=500)
    assert t["months"], "no metagame data ingested"
    for i, m in enumerate(t["months"]):
        total = sum(r["shares"][i] for r in t["rows"])
        assert abs(total - 1.0) < 1e-9, f"{m['month']} sums to {total}"


def test_trend_limit_trims_rows_not_the_denominator():
    """`limit` chooses which archetypes come back. If it also narrowed what
    they were divided by, every share would inflate as the limit dropped."""
    conn = db.connect()
    few = metagame.trend(conn, "modern", limit=3)
    everything = metagame.trend(conn, "modern", limit=500)
    assert len(few["rows"]) == 3
    assert ([r["archetype"] for r in few["rows"]]
            == [r["archetype"] for r in everything["rows"][:3]])
    assert few["rows"][0]["shares"] == everything["rows"][0]["shares"]


def test_trend_rows_align_with_the_month_columns():
    """The page indexes shares by column position, so a short row would slide
    a month's number under the wrong heading."""
    conn = db.connect()
    t = metagame.trend(conn, "modern", limit=6)
    for r in t["rows"]:
        assert len(r["shares"]) == len(r["counts"]) == len(t["months"])
        assert r["change"] == r["shares"][-1] - r["shares"][0]


def test_trend_on_a_format_with_no_events_is_empty():
    """Nothing ingested means no months to divide by -- empty, not a crash."""
    conn = db.connect()
    assert metagame.trend(conn, "pauper") == {
        "format": "pauper", "months": [], "rows": []}

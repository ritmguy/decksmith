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

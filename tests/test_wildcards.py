"""Wildcards (plans/brew.md D16) and the `printing.games` column they read.

Built on a small corpus written by the REAL `scryfall.ingest_printings` from
Scryfall-shaped rows, so the column `wildcards` reads is the one the ingest
writes. The live corpus has no Arena data on record until `ingest printings`
runs with migration 014, which is itself a case tested here.
"""
import gzip
import json
import re
import sqlite3
from pathlib import Path

import pytest

from decksmith import db, scryfall, wildcards

ROOT = Path(__file__).resolve().parent.parent

# oracle_id -> (name, type_line)
CARDS = {
    "o-myth": ("Mythic Thing", "Creature — Dragon"),
    "o-multi": ("Reprinted Thing", "Instant"),
    "o-promo": ("Promo Cheapened", "Instant"),
    "o-promo-only": ("Promo Only", "Artifact"),
    "o-paper": ("Paper Only", "Sorcery"),
    "o-null": ("Never Recorded", "Sorcery"),
    "o-special": ("Special Thing", "Enchantment"),
    "o-forest": ("Forest", "Basic Land — Forest"),
    "o-snow": ("Snow-Covered Island", "Basic Snow Land — Island"),
    "o-dual": ("Some Dual", "Land — Island Forest"),
    "o-common": ("Common Thing", "Creature — Elf"),
    # An Alchemy rebalance whose own printing predates `games` (Scryfall's
    # dumps dropped every rebalance on 2026-09-24), and its original.
    "o-a": ("A-Rebalanced Thing", "Creature — Cat"),
    "o-orig": ("Rebalanced Thing", "Creature — Cat"),
    "o-a-dfc": ("A-Front Face // A-Back Face", "Creature — Spirit // Enchantment"),
    "o-dfc": ("Front Face // Back Face", "Creature — Spirit // Enchantment"),
    "o-a-orphan": ("A-Nothing Behind It", "Sorcery"),
    # A token named like the original must not stand in for it.
    "o-token": ("Rebalanced Thing", "Token Creature — Cat"),
}


def _p(sid, oid, rarity, games, promo=False):
    d = {"id": sid, "oracle_id": oid, "name": CARDS[oid][0], "set": "tst",
         "set_name": "Test", "collector_number": sid, "rarity": rarity,
         "released_at": "2026-01-01", "lang": "en", "promo": promo,
         "reprint": False, "variation": False, "finishes": ["nonfoil"],
         "prices": {}}
    if games is not None:
        d["games"] = games
    return d


PRINTINGS = [
    _p("1", "o-myth", "mythic", ["arena", "paper"]),
    _p("2", "o-multi", "rare", ["arena"]),
    _p("3", "o-multi", "uncommon", ["arena", "mtgo", "paper"]),
    _p("4", "o-multi", "common", ["paper"]),           # cheaper, but not on Arena
    _p("5", "o-promo", "rare", ["arena", "paper"]),
    _p("6", "o-promo", "uncommon", ["arena"], promo=True),
    _p("7", "o-promo-only", "uncommon", ["arena"], promo=True),
    _p("8", "o-paper", "common", ["paper", "mtgo"]),
    _p("9", "o-null", "rare", None),
    _p("10", "o-special", "special", ["arena"]),
    _p("11", "o-forest", "common", ["arena", "paper"]),
    _p("12", "o-snow", "common", ["arena", "paper"]),
    _p("13", "o-dual", "rare", ["arena", "paper"]),
    _p("14", "o-common", "common", ["arena", "paper"]),
    _p("15", "o-a", "rare", None),
    _p("16", "o-orig", "uncommon", ["arena", "paper"]),
    _p("17", "o-a-dfc", "mythic", None),
    _p("18", "o-dfc", "rare", ["arena", "paper"]),
    _p("19", "o-a-orphan", "rare", None),
    _p("20", "o-token", "common", ["arena"]),
]


def _corpus(tmp_path, migrate=True, rows=PRINTINGS) -> sqlite3.Connection:
    conn = sqlite3.connect(tmp_path / "corpus.sqlite")
    db.init_schema(conn)
    if migrate:
        db.apply_migrations(conn)
    conn.executemany(
        "INSERT INTO card (oracle_id, name, type_line, layout) VALUES (?,?,?,?)",
        [(o, n, t, "token" if t.startswith("Token") else "normal")
         for o, (n, t) in CARDS.items()])
    conn.commit()
    if migrate:
        dump = tmp_path / "default_cards-test.jsonl.gz"
        with gzip.open(dump, "wt", encoding="utf-8") as fh:
            for r in rows:
                fh.write(json.dumps(r) + "\n")
        scryfall.ingest_printings(conn, dump)
    return conn


@pytest.fixture
def corpus(tmp_path):
    return _corpus(tmp_path)


# --------------------------------------------------------- printing.games

def test_ingest_printings_stores_games_as_json(corpus):
    games = dict(corpus.execute("SELECT scryfall_id, games FROM printing"))
    assert json.loads(games["3"]) == ["arena", "mtgo", "paper"]
    assert json.loads(games["8"]) == ["paper", "mtgo"]
    # No array from Scryfall is "not on record", never "on no platform".
    assert games["9"] is None


def test_reingesting_printings_updates_games(corpus, tmp_path):
    dump = tmp_path / "again.jsonl.gz"
    with gzip.open(dump, "wt", encoding="utf-8") as fh:
        fh.write(json.dumps(_p("8", "o-paper", "common", ["paper", "arena"])) + "\n")
    scryfall.ingest_printings(corpus, dump)
    assert json.loads(corpus.execute(
        "SELECT games FROM printing WHERE scryfall_id = '8'").fetchone()[0]) == [
            "paper", "arena"]


# ---------------------------------------------------------------- cost

def test_the_contract_keys_match_types_ts(corpus):
    got = wildcards.cost(corpus, [])
    assert got == {"mythic": 0, "rare": 0, "uncommon": 0, "common": 0, "unknown": 0}
    ts = (ROOT / "webapp" / "src" / "lib" / "types.ts").read_text()
    shape = re.search(r"export type Wildcards = \{([^}]*)\}", ts).group(1)
    assert set(re.findall(r"(\w+):", shape)) == set(got)


def test_the_cheapest_arena_printing_is_what_crafting_costs(corpus):
    """Rare and uncommon on Arena, common only in paper: uncommon."""
    assert wildcards.cost(corpus, [("o-multi", 4), ("o-myth", 2)]) == {
        "mythic": 2, "rare": 0, "uncommon": 4, "common": 0, "unknown": 0}


def test_a_promo_does_not_cheapen_a_card_with_a_regular_printing(corpus):
    """A promo is a reward, not a craft. Alone, it is all there is."""
    got = wildcards.cost(corpus, [("o-promo", 1), ("o-promo-only", 1)])
    assert (got["rare"], got["uncommon"]) == (1, 1)


def test_basic_lands_are_free_and_nonbasic_lands_are_not(corpus):
    got = wildcards.cost(corpus, [("o-forest", 12), ("o-snow", 8), ("o-dual", 4)])
    assert got == {"mythic": 0, "rare": 4, "uncommon": 0, "common": 0, "unknown": 0}


def test_no_arena_printing_on_record_is_unknown_never_guessed(corpus):
    """Paper-only, `games` NULL, and a rarity wildcards do not come in: the
    paper rarity is right there, and using it would be a confident guess."""
    got = wildcards.cost(corpus, [("o-paper", 2), ("o-null", 3), ("o-special", 1),
                                  ("o-nonexistent", 1)])
    assert got == {"mythic": 0, "rare": 0, "uncommon": 0, "common": 0, "unknown": 7}


def test_a_rebalance_costs_what_its_original_costs(corpus):
    """On Arena a rebalance is its original: that is what a wildcard crafts.
    Face by face for a double-faced one; a token of the same name is not an
    original; and with no original on record, unknown."""
    got = wildcards.cost(corpus, [("o-a", 4), ("o-a-dfc", 2), ("o-a-orphan", 1)])
    assert got == {"mythic": 0, "rare": 2, "uncommon": 4, "common": 0, "unknown": 1}


def test_copies_sum_across_zones_and_stop_at_a_playset(corpus):
    got = wildcards.cost(corpus, [("o-common", 3), ("o-common", 1), ("o-myth", 6)])
    assert (got["common"], got["mythic"]) == (4, 4)


def test_a_corpus_from_before_migration_014_reports_unknown(tmp_path):
    """The web app opens the corpus read-only and cannot migrate; until the
    next `decksmith ingest` there is no `games` column. Unknown, not a 500."""
    conn = _corpus(tmp_path, migrate=False)
    conn.execute("""INSERT INTO printing (scryfall_id, oracle_id, rarity)
                    VALUES ('x', 'o-myth', 'mythic')""")
    assert "games" not in {r[1] for r in conn.execute("PRAGMA table_info(printing)")}
    assert wildcards.cost(conn, [("o-myth", 4), ("o-forest", 20)])["unknown"] == 4


def test_the_live_copy_answers_without_raising():
    """Whatever state the corpus copy is in, an answer and never an error."""
    conn = db.connect()
    oids = [r[0] for r in conn.execute("SELECT oracle_id FROM card LIMIT 5")]
    got = wildcards.cost(conn, [(o, 1) for o in oids])
    assert sum(got.values()) <= 5


# ------------------------------------------------------------- deck_cost

def test_deck_cost_reads_main_side_and_commander_never_maybe(corpus, tmp_path):
    user = sqlite3.connect(":memory:")
    user.executescript(db.USER_SCHEMA_PATH.read_text())
    user.execute("ATTACH DATABASE ? AS corpus", (str(tmp_path / "corpus.sqlite"),))
    user.execute("INSERT INTO deck (id, name, format) VALUES (1, 'd', 'historic')")
    user.executemany(
        "INSERT INTO deck_card (deck_id, oracle_id, zone, quantity) VALUES (1,?,?,?)",
        [("o-myth", "main", 3), ("o-myth", "side", 1), ("o-common", "commander", 1),
         ("o-multi", "maybe", 4), ("o-forest", "main", 20)])
    assert wildcards.deck_cost(user, 1) == {
        "mythic": 4, "rare": 0, "uncommon": 0, "common": 1, "unknown": 0}

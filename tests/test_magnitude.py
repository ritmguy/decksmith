"""magnitude imports a co-worker's parse; these pin what it refuses to import.

Built on a synthetic magic.db rather than the real 544MB artifact, so the
gate's behaviour is tested on a machine that has never seen the file.
"""
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from decksmith import db, magnitude


ABILITY_COLS = ("card_name", "action", "units", "unit", "amount_kind",
                "assumed", "scales_with", "has_x")

# name, action, units, unit, amount_kind, assumed, scales_with, has_x
ROWS = [
    ("Sol Ring",       "ADD_MANA",     2.0, "mana",       "fixed", "",            "",             0),
    ("Divination",     "DRAW",         2.0, "cards",      "fixed", "",            "",             0),
    # Selvala's two abilities must split: the draw is real, the mana is a floor.
    ("Selvala",        "DRAW",         1.0, "cards",      "fixed", "",            "",             0),
    ("Selvala",        "ADD_MANA",     1.0, "mana",       "ref",   "1 this turn", "greatest power", 0),
    # Both read units=3.0 with amount_kind='none'. Only one is real.
    ("Hordeling",      "CREATE_TOKEN", 3.0, "1/1 tokens", "none",  "",            "",             0),
    ("Krenko",         "CREATE_TOKEN", 3.0, "1/1 tokens", "none",  "3 goblins",   "goblins",      0),
    ("March",          "CREATE_TOKEN", 2.0, "1/1 tokens", "none",  "X = 2",       "",             1),
    # Two abilities, same action: main face plus flashback.
    ("Lingering Souls", "CREATE_TOKEN", 2.0, "1/1 tokens", "fixed", "",           "",             0),
    ("Lingering Souls", "CREATE_TOKEN", 2.0, "1/1 tokens", "fixed", "",           "",             0),
    # Parsed, and simply has no ability of any imported kind.
    ("Lightning Bolt", "DEAL_DAMAGE",  3.0, "damage",     "fixed", "",            "",             0),
]


@pytest.fixture
def magic_db(tmp_path):
    p = tmp_path / "magic.db"
    c = sqlite3.connect(p)
    c.execute(f"CREATE TABLE ability_index ({','.join(ABILITY_COLS)})")
    c.execute("CREATE TABLE card_tag (oracle_name TEXT, tag TEXT)")
    c.executemany(f"INSERT INTO ability_index VALUES ({','.join('?'*len(ABILITY_COLS))})", ROWS)
    c.commit(); c.close()
    return p


@pytest.fixture
def corpus(tmp_path):
    p = tmp_path / "corpus.sqlite"
    c = sqlite3.connect(p)
    c.executescript("""
        CREATE TABLE card (oracle_id TEXT PRIMARY KEY, name TEXT, layout TEXT,
                           type_line TEXT);
        CREATE TABLE deck_card (deck_id INT, oracle_id TEXT, zone TEXT, quantity INT);
    """)
    c.executescript((Path(__file__).resolve().parent.parent / "sql" / "009_magnitude.sql").read_text())
    names = ["Sol Ring", "Divination", "Selvala", "Hordeling", "Krenko", "March",
             "Lingering Souls", "Lightning Bolt", "Panharmonicon"]
    c.executemany("INSERT INTO card VALUES (?,?,'normal','Artifact')",
                  [(f"oid-{n}", n) for n in names])
    # The collision family: a token row sharing a real card's name.
    c.execute("INSERT INTO card VALUES ('oid-tok','Sol Ring','token','Artifact')")
    # An ambiguity the layout filter cannot resolve -- two playable cards, one name.
    c.executemany("INSERT INTO card VALUES (?,?,'normal','Artifact')",
                  [("oid-amb1", "Everythingamajig"), ("oid-amb2", "Everythingamajig")])
    c.executemany("INSERT INTO deck_card VALUES (1,?,'main',?)",
                  [("oid-Sol Ring", 1), ("oid-Divination", 4), ("oid-Selvala", 1),
                   ("oid-Hordeling", 1), ("oid-Krenko", 1), ("oid-Panharmonicon", 1)])
    # A land carrying a printed mana ability -- Command Tower's shape. It must
    # NOT reach a ramp total: 15 of deck 196's 21 ADD_MANA cards are lands.
    c.execute("INSERT INTO card VALUES ('oid-Tower','Command Tower','normal','Land')")
    c.execute("INSERT INTO deck_card VALUES (1,'oid-Tower','main',1)")
    c.execute("""CREATE TABLE card_predicate (oracle_id TEXT, predicate TEXT,
                 role TEXT, value TEXT, confidence REAL, source TEXT, version INT)""")
    c.executemany("INSERT INTO card_predicate VALUES (?,?,'is',NULL,1.0,'t',1)",
                  [("oid-Sol Ring", "ramp"), ("oid-Selvala", "ramp"),
                   ("oid-Panharmonicon", "ramp"), ("oid-Tower", "ramp"),
                   ("oid-Divination", "card_advantage")])
    c.commit()
    return c


def test_gate_holds_back_declared_assumptions(corpus, magic_db):
    """Krenko ("create X tokens", assumed "3 goblins") and Hordeling Outburst
    ("create three tokens") both read units=3.0, amount_kind='none'. Only the
    `assumed`/`scales_with`/`has_x` triple tells them apart."""
    magnitude.import_from(corpus, magic_db)
    got = dict(corpus.execute(
        "SELECT oracle_id, units FROM card_magnitude WHERE action='CREATE_TOKEN'"))
    assert got["oid-Hordeling"] == 3.0
    assert got["oid-Krenko"] is None, "an invented 3 must not be summable"
    assert got["oid-March"] is None, "X = 2 must not be summable"


def test_one_card_can_be_measurable_and_not(corpus, magic_db):
    """Selvala draws exactly one card and taps for a number nobody can know."""
    magnitude.import_from(corpus, magic_db)
    rows = dict(corpus.execute(
        "SELECT action, units FROM card_magnitude WHERE oracle_id='oid-Selvala'"
        " AND action IN ('DRAW','ADD_MANA')"))
    assert rows["DRAW"] == 1.0
    assert rows["ADD_MANA"] is None


def test_abilities_of_one_action_sum(corpus, magic_db):
    """Lingering Souls makes two Spirits, then two more off flashback."""
    magnitude.import_from(corpus, magic_db)
    u, n = corpus.execute(
        "SELECT units, abilities FROM card_magnitude"
        " WHERE oracle_id='oid-Lingering Souls' AND action='CREATE_TOKEN'").fetchone()
    assert (u, n) == (4.0, 2)


def test_unparsed_card_is_unknown_not_zero(corpus, magic_db):
    """magic.db's ability build is truncated -- 4,237 text-bearing cards never
    got parsed. Panharmonicon is one. It must have no `_indexed` marker, so a
    reader can tell "never looked at" from "looked at, makes no mana"."""
    magnitude.import_from(corpus, magic_db)
    marker = corpus.execute(
        "SELECT COUNT(*) FROM card_magnitude WHERE oracle_id=? AND action=?",
        ("oid-Panharmonicon", magnitude.INDEXED)).fetchone()[0]
    assert marker == 0
    assert magnitude.unindexed(corpus, 1) == 2   # Panharmonicon + Command Tower
    # Lightning Bolt WAS parsed and simply makes no mana -- that is a real zero.
    assert corpus.execute(
        "SELECT COUNT(*) FROM card_magnitude WHERE oracle_id=? AND action=?",
        ("oid-Lightning Bolt", magnitude.INDEXED)).fetchone()[0] == 1


def test_name_index_drops_tokens_and_ambiguity(corpus):
    """Resolution happens once, at import. A token sharing a real card's name
    must not win, and a name with two playable cards is dropped, not guessed."""
    idx = magnitude.name_index(corpus)
    assert idx["Sol Ring"] == "oid-Sol Ring"
    assert "Everythingamajig" not in idx


def test_role_magnitude_multiplies_by_copies(corpus, magic_db):
    """4 Divinations is 8 cards, not 2 -- but only where copies are the unit.
    Commander counts distinct cards, constructed counts copies, and this
    follows `role_counts` on both."""
    magnitude.import_from(corpus, magic_db)
    singleton = magnitude.role_magnitude(corpus, 1, ROLES, version=1)
    assert singleton["card_advantage"]["units"] == 2.0    # one Divination
    copies = magnitude.role_magnitude(corpus, 1, ROLES, copies=True, version=1)
    assert copies["card_advantage"]["units"] == 8.0       # 4 x 2 cards


def test_mixed_token_sizes_do_not_borrow_one_label(corpus, magic_db):
    """A deck making bodies of three sizes is not making "5 0/1 tokens"; the
    count is the answer and the size is not one number."""
    corpus.execute("INSERT INTO card VALUES"
                   " ('oid-Bitterblossom','Bitterblossom','normal','Enchantment')")
    corpus.execute("INSERT INTO deck_card VALUES (1,'oid-Bitterblossom','main',1)")
    corpus.executemany("INSERT INTO card_predicate VALUES (?,?,'is',NULL,1.0,'t',1)",
                       [("oid-Bitterblossom", "token_maker"), ("oid-Hordeling", "token_maker")])
    c = sqlite3.connect(magic_db)
    c.execute(f"INSERT INTO ability_index VALUES ({','.join('?'*len(ABILITY_COLS))})",
              ("Bitterblossom", "CREATE_TOKEN", 1.0, "1/1 Faerie tokens", "fixed", "", "", 0))
    c.commit(); c.close()
    magnitude.import_from(corpus, magic_db)
    m = magnitude.role_magnitude(corpus, 1, ("token_maker",), version=1)
    assert m["token_maker"]["units"] == 4.0      # 3 Goblins + 1 Faerie
    assert m["token_maker"]["unit"] is None      # two sizes, so no one label


def test_whole_deck_totals_are_not_offered(corpus, magic_db):
    """`deck_totals` was deleted, not merely left unwired: it omitted every
    BASIC land (their mana ability is intrinsic, so there is no text to parse)
    while reporting `unknown: 0`. Nothing may reintroduce a per-action total
    with no role or type to scope it -- the scope is what makes `unknown`
    mean anything."""
    assert not hasattr(magnitude, "deck_totals")


def test_value_model_columns_are_not_imported():
    """per_mana / per_horizon / uses / toll are left behind on purpose: 846
    cards score a symmetric trigger entirely to `you`, and game length is
    hardcoded at 5-6 turns. Nothing here may quietly start reading them."""
    src = (Path(__file__).resolve().parent.parent / "decksmith" / "magnitude.py").read_text()
    body = src.split('"""', 2)[2]  # skip the module docstring, which names them
    for banned in ("per_mana", "per_horizon", "per_gated", "toll", "cost_total"):
        assert banned not in body, f"{banned} must not be read"


ROLES = ("ramp", "card_advantage")


def test_role_magnitude_is_scoped_to_the_role_and_excludes_lands(corpus, magic_db):
    """Summing every ADD_MANA row answers a different question: 15 of deck
    196's 21 such cards are LANDS. "Your ramp makes N mana" counts ramp."""
    magnitude.import_from(corpus, magic_db)
    # Tower is annotated ramp but is a land, so role_counts drops it and so
    # must this -- otherwise the two numbers printed side by side disagree.
    m = magnitude.role_magnitude(corpus, 1, ROLES, version=1)
    assert m["ramp"]["units"] == 2.0          # Sol Ring only; Tower excluded
    assert m["ramp"]["cards"] == 1
    assert m["ramp"]["unknown"] == 2          # Selvala (held), Panharmonicon (unparsed)


def test_role_magnitude_denominator_matches_role_counts(corpus, magic_db):
    """`6 measured, 7 unknown` has to add up to the 13 beside it. That is the
    one thing a reader will check, so the two queries share a shape."""
    magnitude.import_from(corpus, magic_db)
    m = magnitude.role_magnitude(corpus, 1, ROLES, version=1)
    for role, v in m.items():
        want = corpus.execute("""
            SELECT COUNT(DISTINCT dc.oracle_id) FROM deck_card dc
            JOIN card c ON c.oracle_id=dc.oracle_id
            JOIN card_predicate p ON p.oracle_id=dc.oracle_id AND p.predicate=?
            WHERE dc.deck_id=1 AND c.type_line NOT LIKE '%Land%'""", (role,)).fetchone()[0]
        assert v["cards"] + v["unknown"] == want, role


def test_unknown_covers_all_three_reasons(corpus, magic_db):
    """Held by the gate, filled by another mechanism, or never parsed -- all
    three mean "cannot price this card" to a reader, and all must count."""
    magnitude.import_from(corpus, magic_db)
    m = magnitude.role_magnitude(corpus, 1, ROLES, version=1)
    assert m["ramp"]["unknown"] == 2 and m["ramp"]["units"] == 2.0


def test_missing_card_magnitude_is_graceful_not_fatal(corpus, magic_db):
    """A corpus built before migration 009, or whose owner never received
    magic.db, must still render a role budget -- just without the clause."""
    magnitude.import_from(corpus, magic_db)
    corpus.execute("DROP TABLE card_magnitude")
    corpus.commit()
    assert magnitude.role_magnitude(corpus, 1, ROLES, version=1) == {}


def test_roles_with_no_mechanical_counterpart_are_absent(corpus, magic_db):
    """`counterspell` reads 1.0 on every row and `tutor`'s units are a
    search-breadth guess. Neither gets a clause; they are not in ROLE_ACTION."""
    magnitude.import_from(corpus, magic_db)
    m = magnitude.role_magnitude(corpus, 1, ("tutor", "counterspell", "removal_spot"),
                                 version=1)
    assert m == {}

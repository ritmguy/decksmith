"""magnitude imports a co-worker's parse; these pin what it refuses to import.

Built on a synthetic magic.db rather than the real 544MB artifact, so the
gate's behaviour is tested on a machine that has never seen the file.
"""
import sqlite3
from pathlib import Path

import pytest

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
    # `zone_from` carries a DEFAULT so the row tuples below stay positional
    # against ABILITY_COLS. Only recursion ever needed a non-'none' value, and
    # recursion is deliberately unmapped -- see the rejection note in
    # magnitude.py.
    c.execute(f"CREATE TABLE ability_index ({','.join(ABILITY_COLS)},"
              " zone_from TEXT DEFAULT 'none')")
    c.execute("CREATE TABLE card_tag (oracle_name TEXT, tag TEXT)")
    c.executemany(f"INSERT INTO ability_index ({','.join(ABILITY_COLS)})"
              f" VALUES ({','.join('?'*len(ABILITY_COLS))})", ROWS)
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
    # EVERY magnitude migration, in order -- 010 recreates the table 009
    # made, so naming one file froze the fixture a schema behind and every
    # test failed on `no such column: zone_from`.
    for f in sorted((Path(__file__).resolve().parent.parent / "sql")
                    .glob("0*_magnitude*.sql")):
        c.executescript(f.read_text())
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


# --- recovered from the JSON readings (2026-09-18) ---------------------------

def _eff(action, **kw):
    return {"action": action, "amount": {"kind": "none"}, "count": {"kind": "none"},
            "zone_from": "none", **kw}


def _reading(*effects):
    import json
    return json.dumps({"abilities": [{"kind": "spell", "effects": list(effects)}]})


@pytest.mark.parametrize("effect,units,unit", [
    (_eff("ADD_MANA", amount={"kind": "fixed", "value": 2}), 2.0, "mana"),          # Sol Ring
    (_eff("DRAW", amount={"kind": "fixed", "value": 2}), 2.0, "cards"),             # Divination
    (_eff("CREATE_TOKEN", count={"kind": "fixed", "value": 3},                        # Hordeling Outburst
          token={"name": "Goblin", "power": 1, "toughness": 1}), 3.0, "1/1 tokens"),
    (_eff("CREATE_TOKEN", token={"name": "Treasure"}), 1.0, "Treasure tokens"),      # "create a Treasure"
    (_eff("BUFF", stat={"power": 1, "toughness": 1}), 2.0, "stat points"),          # Glorious Anthem
    # Held, never guessed:
    (_eff("CREATE_TOKEN", count={"kind": "ref", "value": 1},                          # Krenko: "create X"
          token={"name": "Goblin", "power": 1, "toughness": 1}), None, "1/1 tokens"),
    (_eff("ADD_MANA", amount={"kind": "ref", "value": 1}), None, "mana"),            # Selvala
    (_eff("DRAW", amount={"kind": "x"}), None, "cards"),
    (_eff("BUFF", amount={"kind": "ref"}, stat={"power": "X", "toughness": "X"}), None, "stat points"),
    (_eff("DRAW", amount={"kind": "fixed", "value": 2}, modal_group=0), None, "cards"),   # one MODE of several
])
def test_a_reading_gives_the_same_quantity_the_index_would(effect, units, unit):
    """The mapping was measured against every card BOTH sources cover,
    2026-09-18, before the modal hold was added on top: ADD_MANA 99.2%, BUFF
    98.4%, DRAW 97.3%, GAIN_LIFE 95.6%, CREATE_TOKEN 90.0% -- and the token
    disagreements are mostly the index holding a number the card states
    plainly (Deadly Dispute makes one Treasure)."""
    ((_, _, got, got_unit),) = magnitude.from_reading(_reading(effect))
    assert (got, got_unit) == (units, unit)


def test_cards_the_index_never_reached_are_recovered_from_their_reading(corpus, magic_db):
    """The index build stopped three runs early. 4,215 cards have a reading and
    no index rows; they were reported "never parsed" and counted as unknown
    under every role budget."""
    c = sqlite3.connect(magic_db)
    c.execute("CREATE TABLE card_reading_current (card_name TEXT, payload TEXT)")
    c.executemany("INSERT INTO card_reading_current VALUES (?,?)", [
        # Read, never indexed: recovered.
        ("Panharmonicon", _reading(_eff("ADD_MANA", amount={"kind": "fixed", "value": 3}))),
        # Indexed at 2 mana. Its reading says 9 and must NOT be read: the index
        # stays the source for what it covers, so nothing on a page moves.
        ("Sol Ring", _reading(_eff("ADD_MANA", amount={"kind": "fixed", "value": 9}))),
    ])
    c.commit(); c.close()
    got = magnitude.import_from(corpus, magic_db)
    assert got["recovered"] == 1
    row = lambda oid: corpus.execute(
        "SELECT units, source FROM card_magnitude WHERE oracle_id=? AND action='ADD_MANA'", (oid,)).fetchone()
    assert row("oid-Panharmonicon") == (3.0, "magic.db:magic.db#reading")
    assert row("oid-Sol Ring")[0] == 2.0
    # ...and it is now "read", which is what moves it out of `unknown`.
    assert corpus.execute("SELECT COUNT(*) FROM card_magnitude WHERE oracle_id='oid-Panharmonicon'"
                          " AND action=?", (magnitude.INDEXED,)).fetchone()[0] == 1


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
    c.execute(f"INSERT INTO ability_index ({','.join(ABILITY_COLS)})"
              f" VALUES ({','.join('?'*len(ABILITY_COLS))})",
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
    assert m["ramp"]["elsewhere"] == 0        # neither ramps by another mechanism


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


def test_buff_counts_stat_points_and_holds_back_the_scaling_ones(corpus, magic_db):
    """`anthem` -> BUFF is the fifth action, taken 2026-09-12. Its unit is
    STAT POINTS uniformly across all 4,191 rows, so +1/+1 is 2 and +2/+2 is 4 --
    the only one of these that tells five small anthems from two large ones.
    Coat of Arms ("+1/+1 for each other creature") must not be summed."""
    corpus.executemany("INSERT INTO card VALUES (?,?,'normal','Enchantment')",
                       [("oid-Anthem", "Glorious Anthem"), ("oid-Coat", "Coat of Arms")])
    corpus.executemany("INSERT INTO deck_card VALUES (1,?,'main',1)",
                       [("oid-Anthem",), ("oid-Coat",)])
    corpus.executemany("INSERT INTO card_predicate VALUES (?,'anthem','is',NULL,1.0,'t',1)",
                       [("oid-Anthem",), ("oid-Coat",)])
    c = sqlite3.connect(magic_db)
    c.executemany(f"INSERT INTO ability_index ({','.join(ABILITY_COLS)})"
              f" VALUES ({','.join('?'*len(ABILITY_COLS))})", [
        ("Glorious Anthem", "BUFF", 2.0, "stat points", "none", "", "", 0),
        ("Coat of Arms", "BUFF", 6.0, "stat points", "ref", "", "each other creature", 0),
    ])
    c.commit(); c.close()
    magnitude.import_from(corpus, magic_db)
    m = magnitude.role_magnitude(corpus, 1, ("anthem",), version=1)["anthem"]
    assert m["units"] == 2.0, "Coat of Arms scales; it must not be summed"
    assert m["cards"] == 1 and m["unknown"] == 1


def test_nothing_measurable_reports_null_not_zero(corpus, magic_db):
    """Deck 192 runs two anthems and neither carries a summable quantity.
    `0 stat points from 0` would state a measurement of zero where there is no
    measurement -- the one thing this module exists to avoid."""
    corpus.execute("INSERT INTO card VALUES ('oid-Coat','Coat of Arms','normal','Enchantment')")
    corpus.execute("INSERT INTO deck_card VALUES (1,'oid-Coat','main',1)")
    corpus.execute("INSERT INTO card_predicate VALUES ('oid-Coat','anthem','is',NULL,1.0,'t',1)")
    c = sqlite3.connect(magic_db)
    c.execute(f"INSERT INTO ability_index ({','.join(ABILITY_COLS)})"
              f" VALUES ({','.join('?'*len(ABILITY_COLS))})",
              ("Coat of Arms", "BUFF", 6.0, "stat points", "ref", "", "each other creature", 0))
    c.commit(); c.close()
    magnitude.import_from(corpus, magic_db)
    m = magnitude.role_magnitude(corpus, 1, ("anthem",), version=1)["anthem"]
    assert m["units"] is None and m["cards"] == 0 and m["unknown"] == 1


def test_another_mechanism_is_not_the_same_as_unknown(corpus, magic_db):
    """True Conviction is an anthem that grants double strike and lifelink and
    ZERO stat points -- parsed, understood, and simply not a stat buff. Calling
    it "unknown" on screen would claim we failed to measure something we read
    perfectly well. Same shape as a fetchland under `ramp`."""
    corpus.execute("INSERT INTO card VALUES"
                   " ('oid-TC','True Conviction','normal','Enchantment')")
    corpus.execute("INSERT INTO deck_card VALUES (1,'oid-TC','main',1)")
    corpus.execute("INSERT INTO card_predicate VALUES"
                   " ('oid-TC','anthem','is',NULL,1.0,'t',1)")
    c = sqlite3.connect(magic_db)
    c.execute(f"INSERT INTO ability_index ({','.join(ABILITY_COLS)})"
              f" VALUES ({','.join('?'*len(ABILITY_COLS))})",
              ("True Conviction", "GRANT_KEYWORD", 1.0, "keywords", "none", "", "", 0))
    c.commit(); c.close()
    magnitude.import_from(corpus, magic_db)
    m = magnitude.role_magnitude(corpus, 1, ("anthem",), version=1)["anthem"]
    assert m["elsewhere"] == 1, "parsed, and does the role another way"
    assert m["unknown"] == 0, "nothing here is unknown"


def test_recursion_is_not_mapped_and_that_is_deliberate():
    """`RETURN_TO_BATTLEFIELD`'s units are a VALUATION, not a count: 237 of its
    undeclared graveyard rows return a creature and read 4.0, while the 1.0
    rows are lands. Animate Dead returns one creature and reads 4. Summing that
    against `RETURN_TO_HAND`'s honest 1-per-card is the `unit='cards'` merge
    that put Tome Scour above every draw spell.

    Pinned because recursion is the most attractive remaining candidate -- 2,391
    cards, 47.8% with a summable graveyard row -- and the reason it fails is
    invisible unless you check a card by hand."""
    assert "recursion" not in magnitude.ROLE_ACTION
    for action in ("RETURN_TO_BATTLEFIELD", "PUT_ONTO_BATTLEFIELD"):
        assert action not in magnitude.ACTIONS, action


def test_every_mapped_action_has_a_hand_verified_anchor():
    """The gate guards DECLARED uncertainty only -- `assumed` was empty on all
    507 of the rows above. The only defence is checking one known card per
    action, so a new mapping cannot be added without one."""
    anchors = {"ADD_MANA": "Sol Ring", "DRAW": "Divination",
               "CREATE_TOKEN": "Hordeling Outburst", "BUFF": "Glorious Anthem",
               "GAIN_LIFE": None}
    for spec in magnitude.ROLE_ACTION.values():
        for action in spec.actions:
            assert action in anchors, f"{action} has no hand-verified anchor"

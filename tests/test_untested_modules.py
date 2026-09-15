"""Cover the four modules no test ever imported.

Measured 2026-09-11: `mtgjson`, `spellbook`, `sheet` and `annotation_agreement`
(renamed from `validate`) appeared in no test file, so the precon ingest, the
combo ingest, the deck-sheet grouping and the rule-vs-LLM comparison were all
wholly untested. These cover the parts that can be exercised without a network
call -- the pure shaping functions and the SQL, against synthetic rows.
"""
import json
import pathlib
import sqlite3

import pytest

from decksmith import annotation_agreement, mtgjson, sheet, spellbook


# --------------------------------------------------------------------- sheet

def _card(name, type_line, zone="main", qty=1, mv=2.0):
    return {"name": name, "type_line": type_line, "zone": zone,
            "quantity": qty, "mana_value": mv}


def test_sheet_buckets_by_front_face_and_zone():
    """Land wins over Creature so Dryad Arbor files where a sheet expects it,
    and the FRONT face decides -- the same rule `cards.casts_as_spell` keeps."""
    assert sheet.bucket(_card("Dryad Arbor", "Land Creature — Forest Dryad")) == "Lands"
    assert sheet.bucket(_card("Meren", "Legendary Creature — Human", zone="commander")) == "Commander"
    assert sheet.bucket(_card("Orim's Chant", "Instant", zone="side")) == "Sideboard"
    assert sheet.bucket(_card("X", "Instant", zone="maybe")) == "Maybeboard"
    # A back-face land is still whatever its front face is.
    assert sheet.bucket(_card("Agadeem's Awakening", "Sorcery // Land")) == "Sorceries"


def test_sheet_groups_are_ordered_and_counted_in_copies():
    rows = [_card("Meren", "Legendary Creature — Human", zone="commander"),
            _card("Forest", "Basic Land — Forest", qty=10),
            _card("Bolt", "Instant", qty=4)]
    g = sheet.groups(rows)
    assert [x["label"] for x in g] == ["Commander", "Instants", "Lands"]
    assert [x["n"] for x in g] == [1, 4, 10], "n counts COPIES, not rows"


def test_sheet_curve_excludes_lands_and_folds_seven_plus():
    rows = [_card("Forest", "Basic Land — Forest", qty=10, mv=0.0),
            _card("Bolt", "Instant", qty=4, mv=1.0),
            _card("Emrakul", "Legendary Creature — Eldrazi", qty=1, mv=15.0)]
    c = sheet.curve(rows)
    assert c["buckets"][0] == 0, "10 Forests must not land in the 0-drop column"
    assert c["buckets"][1] == 4
    assert c["buckets"][7] == 1, "15 mana folds into 7+"


# ------------------------------------------------------------------- mtgjson

def test_mtgjson_cards_reads_oracle_ids_and_skips_rows_without_one():
    """MTGJSON nests the id under `identifiers.scryfallOracleId`; a section
    entry missing it is a token or a placeholder, not a card."""
    section = [
        {"identifiers": {"scryfallOracleId": "abc"}, "count": 3},
        {"identifiers": {}, "count": 1},          # no oracle id -> dropped
        {"count": 2},                             # no identifiers at all
        {"identifiers": {"scryfallOracleId": "def"}},   # count defaults to 1
    ]
    assert mtgjson._cards(section) == [("abc", 3), ("def", 1)]


def test_mtgjson_cards_handles_an_absent_section():
    """A precon with no sideboard sends null, not []."""
    assert mtgjson._cards(None) == []


# ----------------------------------------------------------------- spellbook

def test_spellbook_ingest_is_idempotent_and_skips_unknown_cards(tmp_path):
    """The combo ingest had no test at all. Built on the REAL schema via
    `db.apply_migrations`, not a hand-written copy that can drift from it."""
    from decksmith import db
    bulk = tmp_path / "variants.json"
    bulk.write_text(json.dumps({"variants": [
        {"id": "1-2", "status": "OK", "identity": "BG", "bracketTag": "Spicy",
         "uses": [{"card": {"oracleId": "oid-a"}, "quantity": 1},
                  {"card": {"oracleId": "oid-b"}, "quantity": 1}],
         "produces": [{"feature": {"name": "Infinite mana"}}],
         "legalities": {"commander": True}, "manaValueNeeded": 4},
        # Every card unknown to the corpus -> the whole combo is skipped, not
        # written with a dangling oracle_id.
        {"id": "ghost", "status": "OK",
         "uses": [{"card": {"oracleId": "not-in-corpus"}, "quantity": 1}],
         "produces": [{"feature": {"name": "Infinite turns"}}],
         "legalities": {"commander": True}, "manaValueNeeded": 2},
    ]}))
    conn = sqlite3.connect(tmp_path / "c.sqlite")
    conn.executescript((pathlib.Path(__file__).resolve().parent.parent
                        / "sql" / "schema.sql").read_text())
    db.apply_migrations(conn)
    conn.executemany("INSERT INTO card (oracle_id, name) VALUES (?,?)",
                     [("oid-a", "A"), ("oid-b", "B")])
    conn.commit()

    first = spellbook.ingest(conn, bulk)
    assert first["combos"] == 1, first
    assert first["skipped_no_card"] == 1, "a combo of unknown cards is not a combo"
    assert conn.execute("SELECT COUNT(*) FROM combo_card").fetchone()[0] == 2

    again = spellbook.ingest(conn, bulk)
    assert again["combos"] == 1
    assert conn.execute("SELECT COUNT(*) FROM combo").fetchone()[0] == 1, \
        "a re-ingest must not double the corpus"


def test_a_missing_bulk_file_changes_nothing(tmp_path):
    """The 2026-09-13 cron run: no file, tables emptied first, 0 combos live.
    A refresh that cannot read its input must leave the old combos alone."""
    from decksmith import db
    conn = sqlite3.connect(tmp_path / "c.sqlite")
    conn.executescript((pathlib.Path(__file__).resolve().parent.parent
                        / "sql" / "schema.sql").read_text())
    db.apply_migrations(conn)
    conn.execute("INSERT INTO combo (id, status) VALUES ('keep-me', 'OK')")
    conn.commit()
    for missing in (tmp_path / "nope.json", tmp_path):
        with pytest.raises(FileNotFoundError):
            spellbook.ingest(conn, missing)
    assert conn.execute("SELECT COUNT(*) FROM combo").fetchone()[0] == 1


def test_the_bulk_file_follows_decksmith_raw(monkeypatch, tmp_path):
    """Built from the source tree, it pointed at `/app/data/raw` inside the
    image while every other bulk file honoured DECKSMITH_RAW (`/data/raw`).
    On the host the two paths coincide, so comparing them there passed against
    the broken code -- verified. Set the variable and re-import instead."""
    import importlib
    from decksmith import scryfall
    monkeypatch.setenv("DECKSMITH_RAW", str(tmp_path))
    try:
        importlib.reload(scryfall)
        importlib.reload(spellbook)
        assert spellbook.BULK == tmp_path / "cs_variants.json"
    finally:
        monkeypatch.delenv("DECKSMITH_RAW")
        importlib.reload(scryfall)
        importlib.reload(spellbook)


# ------------------------------------------------------- annotation_agreement

def _agreement_db():
    conn = sqlite3.connect(":memory:")
    conn.executescript("""
        CREATE TABLE card (oracle_id TEXT PRIMARY KEY, name TEXT, oracle_text TEXT);
        CREATE TABLE card_predicate (oracle_id TEXT, predicate TEXT, role TEXT,
            value TEXT, confidence REAL, source TEXT, version INTEGER);
    """)
    conn.executemany("INSERT INTO card VALUES (?,?,?)",
                     [("o1", "A", ""), ("o2", "B", ""), ("o3", "C", "")])
    rows = [
        # v1 rules
        ("o1", "tutor_broad", 1), ("o2", "tutor_broad", 1),
        # the LLM pass: o1 agrees, o3 is LLM-only, o2 is rules-only
        ("o1", "tutor", 18), ("o3", "tutor", 18),
        ("o1", "_annotated", 18), ("o2", "_annotated", 18), ("o3", "_annotated", 18),
    ]
    conn.executemany(
        "INSERT INTO card_predicate VALUES (?,?,'is',NULL,1.0,'t',?)", rows)
    conn.commit()
    return conn


def test_agreement_is_scoped_to_cards_the_llm_pass_actually_covered():
    """Comparing against the whole corpus would count rule hits on cards the
    model never saw -- which is what `annotated()` exists to prevent."""
    conn = _agreement_db()
    assert annotation_agreement.annotated(conn) == {"o1", "o2", "o3"}


def test_counts_excludes_the_annotated_marker():
    conn = _agreement_db()
    assert "_annotated" not in annotation_agreement.counts(conn, 18)
    assert annotation_agreement.counts(conn, 18) == {"tutor": 2}

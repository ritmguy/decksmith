"""Pasted-decklist import: the web's answer to `decksmith import`.

The parser is tested without a corpus (it is pure), the importer against the
test copy. The dialects covered are the ones a pod actually pastes: Moxfield
sections, Arena "(SET) 123" suffixes, MTGO "SB:", Archidekt markers.
"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from decksmith import db, edit as E  # noqa: E402

assert "decksmith-test-" in str(db.CORPUS_PATH), (
    f"refusing to run against {db.CORPUS_PATH} -- conftest did not isolate the DB")


# -------------------------------------------------------------------- parse

def test_parse_reads_sections_and_quantities():
    got = E.parse_decklist(
        "Commander\n1 Aurelia, Exemplar of Justice\n\n"
        "Deck\n4x Lightning Bolt\nSol Ring\n\n"
        "Sideboard\n2 Rest in Peace\n")
    assert (1, "Aurelia, Exemplar of Justice", "commander") in got
    assert (4, "Lightning Bolt", "main") in got
    assert (1, "Sol Ring", "main") in got
    assert (2, "Rest in Peace", "side") in got


def test_parse_strips_export_noise():
    """Arena printing suffixes, foil stars, category tags, comments."""
    got = E.parse_decklist(
        "1 Sol Ring (C21) 125 *F*\n"
        "1 Arcane Signet [Ramp]\n"
        "SB: 1 Rest in Peace\n"
        "1 Kodama of the East Tree *CMDR*\n"
        "# a comment\n// another\n")
    assert (1, "Sol Ring", "main") in got
    assert (1, "Arcane Signet", "main") in got
    assert (1, "Rest in Peace", "side") in got
    assert (1, "Kodama of the East Tree", "commander") in got
    assert len(got) == 4


def test_parse_skips_arena_about_block():
    got = E.parse_decklist("About\nName Boros Burn\n\nDeck\n4 Lightning Bolt\n")
    assert got == [(4, "Lightning Bolt", "main")]


# ------------------------------------------------------------------- import

def test_import_creates_a_deck_that_audits():
    """The loop the feature exists for: paste a list, get an audited deck."""
    from decksmith import audit as A
    conn = db.connect()
    r = E.import_text(conn, "Pasted", "commander",
                      "Commander\n1 Aurelia, Exemplar of Justice\n"
                      "Deck\n1 Sol Ring\n1 Arcane Signet\n30 Mountain\n")
    assert r["unresolved"] == []
    assert r["commander"] == "Aurelia, Exemplar of Justice"
    assert r["cards"] == 33
    row = conn.execute("SELECT zone FROM deck_card dc JOIN card c USING(oracle_id)"
                       " WHERE deck_id=? AND c.name LIKE 'Aurelia,%'",
                       (r["deck_id"],)).fetchone()
    assert row[0] == "commander"
    assert A.audit(conn, r["deck_id"])          # findings render, not a crash
    conn.execute("DELETE FROM deck WHERE id=?", (r["deck_id"],)); conn.commit()


def test_import_reports_the_typo_instead_of_failing():
    conn = db.connect()
    r = E.import_text(conn, "Typos", "commander",
                      "1 Sol Ring\n1 Lighming Bolt\n")
    assert r["cards"] == 1
    assert r["unresolved"] == ["Lighming Bolt"]
    conn.execute("DELETE FROM deck WHERE id=?", (r["deck_id"],)); conn.commit()


def test_import_resolves_a_split_card_by_its_front_face():
    conn = db.connect()
    r = E.import_text(conn, "Faces", "commander", "1 Fire\n")
    if r["cards"]:            # corpus has Fire // Ice
        name = conn.execute(
            "SELECT c.name FROM deck_card dc JOIN card c USING(oracle_id)"
            " WHERE dc.deck_id=?", (r["deck_id"],)).fetchone()[0]
        assert name.startswith("Fire")
    conn.execute("DELETE FROM deck WHERE id=?", (r["deck_id"],)); conn.commit()


def test_import_refuses_an_empty_paste():
    with pytest.raises(E.EditError):
        E.import_text(db.connect(), "Empty", "commander", "\n\n# nothing\n")

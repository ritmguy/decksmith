"""The draft-aware audit (plans/brew.md, Defaults).

A Brew build is a real deck from its first turn, built core first and mana
last. While it is a draft AND under its format's size, the findings computed
from its size or its lands are held back -- a 16-card core must not read "44
cards short, no lands" -- and everything else is reported as usual. These pin
both halves: the held findings really do fire on the same list when it is not
a draft (so their absence is suppression, not coincidence), and a finding the
hold does not cover still reaches the page.
"""
import sqlite3

import pytest

from decksmith import audit as A, db, edit as E, findings as F, formats

assert "decksmith-test-" in str(db.CORPUS_PATH), (
    f"refusing to run against {db.CORPUS_PATH} -- conftest did not isolate the DB")

# A Modern core: 16 cards, no lands, red and white pips, one of them banned
# in Historic. Modern has a field, so on a FINISHED deck the mana findings
# have a population to fire against.
CORE = ["4 Lightning Bolt", "4 Monastery Swiftspear", "4 Lightning Helix",
        "4 Ajani's Pridemate"]


@pytest.fixture
def draft():
    conn = db.connect()
    made = []

    def make(fmt="modern", lines=CORE, status="draft"):
        did = E.import_text(conn, f"draft probe {len(made)}", fmt,
                            "\n".join(lines))["deck_id"]
        made.append(did)
        if status:
            conn.execute("INSERT INTO brew (deck_id, status, created_at, updated_at)"
                         " VALUES (?, ?, 'now', 'now')", (did, status))
            conn.commit()
        return did

    yield conn, make
    for did in made:
        conn.execute("DELETE FROM deck WHERE id=?", (did,))
    conn.commit()


def _codes(conn, did):
    return {f["code"] for f in A.audit(conn, did)}


def test_the_held_findings_fire_on_the_same_core_when_it_is_not_a_draft(draft):
    """The control. Without it, every assertion below could pass because the
    core simply never triggered anything."""
    conn, make = draft
    codes = _codes(conn, make(status=None))
    assert "DECK_SIZE" in codes
    assert codes & {"MANA_SOURCES_LOW", "MANA_UNCASTABLE"}, codes
    assert "BREW_DRAFT" not in codes


def test_a_draft_under_size_holds_back_size_and_land_findings(draft):
    conn, make = draft
    found = A.audit(conn, make())
    codes = {f["code"] for f in found}
    assert not codes & set(A.DRAFT_HELD), codes & set(A.DRAFT_HELD)
    note = next(f for f in found if f["code"] == "BREW_DRAFT")
    assert note["severity"] == "info"
    assert "16 of 60" in note["claim"]
    # It says what is waiting, in words, never the held numbers themselves.
    assert "deck size" in note["evidence"]["waiting"]
    assert "-44" not in note["claim"] and "0 lands" not in note["claim"]


def test_everything_else_is_reported_as_usual(draft):
    """Ragavan is banned in Historic. Being a draft is not being exempt from
    the format's rules -- legality is not a size or a land count."""
    conn, make = draft
    codes = _codes(conn, make("historic", CORE[:3] + ["4 Ragavan, Nimble Pilferer"]))
    assert "ILLEGAL_CARD" in codes
    assert "DECK_SIZE" not in codes and "BREW_DRAFT" in codes


def test_a_finished_build_is_audited_as_a_deck(draft):
    """`status='done'` is Chris saying it is finished: a short finished deck
    is short, and says so."""
    conn, make = draft
    codes = _codes(conn, make(status="done"))
    assert "DECK_SIZE" in codes and "BREW_DRAFT" not in codes


def test_a_draft_at_full_size_is_audited_as_a_deck(draft):
    """The hold is for an unfinished LIST. At 60 there is a library to draw
    from and a mana base to judge, whatever the status says."""
    conn, make = draft
    did = make(lines=CORE + ["22 Mountain", "22 Plains"])
    found = A.audit(conn, did)
    codes = {f["code"] for f in found}
    assert "BREW_DRAFT" not in codes and "DECK_SIZE" not in codes
    assert A.draft_under_size(conn, did, formats.get("modern"), 60) is False


def test_the_plans_example_a_historic_core_with_no_lands(draft):
    conn, make = draft
    did = make("historic", ["4 Counterspell", "4 Consider", "4 Memory Deluge",
                            "4 Opt"])
    codes = _codes(conn, did)
    assert "BREW_DRAFT" in codes
    assert not codes & set(A.DRAFT_HELD)


def test_a_database_without_the_brew_table_has_no_drafts():
    """`connect_shared`'s in-memory user and any member file from before Brew:
    no table, no drafts, and above all no crash in the audit."""
    conn = sqlite3.connect(":memory:")
    assert A.draft_under_size(conn, 1, formats.get("historic"), 10) is False


def test_the_draft_finding_normalises_to_its_waiting_list():
    row = {"code": "BREW_DRAFT", "layer": "measurement", "severity": "info",
           "claim": "Still a draft", "evidence": {"waiting": ["deck size"]}}
    n = F.normalise(row)
    assert n["kind"] == F.PROSE
    assert n["payload"]["bullets"] == ["waiting: deck size"]

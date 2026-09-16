"""ManaBox CSV import against the test copy.

No real export is on disk, so each test writes the handful of rows that
matter: a token scanned into a binder, a name-only row that shares its name
with a token, and a deck binder created after a deck was deleted.
"""
import csv

import pytest

from decksmith import db, edit as E, manabox

assert "decksmith-test-" in str(db.CORPUS_PATH), (
    f"refusing to run against {db.CORPUS_PATH} -- conftest did not isolate the DB")

_COLS = ["Name", "Set code", "Quantity", "Scryfall ID", "Binder Name",
         "Binder Type", "Foil"]


def _csv(tmp_path, rows):
    p = tmp_path / "manabox.csv"
    with open(p, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=_COLS)
        w.writeheader()
        for r in rows:
            w.writerow({c: r.get(c, "") for c in _COLS})
    return p


def _printing(conn, name, playable):
    op = "NOT IN" if playable else "IN"
    row = conn.execute(
        f"""SELECT p.scryfall_id FROM printing p JOIN card c USING(oracle_id)
            WHERE c.name=? AND c.layout {op} ({E._NP_Q}) LIMIT 1""",
        (name, *E._NOT_PLAYABLE)).fetchone()
    if not row:
        pytest.skip(f"no {'playable' if playable else 'token'} printing of {name}")
    return row[0]


@pytest.fixture
def conn():
    c = db.connect()
    before = {r[0] for r in c.execute("SELECT id FROM deck")}
    last_item = c.execute("SELECT COALESCE(MAX(id), 0) FROM collection_item").fetchone()[0]
    yield c
    c.execute("DELETE FROM collection_item WHERE id > ?", (last_item,))
    for (did,) in c.execute("SELECT id FROM deck").fetchall():
        if did not in before:
            E.delete_deck(c, did)
    c.commit()


def test_a_scanned_token_is_refused_not_matched_by_name(conn, tmp_path):
    """A Tarmogoyf TOKEN's Scryfall ID names a token; by name it is Tarmogoyf.
    Retrying by name would record a card the box does not hold."""
    token = _printing(conn, "Tarmogoyf", playable=False)
    real = _printing(conn, "Tarmogoyf", playable=True)
    s = manabox.import_csv(conn, _csv(tmp_path, [
        {"Name": "Tarmogoyf", "Quantity": "1", "Scryfall ID": token,
         "Binder Name": "Tokens", "Binder Type": "binder"},
        {"Name": "Tarmogoyf", "Quantity": "1", "Scryfall ID": real,
         "Binder Name": "Box", "Binder Type": "binder"}]))
    assert s["not_playable"] == 1 and s["matched_id"] == 1
    assert s["cards"] == 1


def test_the_name_fallback_never_lands_on_a_token(conn, tmp_path):
    """The old fallback was a `dict()` over every row of `card`: 47 names --
    Ajani's Pridemate among them -- landed on a token or art card although a
    real card holds the name."""
    s = manabox.import_csv(conn, _csv(tmp_path, [
        {"Name": "Ajani's Pridemate", "Quantity": "2",
         "Binder Name": "Box", "Binder Type": "binder"},
        {"Name": "Agadeem, the Undercrypt", "Quantity": "1",
         "Binder Name": "Box", "Binder Type": "binder"}]))
    assert s["matched_name"] == 2, s
    layouts = [r[0] for r in conn.execute(
        """SELECT c.layout FROM collection_item ci JOIN card c USING(oracle_id)
           WHERE ci.id IN (SELECT id FROM collection_item ORDER BY id DESC LIMIT 2)""")]
    assert len(layouts) == 2
    assert layouts and not set(layouts) & set(E._NOT_PLAYABLE)


def test_a_manabox_deck_never_reuses_a_deleted_decks_id(conn, tmp_path):
    """The Ask tab scopes its conversation by deck id; a recycled id shows
    the dead deck's chat under the new one."""
    gone = E.create_deck(conn, "manabox seq probe", "commander")
    E.delete_deck(conn, gone)
    s = manabox.import_csv(conn, _csv(tmp_path, [
        {"Name": "Sol Ring", "Quantity": "1",
         "Binder Name": "Imported deck", "Binder Type": "deck"}]))
    assert s["decks"] == 1
    new = conn.execute("SELECT id FROM deck WHERE name='Imported deck'"
                       " ORDER BY id DESC").fetchone()[0]
    assert new > gone

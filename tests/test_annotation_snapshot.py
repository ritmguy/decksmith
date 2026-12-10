"""The card-role snapshot a clone imports (`decksmith/annotation_snapshot.py`).

Until 2026-12-10 the tracked `data/annotations.json.gz` could not be imported
on a fresh install at all: 5 rows on retired `A-` cards failed the foreign key
and the import loaded nothing. These tests hold the shipped file and both of
its tools to what a clone needs.

Scratch corpora for the tools; the tracked file is read against the shared
test copy, read-only.
"""
import gzip
import json
import sqlite3

import pytest

from decksmith import annotation_snapshot as AS, cli, db
from decksmith.annotate import BASELINE_VERSION, active_version

assert "decksmith-test-" in str(db.CORPUS_PATH), (
    f"refusing to run against {db.CORPUS_PATH} -- conftest did not isolate the DB")


def _corpus(tmp_path, cards=6, retired=("o5",)):
    """o0-o5. Rule rows (v1) on all, hand baseline (v2) on two, the paid pass
    (v18) on all, an eval run (v20) on one; `retired` cards are retired."""
    conn = sqlite3.connect(tmp_path / "corpus.sqlite")
    db.init_schema(conn)
    db.apply_migrations(conn)          # retired_at is sql/015
    for i in range(cards):
        o = f"o{i}"
        conn.execute("INSERT INTO card (oracle_id, name, retired_at) VALUES (?, ?, ?)",
                     (o, f"C{i}", "2026-09-22" if o in retired else None))
        conn.execute("INSERT INTO card_predicate (oracle_id, predicate, role, source, version)"
                     " VALUES (?, 'tutor', 'is', 'rule', 1)", (o,))
        conn.execute("INSERT INTO card_predicate (oracle_id, predicate, role, source, version)"
                     " VALUES (?, 'ramp', 'is', 'llm:x', 18)", (o,))
    for o in ("o0", "o1"):
        conn.execute("INSERT INTO card_predicate (oracle_id, predicate, role, source, version)"
                     " VALUES (?, 'ramp', 'is', 'manual', 2)", (o,))
    conn.execute("INSERT INTO card_predicate (oracle_id, predicate, role, source, version)"
                 " VALUES ('o0', 'removal', 'is', 'llm:y', 20)")
    conn.commit()
    return db._tune(conn)


def _rows(path):
    return json.load(gzip.open(path, "rt"))["rows"]


def test_ship_carries_the_hand_baseline_and_the_active_pass_and_nothing_else(tmp_path):
    conn = _corpus(tmp_path)
    r = AS.ship(conn, tmp_path / "s.json.gz")
    rows = _rows(tmp_path / "s.json.gz")
    assert {row[6] for row in rows} == {BASELINE_VERSION, 18}, \
        "no rule pass (ingest recomputes it), no eval run (nothing reads it)"
    assert "o5" not in {row[0] for row in rows}, "a retired card fails a fresh clone's import"
    assert r["retired_rows"] == 1 and r["cards"] == {2: 2, 18: 5}


def test_shipping_an_unchanged_corpus_writes_the_same_bytes(tmp_path):
    conn = _corpus(tmp_path)
    AS.ship(conn, tmp_path / "a.json.gz")
    AS.ship(conn, tmp_path / "b.json.gz")
    assert (tmp_path / "a.json.gz").read_bytes() == (tmp_path / "b.json.gz").read_bytes()


def test_ship_refuses_without_a_paid_pass(tmp_path):
    conn = _corpus(tmp_path)
    conn.execute("DELETE FROM card_predicate WHERE version >= 3")
    conn.commit()
    with pytest.raises(ValueError):
        AS.ship(conn, tmp_path / "s.json.gz")
    assert not (tmp_path / "s.json.gz").exists()


def test_restore_skips_rows_on_cards_the_corpus_lacks_and_loads_the_rest(tmp_path):
    """The old import lost every row to one: a single foreign-key failure
    rolled the whole load back."""
    (tmp_path / "src").mkdir()
    src = _corpus(tmp_path / "src")
    path = tmp_path / "backup.json.gz"
    with gzip.open(path, "wt") as fh:
        json.dump({"rows": [list(r) for r in src.execute(
            f"SELECT {AS.COLUMNS} FROM card_predicate")]}, fh)
    (tmp_path / "dst").mkdir()
    dst = _corpus(tmp_path / "dst", cards=5, retired=())     # no o5 at all
    dst.execute("DELETE FROM card_predicate")
    dst.commit()
    r = AS.restore(dst, path)
    assert r["skipped"] == 2 and r["skipped_cards"] == 1, "o5's rule row and its v18 row"
    assert r["rows"] == dst.execute("SELECT COUNT(*) FROM card_predicate").fetchone()[0] == 13
    assert active_version(dst) == 18


def test_restore_refuses_a_corpus_with_no_cards(tmp_path):
    conn = sqlite3.connect(tmp_path / "corpus.sqlite")
    db.init_schema(conn)
    db.apply_migrations(conn)          # retired_at is sql/015
    with gzip.open(tmp_path / "s.json.gz", "wt") as fh:
        json.dump({"rows": [["o0", "ramp", "is", None, 1.0, "manual", 2]]}, fh)
    with pytest.raises(ValueError, match="ingest oracle"):
        AS.restore(conn, tmp_path / "s.json.gz")


def test_the_cli_import_says_what_it_skipped(tmp_path, monkeypatch, capsys):
    conn = _corpus(tmp_path, cards=2, retired=())
    with gzip.open(tmp_path / "s.json.gz", "wt") as fh:
        json.dump({"rows": [["o0", "ramp", "is", None, 1.0, "manual", 2],
                            ["gone", "ramp", "is", None, 1.0, "manual", 2]]}, fh)
    monkeypatch.setattr(db, "connect_corpus", lambda: conn)
    assert cli._annotations(["import", str(tmp_path / "s.json.gz")]) == 0
    out = capsys.readouterr().out
    assert "restored 1 rows" in out and "skipped 1 rows on 1 cards" in out


# ------------------------------------------------- the tracked file itself

def test_the_tracked_snapshot_is_what_a_clone_can_import():
    """The file a fresh clone imports: the hand baseline and one paid pass, no
    rule rows, no eval runs, and nothing on a retired card."""
    payload = json.load(gzip.open(db.ROOT / "data" / "annotations.json.gz", "rt"))
    rows = payload["rows"]
    versions = {r[6] for r in rows}
    assert versions == {BASELINE_VERSION, payload["shipped"]["active"]}
    assert payload["shipped"]["active"] > BASELINE_VERSION
    conn = db.connect_corpus()
    retired = {o for (o,) in conn.execute("SELECT oracle_id FROM card WHERE retired_at IS NOT NULL")}
    assert retired, "the test corpus copy lost its retired cards; this test would prove nothing"
    assert not {r[0] for r in rows} & retired

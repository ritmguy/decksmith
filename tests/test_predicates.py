from decksmith import coherence, predicates


def test_tutor_classification():
    assert predicates.classify_search("a card") == "tutor_broad"
    assert predicates.classify_search("an artifact or enchantment card") == "tutor_typed"
    assert predicates.classify_search("a Goblin card") == "tutor_typed"
    assert predicates.classify_search("a basic land card") == "tutor_land"


def test_land_search_is_not_a_tutor():
    """Cultivate ramps; it must not count against bracket tutor limits."""
    assert predicates.classify_search("a basic land card") == "tutor_land"


def test_mass_land_denial_paraphrase():
    assert ("mass_land_denial", "is") in predicates.extract("destroy all lands")
    assert ("mass_land_denial", "is") in predicates.extract(
        "players can't untap more than one land during their untap steps")


def test_spot_land_destruction_is_not_mld():
    assert ("mass_land_denial", "is") not in predicates.extract("destroy target land")


def test_shroud_grant_vs_strip():
    assert coherence.grants_shroud("equipped creature has haste and shroud.")
    assert not coherence.grants_shroud(
        "creatures your opponents control lose hexproof and shroud and can't have hexproof or shroud.")
    assert not coherence.grants_shroud("permanents your opponents control lose shroud until end of turn.")


def test_extra_turn_counts_more_than_one():
    """Time Stretch and Teferi, Master of Time give TWO turns and were missed
    by `takes? an extra turn`. `extra_turns` is forbidden at bracket 1, so the
    hardest card in the category was the one audit() could not see."""
    for text in ("target player takes two extra turns after this one.",
                 "-10: take two extra turns after this one.",
                 "take an extra turn after this one."):
        assert ("extra_turn", "produces") in predicates.extract(text), text


def test_extra_turn_does_not_match_denial_or_restriction():
    """3 corpus cards say "extra turns"; only 2 grant any. Anchoring on `take`
    is what keeps the other one out."""
    assert ("extra_turn", "produces") not in predicates.extract(
        "medomai the ageless can't attack during extra turns.")
    assert ("extra_turn", "produces") not in predicates.extract(
        "if a player would begin an extra turn, that player skips that turn instead.")


# ------------------------------------------------- the pass is kept current

import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from decksmith import cli, db, scryfall

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def scratch(tmp_path, monkeypatch):
    """An empty corpus with today's schema, never the suite's copy."""
    p = tmp_path / "corpus.sqlite"
    conn = sqlite3.connect(p)
    db.init_schema(conn)
    db.apply_migrations(conn)
    conn.execute("INSERT INTO card (oracle_id, name, oracle_text) VALUES"
                 " ('bounty', 'H.M.S. Bounty, Unlikely Timeship',"
                 "  'Take an extra turn after this one.')")
    conn.commit()
    conn.close()
    monkeypatch.setattr(db, "CORPUS_PATH", p)
    return p


def _rules(path):
    return sqlite3.connect(path).execute(
        "SELECT oracle_id, predicate, role FROM card_predicate"
        " WHERE version=1 AND source='rule:v1' ORDER BY 1, 2").fetchall()


def test_ingest_oracle_runs_the_rule_pass(scratch, monkeypatch, capsys):
    """The daily `ingest oracle` brings the new cards, so it reads their rules
    too. Nothing called `annotate_corpus` before 2026-11-20, and H.M.S.
    Bounty's extra turns -- a bracket rule -- had no row."""
    from decksmith import metagame
    monkeypatch.setattr(scryfall, "download",
                        lambda kind, force=False: (Path("/nonexistent"), "2026-11-20"))
    monkeypatch.setattr(scryfall, "ingest_oracle", lambda conn, p: 0)
    monkeypatch.setattr(metagame, "reresolve",
                        lambda conn: {"names_fixed": 0, "names_repointed": 0})
    monkeypatch.setattr(predicates, "refresh_creature_types", lambda: "stubbed")
    assert cli.main(["ingest", "oracle"]) == 0
    assert _rules(scratch) == [("bounty", "extra_turn", "produces")]
    assert sqlite3.connect(scratch).execute(
        "SELECT source, bulk_type, row_count, status FROM ingest_log WHERE source='predicates'"
    ).fetchall() == [("predicates", "rule:v1", 1, "ok")]
    # And alone, after a rule change, with the same result.
    assert cli.main(["ingest", "predicates"]) == 0
    assert _rules(scratch) == [("bounty", "extra_turn", "produces")]


def test_the_pass_refuses_without_the_creature_types(scratch, monkeypatch):
    """Run without the catalog it would DELETE every tribal tutor (81 rows on
    2026-11-20) and write a smaller answer -- in the image the old path was
    absent. A refusal changes nothing."""
    conn = sqlite3.connect(scratch)
    conn.execute("INSERT INTO card (oracle_id, name, oracle_text) VALUES ('goblin',"
                 " 'Goblin Matron', 'Search your library for a Goblin card.')")
    conn.execute("INSERT INTO card_predicate (oracle_id, predicate, role, source, version)"
                 " VALUES ('goblin', 'tutor_typed', 'is', 'rule:v1', 1)")
    conn.commit()
    monkeypatch.setattr(predicates, "CREATURE_TYPES", set())
    with pytest.raises(predicates.Refused):
        predicates.annotate_corpus(db.connect_corpus())
    assert _rules(scratch) == [("goblin", "tutor_typed", "is")]


def _scryfall_sends(monkeypatch, tmp_path, body):
    """Answer the catalog request with `body` (an exception is raised), and put
    the file in a scratch directory."""
    import io
    import json
    import urllib.request

    def urlopen(req, timeout=None):
        assert req.full_url == predicates._TYPES_URL
        if isinstance(body, Exception):
            raise body
        return io.BytesIO(json.dumps(body).encode())
    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(predicates, "_CATALOG", tmp_path / "catalog")


def test_a_fresh_install_fetches_the_creature_types(scratch, monkeypatch, tmp_path):
    """No command ever made this file, so on every clone `ingest oracle` ended
    in a refusal and the bracket rules read a corpus with no tutors, extra
    turns or land denial in it (found 2026-12-16)."""
    conn = sqlite3.connect(scratch)
    conn.execute("INSERT INTO card (oracle_id, name, oracle_text) VALUES ('goblin',"
                 " 'Goblin Matron', 'Search your library for a Goblin card.')")
    conn.commit()
    _scryfall_sends(monkeypatch, tmp_path, {"data": ["Goblin", "Aenar"]})
    monkeypatch.setattr(predicates, "CREATURE_TYPES", set())
    assert cli.main(["ingest", "predicates"]) == 0
    assert (tmp_path / "catalog" / "creature-types.json").exists()
    assert _rules(scratch) == [("bounty", "extra_turn", "produces"),
                               ("goblin", "tutor_typed", "is")]


@pytest.mark.parametrize("body", [OSError("offline"), {"data": ["Goblin"]}, {"data": []},
                                  {"object": "error"}])
def test_a_bad_answer_keeps_the_types_we_have(monkeypatch, tmp_path, body):
    """Offline, truncated, empty, or an error object: each would otherwise
    drop tribal tutors from the next nightly pass."""
    _scryfall_sends(monkeypatch, tmp_path, body)
    have = {"goblin", "elf", "sliver"}
    monkeypatch.setattr(predicates, "CREATURE_TYPES", have)
    assert "kept the 3 on disk" in predicates.refresh_creature_types()
    assert predicates.CREATURE_TYPES == have
    assert not (tmp_path / "catalog" / "creature-types.json").exists()


def test_the_catalog_is_read_from_the_raw_dir():
    """The container sets DECKSMITH_RAW=/data/raw; the catalog is there, and
    `/app/data/raw/catalog` does not exist in the image."""
    assert predicates._CATALOG == scryfall.RAW_DIR / "catalog"
    out = subprocess.run(
        [sys.executable, "-c", "from decksmith import predicates; print(predicates._CATALOG)"],
        cwd=ROOT, env={"DECKSMITH_RAW": "/data/raw", "PATH": "/usr/bin:/bin"},
        capture_output=True, text=True, check=True).stdout.strip()
    assert out == "/data/raw/catalog"


def test_the_corpus_holds_every_rule_row_its_cards_give():
    """The survey's measurement, kept: on 2026-11-20 the rules gave 1,209 rows
    and the corpus held 1,175 -- 34 missing, none extra, every one on a card
    first printed since 2026-09-12. Red here means a card arrived without its
    rule pass: `decksmith ingest predicates` heals it, and `ingest oracle` has
    run that pass every night since 2026-11-20 -- is the cron image current?"""
    conn = db.connect_corpus()
    held = {tuple(r) for r in conn.execute(
        "SELECT oracle_id, predicate, role FROM card_predicate"
        " WHERE version=1 AND source='rule:v1'")}
    faces: dict[str, list[str]] = {}
    for oid, txt in conn.execute(
            "SELECT oracle_id, oracle_text FROM card_face WHERE oracle_text IS NOT NULL"):
        faces.setdefault(oid, []).append(txt)
    want = set()
    for oid, otext in conn.execute("SELECT oracle_id, oracle_text FROM card"):
        text = predicates.full_text(otext, faces.get(oid, []))
        if text:
            want |= {(oid, p, r) for p, r in predicates.extract(text)}
    names = dict(conn.execute("SELECT oracle_id, name FROM card"))
    missing = sorted(f"{names[o]} ({p})" for o, p, _ in want - held)
    extra = sorted(f"{names.get(o, o)} ({p})" for o, p, _ in held - want)
    assert not missing and not extra, {"missing": missing[:10], "extra": extra[:10]}

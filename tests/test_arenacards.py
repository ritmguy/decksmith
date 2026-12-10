"""Arena card ids (plans/brew-import.md D52, D55): `decksmith.arenacards`.

Built on a TINY corpus made from the real schema plus `db.apply_migrations`
(the `test_untested_modules` pattern), never the suite's shared copy: these
tests rewrite `arena_card` wholesale, and lane 1's log tests read it. Every
input is synthetic -- a few lines of Scryfall dump, of 17lands' `cards.csv`
and of Arena's card database -- and nothing reaches the network.
"""
import gzip
import json
import sqlite3
import urllib.request

import pytest

from decksmith import arenacards, db

BOLT, DEN, DRIX, POUNCER, LUMINARCH, DELVER, GOBLIN_TOKEN, CRYPT, NEWCARD = (
    "oid-bolt", "oid-den", "oid-drix", "oid-pouncer", "oid-luminarch",
    "oid-delver", "oid-goblin-token", "oid-crypt", "oid-newcard")


@pytest.fixture(autouse=True)
def no_network(monkeypatch, tmp_path):
    def refuse(*a, **k):
        raise AssertionError("arenacards reached the network in a test")
    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    # And never the real data/raw: with no input named, `refresh` reads the
    # newest dump and list ON DISK, which there is Chris's 700 MB of Scryfall.
    (tmp_path / "raw").mkdir()
    monkeypatch.setattr(arenacards, "RAW_DIR", tmp_path / "raw")


@pytest.fixture
def corpus(tmp_path):
    path = tmp_path / "corpus.sqlite"
    conn = sqlite3.connect(path)
    conn.executescript((db.ROOT / "sql" / "schema.sql").read_text())
    db.apply_migrations(conn)
    cards = [
        (BOLT, "Lightning Bolt", "normal", "Instant"),
        (DEN, "Ancient Den", "normal", "Artifact Land"),
        (DRIX, "Drix Interlacer", "normal", "Artifact"),
        (POUNCER, "Adorned Pouncer", "normal", "Creature — Cat"),
        (LUMINARCH, "Luminarch Aspirant", "normal", "Creature — Human Cleric"),
        (DELVER, "Delver of Secrets // Insectile Aberration", "transform",
         "Creature — Human Wizard // Creature — Human Insect"),
        (GOBLIN_TOKEN, "Goblin", "token", "Token Creature — Goblin"),
        (CRYPT, "Tormod's Crypt", "normal", "Artifact"),
    ]
    conn.executemany("INSERT INTO card (oracle_id, name, layout, type_line) VALUES (?,?,?,?)",
                     cards)
    conn.executemany("INSERT INTO legality (oracle_id, format, status) VALUES (?, 'historic', 'legal')",
                     [(c[0],) for c in cards if c[2] != "token"])
    # Set codes the token rule reads: AKR (so TAKR is its tokens) and OM1,
    # which 17lands does not list -- TOM1 must still read as tokens.
    conn.executemany(
        "INSERT INTO printing (scryfall_id, oracle_id, set_code, lang) VALUES (?,?,?, 'en')",
        [("p-pouncer", POUNCER, "akr"), ("p-bolt", BOLT, "om1")])
    conn.commit()
    yield conn
    conn.close()


def _dump(tmp_path, cards: list[dict]):
    p = tmp_path / "default_cards-2026-10-15.jsonl.gz"
    with gzip.open(p, "wt", encoding="utf-8") as fh:
        for c in cards:
            fh.write(json.dumps(c) + "\n")
        fh.write(json.dumps({"name": "Not On Arena", "oracle_id": "x", "layout": "normal"}) + "\n")
    return p


def _csv(tmp_path, rows: list[tuple], name="17lands-cards-2026-10-16.csv"):
    p = tmp_path / name
    lines = ["id,expansion,name,rarity,color_identity,mana_value,types,is_booster"]
    for gid, exp, nm in rows:
        nm = f'"{nm}"' if "," in nm else nm
        lines.append(f"{gid},{exp},{nm},rare,,1,Creature,True")
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return p


SCRYFALL = [
    {"arena_id": 1, "name": "Lightning Bolt", "oracle_id": BOLT, "layout": "normal"},
    # A token carries an arena_id under its creature's name: never a row.
    {"arena_id": 2, "name": "Goblin", "oracle_id": GOBLIN_TOKEN, "layout": "token"},
    {"arena_id": 3, "name": "Delver of Secrets // Insectile Aberration",
     "oracle_id": DELVER, "layout": "transform"},
]
SEVENTEEN = [
    (1, "M10", "Lightning Bolt"),            # Scryfall holds it: Scryfall wins
    (10, "MRD", "Ancient Den"),               # the plan's #20015
    (11, "Y25", "Drix Interlacer"),           # the plan's #98823
    (12, "TAKR", "Adorned Pouncer"),          # an eternalize TOKEN: left out
    (13, "ZNR", "A-Luminarch Aspirant"),      # a rebalance the corpus never held
    (14, "FRA", "Brand New Card"),            # not in the corpus yet: NULL
    (15, "ARENASUP", "Omniscience Emblem"),   # an Arena event object: left out
    (16, "TOM1", "Illusion Villain"),         # OM1's tokens: left out
    (17, "ISD", "Insectile Aberration"),      # a back face reads as its card
]


def _refresh(corpus, tmp_path, rows=SEVENTEEN, dump=SCRYFALL):
    return arenacards.refresh(corpus, csv_path=_csv(tmp_path, rows),
                              dump_path=_dump(tmp_path, dump) if dump is not None else None,
                              fetch=False)


def _table(corpus) -> dict[int, tuple]:
    return {r[0]: (r[1], r[2]) for r in corpus.execute(
        "SELECT grp_id, oracle_id, source FROM arena_card")}


def test_the_migration_makes_the_table(corpus):
    cols = {r[1] for r in corpus.execute("PRAGMA table_info(arena_card)")}
    assert cols == {"grp_id", "oracle_id", "name", "source"}
    assert corpus.execute("PRAGMA user_version").fetchone()[0] >= 16


def test_refresh_names_each_id_from_the_most_trusted_source(corpus, tmp_path):
    got = _refresh(corpus, tmp_path)
    t = _table(corpus)
    assert t[1] == (BOLT, "scryfall")
    assert t[3] == (DELVER, "scryfall")
    assert t[10] == (DEN, "17lands") and t[11] == (DRIX, "17lands")
    assert t[13] == (LUMINARCH, "17lands"), "A-X is X since Arena's 2026-09-22 revert"
    assert t[17] == (DELVER, "17lands")
    assert t[14] == (None, "17lands"), "an unknown name keeps its row, unresolved"
    assert got["unresolved"] == 1 and got["read"] == {"scryfall": 3, "17lands": 6}


def test_tokens_and_event_objects_never_become_rows(corpus, tmp_path):
    """The token trap: 91 of 17lands' token rows resolved to real cards on
    2026-10-16 (an eternalize token is named "Adorned Pouncer")."""
    _refresh(corpus, tmp_path)
    t = _table(corpus)
    for gid in (2, 12, 15, 16):
        assert gid not in t, gid
    assert POUNCER not in {oid for oid, _ in t.values()}


def test_refresh_is_idempotent(corpus, tmp_path):
    _refresh(corpus, tmp_path)
    before = _table(corpus)
    again = _refresh(corpus, tmp_path)
    assert _table(corpus) == before and again["healed"] == 0


def test_an_unresolved_row_heals_when_the_corpus_learns_the_card(corpus, tmp_path):
    _refresh(corpus, tmp_path)
    assert 14 not in arenacards.lookup(corpus, [14])
    corpus.execute("INSERT INTO card (oracle_id, name, layout, type_line) "
                   "VALUES (?, 'Brand New Card', 'normal', 'Sorcery')", (NEWCARD,))
    corpus.commit()
    r = arenacards.reresolve(corpus)
    assert r == {"healed": 1, "repointed": 0, "unresolved": 0}
    assert arenacards.lookup(corpus, [14]) == {14: NEWCARD}


def test_an_id_an_upstream_drops_keeps_its_row(corpus, tmp_path):
    """Scryfall deleted all 222 `A-` printings in two days (2026-09-22..24);
    an id that vanishes upstream still appears in an old log."""
    _refresh(corpus, tmp_path)
    _refresh(corpus, tmp_path, rows=[r for r in SEVENTEEN if r[0] != 11], dump=SCRYFALL[:1])
    t = _table(corpus)
    assert t[11] == (DRIX, "17lands") and t[3] == (DELVER, "scryfall")


def test_a_row_once_misread_as_a_card_is_dropped(corpus, tmp_path):
    corpus.execute("INSERT INTO arena_card VALUES (12, ?, 'Adorned Pouncer', '17lands')",
                   (POUNCER,))
    corpus.commit()
    _refresh(corpus, tmp_path)
    assert 12 not in _table(corpus)


def test_no_input_leaves_a_source_s_rows_alone(corpus, tmp_path):
    _refresh(corpus, tmp_path)
    before = _table(corpus)
    arenacards.refresh(corpus, csv_path=None, dump_path=None, fetch=False)
    assert _table(corpus) == before


def _forbidden(monkeypatch):
    """17lands as it answered from 2026-11-24: 403 to every request."""
    def deny(req, *a, **k):
        raise urllib.error.HTTPError(getattr(req, "full_url", req), 403, "Forbidden", {}, None)
    monkeypatch.setattr(urllib.request, "urlopen", deny)


def test_17lands_down_still_refreshes_scryfall_and_keeps_17lands_rows(corpus, tmp_path, monkeypatch):
    """Until 2026-12-10 the 403 was raised out of `refresh`, so Scryfall's
    half -- read from a dump already on disk -- was never written either."""
    _refresh(corpus, tmp_path)
    _forbidden(monkeypatch)
    newer = SCRYFALL + [{"arena_id": 4, "name": "Tormod's Crypt", "oracle_id": CRYPT,
                         "layout": "normal"}]
    got = arenacards.refresh(corpus, dump_path=_dump(tmp_path, newer), fetch=True)
    assert "403" in got["down"]["17lands"]
    table = _table(corpus)
    assert table[4] == (CRYPT, "scryfall"), "today's Scryfall id was written"
    assert table[10] == (DEN, "17lands") and table[11] == (DRIX, "17lands"), \
        "17lands' rows were kept"


def test_the_cli_logs_17lands_down_as_a_failure_and_goes_on(corpus, tmp_path, monkeypatch, capsys):
    from decksmith import cli
    _refresh(corpus, tmp_path)
    _forbidden(monkeypatch)
    _dump(tmp_path / "raw", SCRYFALL)        # the dump `ingest printings` left
    monkeypatch.setattr(db, "connect_corpus", lambda: corpus)
    assert cli._ingest(["arena-ids"]) == 1, "the exit code still says it failed"
    assert "PARTLY DONE: 17lands unreachable" in capsys.readouterr().err
    status, detail = corpus.execute(
        "SELECT status, bulk_type FROM ingest_log WHERE source = 'arena-ids'"
        " ORDER BY id DESC LIMIT 1").fetchone()
    assert status == "failed" and "403" in detail


def _arena_db(tmp_path, rows: list[tuple]):
    """A fake `Raw_CardDatabase_*.mtga`: just the two tables read."""
    p = tmp_path / "Raw_CardDatabase_test.mtga"
    con = sqlite3.connect(p)
    con.execute("CREATE TABLE Cards (GrpId INTEGER, TitleId INTEGER, IsToken INTEGER,"
                " ExpansionCode TEXT)")
    con.execute("CREATE TABLE Localizations_enUS (LocId INTEGER, Loc TEXT, Formatted INTEGER)")
    for gid, name, token, exp in rows:
        con.execute("INSERT INTO Cards VALUES (?,?,?,?)", (gid, gid, token, exp))
        con.execute("INSERT INTO Localizations_enUS VALUES (?,?,1)", (gid, f"<i>{name}</i>"))
        con.execute("INSERT INTO Localizations_enUS VALUES (?,?,0)", (gid, name))
    con.commit()
    con.close()
    return p


def test_arena_db_fills_gaps_and_never_overrides_a_named_row(corpus, tmp_path):
    _refresh(corpus, tmp_path)
    p = _arena_db(tmp_path, [
        (10, "Ancient Den", 0, "MRD"),            # 17lands named it: untouched
        (20, "Tormod's Crypt", 0, "OM1"),         # neither daily source: added
        (21, "Goblin", 1, "OM1"),                 # a token: left out
        (22, "Factory of Momir Vig", 0, "ArenaSUP"),
        (14, "Lightning Bolt", 0, "FRA"),         # beats an UNRESOLVED 17lands row
    ])
    got = arenacards.ingest_db(corpus, p)
    t = _table(corpus)
    assert t[10] == (DEN, "17lands")
    assert t[20] == (CRYPT, "arena-db")
    assert 21 not in t and 22 not in t
    assert t[14] == (BOLT, "arena-db")
    assert got["added"] == 1 and got["improved"] == 1 and got["already_named"] == 1
    # The clean `Formatted = 0` name, not the markup.
    assert arenacards.names_for(corpus, [20]) == {20: "Tormod's Crypt"}
    # A later daily refresh keeps the upload's rows behind its own.
    _refresh(corpus, tmp_path)
    assert _table(corpus)[20] == (CRYPT, "arena-db")


def test_a_file_that_is_not_the_card_database_is_refused(corpus, tmp_path):
    p = tmp_path / "Raw_CardDatabase_bogus.mtga"
    p.write_bytes(b"not sqlite at all" * 100)
    with pytest.raises(ValueError):
        arenacards.ingest_db(corpus, p)


def test_lookup_works_on_the_member_and_shared_connection_shapes(corpus, tmp_path):
    """`db.connect(user)` and `db.connect_shared()` both put the corpus at
    `corpus` behind a user schema; the engine names tables unqualified."""
    _refresh(corpus, tmp_path)
    path = corpus.execute("PRAGMA database_list").fetchone()[2]
    for main in (str(tmp_path / "member.sqlite"), ":memory:"):
        conn = sqlite3.connect(main)
        conn.row_factory = sqlite3.Row
        conn.executescript(db.USER_SCHEMA_PATH.read_text())
        conn.execute("ATTACH DATABASE ? AS corpus", (f"file:{path}?mode=ro",))
        assert arenacards.lookup(conn, [10, 11, 14, 999]) == {10: DEN, 11: DRIX}
        assert arenacards.names_for(conn, [14]) == {14: "Brand New Card"}
        conn.close()


def test_lookup_on_a_corpus_from_before_the_migration_is_empty():
    """The web app opens the corpus read-only and only `ingest` migrates."""
    conn = sqlite3.connect(":memory:")
    assert arenacards.lookup(conn, [1, 2]) == {}
    assert arenacards.status(conn) is None


def test_the_shared_connection_does_not_raise():
    assert isinstance(arenacards.lookup(db.connect_shared(), [20015]), dict)
